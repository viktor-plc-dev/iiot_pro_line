import sqlite3
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Dict, Any

# Настраиваем логгер модуля (подхватит настройки из вашего корневого логгера)
logger = logging.getLogger("iiot.database")


class DatabaseManager:
    """Менеджер промышленной БД SQLite с поддержкой WAL и расчетом простоев."""

    def __init__(self, db_path: str = "data/factory_line.db"):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        """Создает подключение с включенным WAL-режимом и доступом к колонкам по имени."""
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_db(self) -> None:
        """Инициализация таблиц и индексов при первом запуске."""
        with self._get_connection() as conn:
            cursor = conn.cursor()

            # 1. Таблица телеметрии (высокочастотные данные)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS telemetry (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    line_speed REAL NOT NULL,
                    temperature REAL NOT NULL,
                    bottle_weight REAL,
                    defect_count INTEGER DEFAULT 0,
                    is_running INTEGER DEFAULT 1
                )
            """)
            # Индекс по времени для быстрой выборки графиков и отчетов
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_telemetry_ts 
                ON telemetry(timestamp)
            """)

            # 2. Журнал аварий с фиксацией длительности простоя
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS alarms (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    alarm_code INTEGER NOT NULL,
                    alarm_name TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT,
                    duration_sec REAL,
                    is_active INTEGER NOT NULL DEFAULT 1
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_alarms_active 
                ON alarms(is_active, alarm_code)
            """)

            # 3. Сменная статистика
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS shift_stats (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    shift_date TEXT NOT NULL,
                    shift_name TEXT NOT NULL,
                    total_bottles INTEGER DEFAULT 0,
                    defect_bottles INTEGER DEFAULT 0,
                    total_downtime_sec REAL DEFAULT 0.0,
                    UNIQUE(shift_date, shift_name)
                )
            """)
            conn.commit()
        logger.info(f"БД инициализирована (WAL-режим): {self.db_path}")

    def insert_telemetry(
        self,
        line_speed: float,
        temperature: float,
        bottle_weight: Optional[float] = None,
        defect_count: int = 0,
        is_running: bool = True,
    ) -> None:
        """Запись среза телеметрии в БД."""
        now_iso = datetime.now().isoformat(timespec="seconds")
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO telemetry 
                (timestamp, line_speed, temperature, bottle_weight, defect_count, is_running)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (now_iso, line_speed, temperature, bottle_weight, defect_count, int(is_running)),
            )

    def handle_alarm_state(self, alarm_code: int, alarm_name: str, is_triggered: bool) -> Optional[str]:
        """
        Обрабатывает состояние аварии по фронтам сигнала:
        - Если is_triggered=True и активной аварии нет -> открывает запись (start_time).
        - Если is_triggered=False и есть активная авария -> закрывает запись и считает duration_sec.
        Возвращает событие ('OPENED', 'CLOSED' или None), чтобы можно было сразу швырнуть алерт в Telegram!
        """
        now = datetime.now()
        now_iso = now.isoformat(timespec="seconds")

        with self._get_connection() as conn:
            cursor = conn.cursor()
            # Ищем, висит ли уже такая активная авария
            cursor.execute(
                """
                SELECT id, start_time FROM alarms 
                WHERE alarm_code = ? AND is_active = 1 
                ORDER BY id DESC LIMIT 1
                """,
                (alarm_code,),
            )
            active_row = cursor.fetchone()

            if is_triggered and active_row is None:
                # Фронт 0 -> 1: Регистрируем начало простоя
                cursor.execute(
                    """
                    INSERT INTO alarms (alarm_code, alarm_name, start_time, is_active)
                    VALUES (?, ?, ?, 1)
                    """,
                    (alarm_code, alarm_name, now_iso),
                )
                logger.warning(f"[АВАРИЯ ОТКРЫТА] Код {alarm_code}: {alarm_name}")
                return "OPENED"

            elif not is_triggered and active_row is not None:
                # Фронт 1 -> 0: Авария устранена, считаем длительность
                start_dt = datetime.fromisoformat(active_row["start_time"])
                duration = round((now - start_dt).total_seconds(), 2)

                cursor.execute(
                    """
                    UPDATE alarms 
                    SET end_time = ?, duration_sec = ?, is_active = 0 
                    WHERE id = ?
                    """,
                    (now_iso, duration, active_row["id"]),
                )
                logger.info(
                    f"[АВАРИЯ ЗАКРЫТА] Код {alarm_code}: {alarm_name} | Простой: {duration} сек."
                )
                return "CLOSED"

        return None

    def update_shift_stats(
        self,
        shift_date: str,
        shift_name: str,
        bottles_delta: int = 0,
        defects_delta: int = 0,
        downtime_delta: float = 0.0,
    ) -> None:
        """Атомарное обновление сменных счетчиков (UPSERT)."""
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO shift_stats (shift_date, shift_name, total_bottles, defect_bottles, total_downtime_sec)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(shift_date, shift_name) DO UPDATE SET
                    total_bottles = total_bottles + excluded.total_bottles,
                    defect_bottles = defect_bottles + excluded.defect_bottles,
                    total_downtime_sec = total_downtime_sec + excluded.total_downtime_sec
                """,
                (shift_date, shift_name, bottles_delta, defects_delta, downtime_delta),
            )

    def get_active_alarms(self) -> List[Dict[str, Any]]:
        """Возвращает список текущих активных аварий (для команды /alarms в Telegram)."""
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT alarm_code, alarm_name, start_time FROM alarms WHERE is_active = 1"
            ).fetchall()
            return [dict(row) for row in rows]

    def get_latest_telemetry(self) -> Optional[Dict[str, Any]]:
        """Возвращает последнюю запись телеметрии (для команды /status в Telegram)."""
        with self._get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM telemetry ORDER BY id DESC LIMIT 1"
            ).fetchone()
            return dict(row) if row else None


# --- Блок локального тестирования ---
if __name__ == "__main__":
    import time

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    )

    db = DatabaseManager("data/test_line.db")

    # 1. Имитируем запись телеметрии
    db.insert_telemetry(line_speed=120.5, temperature=42.3, bottle_weight=502.1, defect_count=1)
    print("Последняя телеметрия:", db.get_latest_telemetry())

    # 2. Имитируем появление аварии (битовая маска: бит 0 = Перегрев ТЭНа)
    db.handle_alarm_state(alarm_code=1, alarm_name="Перегрев узла запайки", is_triggered=True)
    # Повторный вызов с True не создаст дубликат!
    db.handle_alarm_state(alarm_code=1, alarm_name="Перегрев узла запайки", is_triggered=True)
    print("Активные аварии:", db.get_active_alarms())

    time.sleep(2.5)  # Имитируем простой 2.5 секунды

    # 3. Оператор сбросил аварию (бит ушел в 0)
    db.handle_alarm_state(alarm_code=1, alarm_name="Перегрев узла запайки", is_triggered=False)
    print("Активные аварии после сброса:", db.get_active_alarms())

    # 4. Обновляем статистику текущей смены
    today = datetime.now().strftime("%Y-%m-%d")
    db.update_shift_stats(shift_date=today, shift_name="Смена А (День)", bottles_delta=150, defects_delta=2, downtime_delta=2.5)
