import logging
import time
from mqtt_bus import IndustrialMQTTClient

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("monitor")


def handle_bus_message(topic: str, payload: dict):
    logger.info(f"Шина [{topic}] -> {payload}")


def main():
    monitor = IndustrialMQTTClient(client_id="central_monitor")
    monitor.connect()
    time.sleep(0.5)
    monitor.subscribe("#", handle_bus_message)

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        logger.info("Остановка монитора...")
    finally:
        monitor.stop()


if __name__ == "__main__":
    main()
