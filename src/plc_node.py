import time
from dataclasses import asdict
from src.mqtt_bus import IndustrialMQTTClient
from src.logger import setup_logger
from src.modbus_driver import BottlingPLCDriver  # поправь путь, если файл в корне

logger = setup_logger(name="PLC_NODE")


def main():
    plc = BottlingPLCDriver(host="127.0.0.1", port=5020, slave_id=1)
    bus = IndustrialMQTTClient(client_id="plc_line1_driver")
    bus.connect()

    last_alarm_mask: int | None = None

    try:
        while True:
            telemetry = plc.read_telemetry()

            if telemetry is not None:
                data = asdict(telemetry)

                # 1. Публикуем общую телеметрию (быстрый поток, QoS 0)
                bus.publish_json("plc/telemetry", data, qos=0, retain=False)

                # 2. Публикуем аварии ТОЛЬКО при изменении маски (QoS 1, retain=True)
                if telemetry.alarm_mask != last_alarm_mask:
                    alarm_payload = {
                        "alarm_mask": telemetry.alarm_mask,
                        "active_alarms": telemetry.active_alarms,
                        "is_alarm": telemetry.alarm_mask > 0,
                    }
                    bus.publish_json("plc/alarms", alarm_payload, qos=1, retain=True)
                    last_alarm_mask = telemetry.alarm_mask
                    logger.warning(f"Изменение статуса аварий ПЛК: {alarm_payload}")
            else:
                # Сигнализируем в шину, что ПЛК не отвечает
                bus.publish_json("plc/link", {"plc_connected": False}, qos=1, retain=True)

            time.sleep(1.0)

    except KeyboardInterrupt:
        logger.info("Остановка узла ПЛК...")
    finally:
        plc.close()
        bus.stop()


if __name__ == "__main__":
    main()
