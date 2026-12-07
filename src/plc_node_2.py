import os
import time
from dataclasses import asdict
from dotenv import load_dotenv
from src.mqtt_bus import IndustrialMQTTClient
from src.logger import setup_logger
from src.modbus_driver import (
    BottlingPLCDriver,
    LineTelemetry,
    decode_alarm_mask,
    registers_to_float,
)

load_dotenv()
logger = setup_logger(name="PLC_NODE_2_OWEN")


def read_owen_telemetry(plc: BottlingPLCDriver) -> LineTelemetry | None:
    """Читает регистры 0..7 с ОВЕН ПЛК110 (учитывая порядок слов FLOAT32 в CODESYS V2.3)."""
    if not plc.connect():
        return None
    try:
        response = plc.client.read_holding_registers(
            address=0, count=8, device_id=plc.slave_id
        )
        if response.isError():
            logger.warning(f"ОВЕН ПЛК110 вернул ошибку Modbus: {response}")
            return None

        regs = response.registers
        alarm_mask = regs[7]
        return LineTelemetry(
            status=regs[0],
            speed_bpm=regs[1],
            temperature_c=registers_to_float(regs[2:4], word_swap=True),
            pressure_bar=registers_to_float(regs[4:6], word_swap=True),
            bottles_count=regs[6],
            alarm_mask=alarm_mask,
            active_alarms=decode_alarm_mask(alarm_mask),
        )
    except Exception as err:
        logger.error(f"Сбой чтения ОВЕН ПЛК110: {err}")
        plc.close()
        return None


def main() -> None:
    host = os.getenv("PLC2_HOST", "10.0.6.10")
    port = int(os.getenv("PLC2_PORT", "502"))
    slave_id = int(os.getenv("PLC2_SLAVE_ID", "1"))
    topic_prefix = os.getenv("PLC2_TOPIC_PREFIX", "factory/line_02")
    poll_sec = float(os.getenv("POLL_INTERVAL_SEC", "1.0"))

    plc = BottlingPLCDriver(mode="TCP", host=host, port=port, slave_id=slave_id)
    bus = IndustrialMQTTClient(client_id="plc_line2_owen_driver")
    bus.connect()

    last_alarm_mask: int | None = None
    last_link_state: bool | None = None

    try:
        while True:
            telemetry = read_owen_telemetry(plc)

            if telemetry is not None:
                if last_link_state is not True:
                    bus.publish_json("plc2/link", {"plc_connected": True}, qos=1, retain=True)
                    last_link_state = True

                data = asdict(telemetry)
                bus.publish_json("plc2/telemetry", data, qos=0, retain=False)

                logger.info(
                    f"[ОВЕН ПЛК110] Статус={telemetry.status} | "
                    f"Скорость={telemetry.speed_bpm} бут/мин | "
                    f"T={telemetry.temperature_c}°C | "
                    f"P={telemetry.pressure_bar} бар | "
                    f"Бут={telemetry.bottles_count}"
                )

                if telemetry.alarm_mask != last_alarm_mask:
                    alarm_payload = {
                        "line": "ОВЕН ПЛК110-60 (Участок 2)",
                        "alarm_mask": telemetry.alarm_mask,
                        "active_alarms": telemetry.active_alarms,
                        "is_alarm": telemetry.alarm_mask > 0,
                    }
                    bus.publish_json("plc2/alarms", alarm_payload, qos=1, retain=True)
                    last_alarm_mask = telemetry.alarm_mask
                    logger.warning(
                        f"[ОВЕН ПЛК110] Изменение статуса аварий: {alarm_payload}"
                    )
            else:
                if last_link_state is not False:
                    bus.publish_json(
                        f"{topic_prefix}/plc/link",
                        {"plc_connected": False},
                        qos=1,
                        retain=True,
                    )
                    last_link_state = False

            time.sleep(poll_sec)

    except KeyboardInterrupt:
        logger.info("Остановка узла ОВЕН ПЛК110...")
    finally:
        plc.close()
        bus.stop()


if __name__ == "__main__":
    main()
