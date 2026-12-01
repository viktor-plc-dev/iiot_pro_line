import time
from src.logger import setup_logger
from src.mqtt_bus import IndustrialMQTTClient

logger = setup_logger(name="BUS_MONITOR")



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
