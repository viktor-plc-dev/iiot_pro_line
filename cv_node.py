import logging
import random
import time
from mqtt_bus import IndustrialMQTTClient

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("cv_node")

DEFECT_TYPES = ["ok", "ok", "ok", "ok", "no_cap", "skewed_label"]


def main():
    bus = IndustrialMQTTClient(client_id="cv_camera_1")
    bus.connect()

    bottle_counter = 0
    try:
        while True:
            bottle_counter += 1
            result = random.choice(DEFECT_TYPES)
            confidence = round(random.uniform(0.88, 0.99), 2)
            is_defect = result != "ok"

            payload = {
                "bottle_id": bottle_counter,
                "class": result,
                "confidence": confidence,
                "defect": is_defect,
            }
            bus.publish_json("cv/inspection", payload, qos=1 if is_defect else 0)
            if is_defect:
                logger.warning(f"ОТК Камера: обнаружен брак #{bottle_counter} -> {result} ({confidence})")
            else:
                logger.info(f"ОТК Камера: бутылка #{bottle_counter} норма ({confidence})")
            time.sleep(2.0)
    except KeyboardInterrupt:
        logger.info("Остановка узла машинного зрения...")
    finally:
        bus.stop()


if __name__ == "__main__":
    main()
