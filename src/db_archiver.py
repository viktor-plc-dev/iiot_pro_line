import time
from datetime import datetime
from src.logger import setup_logger
from src.mqtt_bus import IndustrialMQTTClient
from src.database import DatabaseManager

logger = setup_logger(name="DB_ARCHIVER")

db = DatabaseManager("data/factory_line.db")

# Расшифровка битов маски аварий (для записи в журнал alarms)
ALARM_MAP = {
    0: "Аварийный стоп (Бит 0)",
    1: "Перегрев узла запайки (Бит 1)",
    2: "Затор / обрыв этикетки (Бит 2)",
    3: "Низкое давление воздуха (Бит 3)",
}

# Текущее состояние линии (собираем данные со всех датчиков в один срез)
current_state = {
    "line_speed": 0.0,
    "temperature": 0.0,
    "bottle_weight": None,
    "defect_count": 0,
    "is_running": True,
}


def on_mqtt_message(topic: str, payload: dict) -> None:
    if "/status/" in topic:
        return

    # 1. Топик аварий ПЛК -> пишем в таблицу alarms (только при изменении статуса!)
    if topic.endswith("/plc/alarms"):
        mask = int(payload.get("alarm_mask", 0))
        for bit, name in ALARM_MAP.items():
            is_triggered = bool(mask & (1 << bit))
            db.handle_alarm_state(alarm_code=bit, alarm_name=name, is_triggered=is_triggered)
        return

    # 2. Обновляем вес с весов (если нода весов запущена)
    if "scales" in topic:
        current_state["bottle_weight"] = payload.get("weight", current_state["bottle_weight"])
        return

    # 3. Обновляем брак с камеры (если нода камеры запущена)
    if "cv" in topic or "camera" in topic:
        if payload.get("is_defect"):
            current_state["defect_count"] += 1
        return

       # 4. Телеметрия ПЛК -> точные ключи из plc_node.py
    if topic.endswith("/plc/telemetry"):
        current_state["line_speed"] = float(payload.get("speed_bpm", 0.0))
        current_state["temperature"] = float(payload.get("temperature_c", 0.0))
        current_state["is_running"] = payload.get("status") in ("RUN", "RUNNING", 1, True)

        db.insert_telemetry(**current_state)
        logger.info(f"Записана телеметрия: {current_state}")



if __name__ == "__main__":
    mqtt_client = IndustrialMQTTClient(client_id="db_archiver", base_topic="factory/line1")
    mqtt_client.connect()
    time.sleep(0.5)
    mqtt_client.subscribe("#", on_mqtt_message)

    logger.info("Архиватор запущен. Жду данные с линии... (Ctrl+C для выхода)")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        mqtt_client.stop()
