import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class AppConfig:
    line_name: str
    log_level: str
    plc_host: str
    plc_port: int
    plc_slave_id: int
    poll_interval_sec: float
    mqtt_broker: str
    mqtt_port: int
    mqtt_base_topic: str
    db_path: str
    tg_bot_token: str
    tg_admin_chat_id: int
    tg_alarm_cooldown_sec: int
    tg_proxy_url: str


def load_config() -> AppConfig:
    """Читает настройки из .env, приводит к нужным типам и проверяет их."""
    plc_host = os.getenv("PLC_HOST")
    if not plc_host:
        raise ValueError("Критическая ошибка: в .env не задан PLC_HOST!")

    return AppConfig(
        line_name=os.getenv("LINE_NAME", "Unknown_Line"),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
        plc_host=plc_host,
        plc_port=int(os.getenv("PLC_PORT", "502")),
        plc_slave_id=int(os.getenv("PLC_SLAVE_ID", "1")),
        poll_interval_sec=float(os.getenv("POLL_INTERVAL_SEC", "1.0")),
        mqtt_broker=os.getenv("MQTT_BROKER", "127.0.0.1"),
        mqtt_port=int(os.getenv("MQTT_PORT", "1883")),
        mqtt_base_topic=os.getenv("MQTT_BASE_TOPIC", "factory/default"),
        db_path=os.getenv("DB_PATH", "data/factory_line.db"),
        tg_bot_token=os.getenv("TG_BOT_TOKEN", "").strip(),
        tg_admin_chat_id=int(os.getenv("TG_ADMIN_CHAT_ID", "0")),
        tg_alarm_cooldown_sec=int(os.getenv("TG_ALARM_COOLDOWN_SEC", "300")),
        tg_proxy_url=os.getenv("TG_PROXY_URL", "").strip(),
    )
