import asyncio
import time
from datetime import datetime
from typing import Any, Dict

from aiogram.types import Message, FSInputFile
from report_generator import generate_shift_report
from aiogram import Bot, Dispatcher, types
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.filters import Command

from src.config import load_config
from src.database import DatabaseManager
from src.logger import setup_logger

logger = setup_logger(name="TG_BOT")
cfg = load_config()

BOT_TOKEN = cfg.tg_bot_token
ADMIN_CHAT_ID = cfg.tg_admin_chat_id
COOLDOWN_SEC = cfg.tg_alarm_cooldown_sec
DB_PATH = cfg.db_path
LINE_NAME = cfg.line_name
PROXY_URL = cfg.tg_proxy_url


# -------------------------------------------------------------------------
# Менеджер антиспама для каждого кода аварии
# -------------------------------------------------------------------------
class MultiAlarmAntiSpam:
    """Контролирует уведомления по каждому alarm_code независимо."""

    def __init__(self, cooldown_sec: int = 300):
        self.cooldown_sec = cooldown_sec
        # {alarm_code: {"name": str, "start_time": str, "last_notified": float}}
        self.notified_alarms: Dict[int, Dict[str, Any]] = {}

    def evaluate(self, active_alarms: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """
        Сравнивает текущие активные аварии из БД с кэшем отправленных уведомлений.
        Возвращает список событий для отправки: TRIGGER, REMIND, RECOVER.
        """
        now = time.time()
        events: list[dict[str, Any]] = []
        current_map = {int(a["alarm_code"]): a for a in active_alarms}

        # 1. Проверяем новые и продолжающиеся аварии
        for code, alarm in current_map.items():
            if code not in self.notified_alarms:
                # Переход 0 -> 1 (Новая авария)
                self.notified_alarms[code] = {
                    "name": alarm["alarm_name"],
                    "start_time": alarm["start_time"],
                    "last_notified": now,
                }
                events.append({"type": "TRIGGER", "code": code, **alarm})
            else:
                # Авария все еще активна -> проверяем cooldown для напоминания
                elapsed_notify = now - self.notified_alarms[code]["last_notified"]
                if elapsed_notify >= self.cooldown_sec:
                    self.notified_alarms[code]["last_notified"] = now
                    events.append({"type": "REMIND", "code": code, **alarm})

        # 2. Проверяем закрытые аварии (были в кэше, но исчезли из active_alarms)
        resolved_codes = [code for code in self.notified_alarms if code not in current_map]
        for code in resolved_codes:
            info = self.notified_alarms.pop(code)
            events.append({
                "type": "RECOVER",
                "code": code,
                "alarm_name": info["name"],
                "start_time": info["start_time"],
            })

        return events

from urllib.parse import urlsplit


def mask_proxy_url(proxy_url: str | None) -> str:
    """Скрывает логин и пароль из URL прокси при выводе в логи."""
    if not proxy_url:
        return "не используется"
    parsed = urlsplit(proxy_url)
    host_port = parsed.hostname or ""
    if parsed.port:
        host_port = f"{host_port}:{parsed.port}"
    return f"{parsed.scheme}://***:***@{host_port}" if parsed.username else f"{parsed.scheme}://{host_port}"

# -------------------------------------------------------------------------
# Инициализация компонентов
# -------------------------------------------------------------------------
db = DatabaseManager(db_path=DB_PATH)
antispam = MultiAlarmAntiSpam(cooldown_sec=COOLDOWN_SEC)
dp = Dispatcher()


def format_duration(seconds: float) -> str:
    """Переводит секунды в читаемый формат (мин/сек)."""
    sec = int(round(seconds))
    if sec < 60:
        return f"{sec} сек."
    mins, rem = divmod(sec, 60)
    return f"{mins} мин. {rem} сек."


# -------------------------------------------------------------------------
# Обработчики команд
# -------------------------------------------------------------------------
@dp.message(Command("start", "help"))
async def cmd_start(message: types.Message) -> None:
    text = (
        f"🏭 <b>Пульт мониторинга: {LINE_NAME}</b>\n\n"
        "Доступные команды оператора:\n"
        "📊 /status — текущая телеметрия и состояние линии\n"
        "🚨 /alarms — активные аварии и история за сегодня\n"
        "📑 /report — сменная статистика выпуска и брака"
    )
    await message.answer(text)


@dp.message(Command("status"))
async def cmd_status(message: types.Message) -> None:
    telemetry = db.get_latest_telemetry()
    active_alarms = db.get_active_alarms()

    if not telemetry:
        await message.answer("⚠️ <b>Телеметрия в БД пока отсутствует.</b> Запустите драйвер линии.")
        return

    if active_alarms:
        state_str = f"🔴 <b>АВАРИЯ ({len(active_alarms)} акт.)</b>"
    elif telemetry.get("is_running"):
        state_str = "🟢 <b>В РАБОТЕ</b>"
    else:
        state_str = "🟡 <b>ОСТАНОВЛЕНА</b>"

    weight = telemetry.get("bottle_weight")
    weight_str = f"{weight:.1f} г" if weight is not None else "нет данных"

    text = (
        f"📊 <b>Статус линии ({LINE_NAME})</b>\n"
        f"🕒 Срез: <code>{telemetry['timestamp']}</code>\n"
        f"⚙️ Режим: {state_str}\n\n"
        f"⚡ Скорость: <code>{telemetry['line_speed']:.1f} бут/мин</code>\n"
        f"🌡 Температура: <code>{telemetry['temperature']:.1f} °C</code>\n"
        f"⚖️ Вес бутылки: <code>{weight_str}</code>\n"
        f"❌ Счетчик брака: <code>{telemetry['defect_count']} шт.</code>"
    )
    await message.answer(text)


@dp.message(Command("alarms"))
async def cmd_alarms(message: types.Message) -> None:
    active = db.get_active_alarms()

    with db._get_connection() as conn:
        recent_closed = conn.execute(
            """
            SELECT alarm_code, alarm_name, start_time, duration_sec 
            FROM alarms WHERE is_active = 0 
            ORDER BY id DESC LIMIT 5
            """
        ).fetchall()

    lines = [f"🚨 <b>Журнал аварий ({LINE_NAME})</b>\n"]

    if active:
        lines.append("<b>🔴 Активные прямо сейчас:</b>")
        for a in active:
            lines.append(f"• [Код {a['alarm_code']}] <b>{a['alarm_name']}</b> (с {a['start_time'][11:]})")
    else:
        lines.append("🟢 <b>Активных аварий нет.</b>")

    lines.append("\n<b>📋 Последние 5 устранённых:</b>")
    if recent_closed:
        for row in recent_closed:
            dur = format_duration(row["duration_sec"] or 0)
            lines.append(
                f"• [Код {row['alarm_code']}] {row['alarm_name']} — "
                f"<i>{row['start_time'][11:]}</i> (простой: <code>{dur}</code>)"
            )
    else:
        lines.append("<i>Записей пока нет.</i>")

    await message.answer("\n".join(lines))


@dp.message(Command("report"))
async def cmd_report(message: Message):
    wait_msg = await message.answer("⏳ Формирую сменный Excel-отчет, подождите...")

    try:
        # Запускаем генерацию файла в отдельном потоке, чтобы не блокировать бота
        report_path = await asyncio.to_thread(generate_shift_report, DB_PATH, 12)
        document = FSInputFile(report_path)

        await message.answer_document(
            document=document,
            caption=(
                f"📊 <b>Сменный отчет по линии розлива</b>\n"
                f"Сформирован: {datetime.now().strftime('%d.%m.%Y %H:%M')}"
            ),
            parse_mode="HTML"
        )
        await wait_msg.delete()
    except Exception as e:
        logger.error(f"Ошибка при формировании Excel-отчета: {e}")
        await wait_msg.edit_text(f"⚠️ Не удалось сформировать отчет: {e}")

# -------------------------------------------------------------------------
# Фоновый цикл мониторинга аварий (интеграция с БД + антиспам)
# -------------------------------------------------------------------------
async def alarm_monitor_loop(bot: Bot) -> None:
    logger.info(f"Запущен сторож аварий (интервал: 2 сек, антиспам cooldown: {COOLDOWN_SEC} сек)")
    while True:
        try:
            active_alarms = db.get_active_alarms()
            events = antispam.evaluate(active_alarms)

            for ev in events:
                if not ADMIN_CHAT_ID:
                    continue

                if ev["type"] == "TRIGGER":
                    msg = (
                        f"🚨 <b>АВАРИЯ НА ЛИНИИ ({LINE_NAME})!</b>\n"
                        f"Код: <code>{ev['code']}</code> — <b>{ev['alarm_name']}</b>\n"
                        f"Время начала: <code>{ev['start_time']}</code>"
                    )
                    await bot.send_message(ADMIN_CHAT_ID, msg)
                    logger.warning(f"TG-алерт [TRIGGER] отправлен: код {ev['code']}")

                elif ev["type"] == "REMIND":
                    start_dt = datetime.fromisoformat(ev["start_time"])
                    ongoing_sec = (datetime.now() - start_dt).total_seconds()
                    msg = (
                        f"⏳ <b>НАПОМИНАНИЕ ОБ АВАРИИ ({LINE_NAME})</b>\n"
                        f"Код: <code>{ev['code']}</code> — <b>{ev['alarm_name']}</b>\n"
                        f"Длится уже: <code>{format_duration(ongoing_sec)}</code>"
                    )
                    await bot.send_message(ADMIN_CHAT_ID, msg)
                    logger.info(f"TG-алерт [REMIND] отправлен: код {ev['code']}")

                elif ev["type"] == "RECOVER":
                    with db._get_connection() as conn:
                        closed = conn.execute(
                            "SELECT duration_sec FROM alarms WHERE alarm_code = ? AND is_active = 0 ORDER BY id DESC LIMIT 1",
                            (ev["code"],),
                        ).fetchone()
                    dur_str = format_duration(closed["duration_sec"]) if closed and closed["duration_sec"] else "неизвестно"

                    msg = (
                        f"✅ <b>АВАРИЯ УСТРАНЕНА ({LINE_NAME})</b>\n"
                        f"Код: <code>{ev['code']}</code> — {ev['alarm_name']}\n"
                        f"Итоговый простой: <code>{dur_str}</code>"
                    )
                    await bot.send_message(ADMIN_CHAT_ID, msg)
                    logger.info(f"TG-алерт [RECOVER] отправлен: код {ev['code']} (простой {dur_str})")

        except Exception as e:
            logger.error(f"Ошибка в цикле мониторинга аварий: {e}")

        await asyncio.sleep(2.0)


async def main() -> None:
    if not BOT_TOKEN or ADMIN_CHAT_ID == 0:
        logger.error("Не заполнены TG_BOT_TOKEN или TG_ADMIN_CHAT_ID в файле .env!")
        return

    session = AiohttpSession(proxy=PROXY_URL) if PROXY_URL else None
    if PROXY_URL:
            logger.info(f"Подключение к Telegram через прокси: {mask_proxy_url(PROXY_URL)}")

    bot = Bot(
        token=BOT_TOKEN,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    monitor_task = asyncio.create_task(alarm_monitor_loop(bot))
    try:
        while True:
            try:
                logger.info("Попытка запуска Telegram-бота...")
                await dp.start_polling(bot)
                break
            except Exception as e:
                logger.error(f"Сбой подключения к Telegram ({e}). Повтор через 10 сек...")
                await asyncio.sleep(10)
    finally:
        monitor_task.cancel()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())