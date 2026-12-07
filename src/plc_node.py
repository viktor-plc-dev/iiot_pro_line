import time
from dataclasses import asdict
from src.config import load_config
from src.mqtt_bus import IndustrialMQTTClient
from src.logger import setup_logger
from src.modbus_driver import BottlingPLCDriver

logger = setup_logger(name="PLC_NODE")


def main() -> None:
    config = load_config()

    plc = BottlingPLCDriver(
        mode=config.plc_mode,
        host=config.plc_host,
        port=config.plc_port,
        serial_port=config.plc_serial_port,
        baudrate=config.plc_baudrate,
        parity=config.plc_parity,
        stopbits=config.plc_stopbits,
        bytesize=config.plc_bytesize,
        slave_id=config.plc_slave_id,
    )
    bus = IndustrialMQTTClient(client_id="plc_line1_driver")
    bus.connect()

    last_alarm_mask: int | None = None
    last_link_state: bool | None = None

    try:
        while True:
            telemetry = plc.read_telemetry()

            if telemetry is not None:
                if last_link_state is not True:
                    bus.publish_json("plc/link", {"plc_connected": True}, qos=1, retain=True)
                    last_link_state = True

                data = asdict(telemetry)

                # 1. Публикуем общую телеметрию (быстрый поток, QoS 0)
                bus.publish_json("plc/telemetry", data, qos=0, retain=False)
                logger.info(
                    f"[INVT IVC1L] Бут={telemetry.bottles_count} | "
                    f"T={telemetry.temperature_c}°C | Маска_аварий={telemetry.alarm_mask}"
                )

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
                if last_link_state is not False:
                    bus.publish_json("plc/link", {"plc_connected": False}, qos=1, retain=True)
                    last_link_state = False

            time.sleep(config.poll_interval_sec)

    except KeyboardInterrupt:
        logger.info("Остановка узла ПЛК...")
    finally:
        plc.close()
        bus.stop()


if __name__ == "__main__":
    main()
