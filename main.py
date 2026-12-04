import time
from src.config import load_config
from src.logger import setup_logger
from src.modbus_driver import BottlingPLCDriver


def main() -> None:
    try:
        config = load_config()
    except ValueError as err:
        print(f"[FATAL] Ошибка конфигурации: {err}")
        return

    logger = setup_logger(name="MAIN", log_level=config.log_level)
    logger.info(f"Запуск мониторинга линии: {config.line_name} (Режим: {config.plc_mode})")

    driver = BottlingPLCDriver(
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

    try:
        while True:
            data = driver.read_telemetry()
            if data is None:
                logger.warning("Нет данных от ПЛК. Повторная попытка через 2 сек...")
                time.sleep(2.0)
                continue

            if data.active_alarms:
                logger.error(
                    f"[АВАРИЯ] Статус={data.status} | Скорость={data.speed_bpm} бут/мин | "
                    f"T={data.temperature_c}°C | P={data.pressure_bar} бар | "
                    f"Причины: {', '.join(data.active_alarms)}"
                )
            else:
                logger.info(
                    f"[РАБОТА] Бут={data.bottles_count} | Скорость={data.speed_bpm} бут/мин | "
                    f"T={data.temperature_c}°C | P={data.pressure_bar} бар"
                )

            time.sleep(config.poll_interval_sec)

    except KeyboardInterrupt:
        logger.info("Остановка программы пользователем...")
    finally:
        driver.close()


if __name__ == "__main__":
    main()
