import logging
import random
import time
from typing import Optional
import serial
from mqtt_bus import IndustrialMQTTClient

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("scales_node")


def read_weight_from_serial(ser: Optional[serial.Serial]) -> float:
    if ser and ser.is_open:
        # Типовой протокол весов: строка вида "ST,GS,+00502.4g\r\n"
        line = ser.readline().decode("ascii", errors="ignore").strip()
        if line:
            cleaned = "".join(ch for ch in line if ch.isdigit() or ch in ".-")
            if cleaned:
                return float(cleaned)
    # Имитация конвейерных весов: номинал 500 г, редкий недолив ~465 г
    if random.random() < 0.08:
        return round(random.uniform(460.0, 478.0), 1)
    return round(random.normalvariate(500.0, 2.5), 1)


def main():
    bus = IndustrialMQTTClient(client_id="scales_com1")
    bus.connect()

    ser = None
    # Для реальных весов указать порт, например "COM3"
    com_port = None
    if com_port:
        try:
            ser = serial.Serial(com_port, baudrate=9600, timeout=1.0)
            logger.info(f"Открыт порт весов {com_port}")
        except serial.SerialException as e:
            logger.error(f"Ошибка COM-порта {com_port}: {e}. Переход в режим имитации.")

    try:
        while True:
            weight = read_weight_from_serial(ser)
            is_reject = weight < 485.0 or weight > 515.0
            payload = {
                "weight_g": weight,
                "nominal_g": 500.0,
                "reject": is_reject,
            }
            bus.publish_json("scales/weight", payload, qos=1 if is_reject else 0)
            logger.info(f"Взвешивание: {weight} г | Брак по весу: {is_reject}")
            time.sleep(1.5)
    except KeyboardInterrupt:
        logger.info("Остановка узла весов...")
    finally:
        if ser and ser.is_open:
            ser.close()
        bus.stop()


if __name__ == "__main__":
    main()
