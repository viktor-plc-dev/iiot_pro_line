import asyncio
import random
import struct
from pymodbus.server import ModbusTcpServer
from pymodbus.simulator import DataType, SimData, SimDevice

from src.config import load_config
from src.logger import setup_logger

logger = setup_logger(name="PLC_SIM")


def float_to_registers(value: float) -> list[int]:
    """Упаковывает FLOAT32 в два 16-битных регистра (Big-Endian)."""
    raw_bytes = struct.pack(">f", value)
    reg_high, reg_low = struct.unpack(">HH", raw_bytes)
    return [reg_high, reg_low]


async def update_plc_process(server: ModbusTcpServer, slave_id: int) -> None:
    """Фоновый цикл симуляции физического процесса линии розлива."""
    bottles_count = 0
    tick = 0

    while True:
        tick += 1

        # Каждые 20 секунд на 5 секунд имитируем аварию на линии
        if 15 <= (tick % 20) <= 19:
            status = 2  # Авария
            speed = 0
            temperature = round(random.uniform(25.5, 27.0), 2)
            pressure = round(random.uniform(0.6, 0.9), 2)
            # Битовая маска: бит 2 (4 - падение давления) + бит 3 (8 - затор) = 12
            alarm_mask = 12
        else:
            status = 1  # Штатная работа
            speed = random.randint(118, 122)
            temperature = round(random.uniform(18.2, 19.5), 2)
            pressure = round(random.uniform(2.35, 2.55), 2)
            alarm_mask = 0
            bottles_count = (bottles_count + 2) % 65535

        registers = [
            status,
            speed,
            *float_to_registers(temperature),
            *float_to_registers(pressure),
            bottles_count,
            alarm_mask,
        ]

        # Записываем блок Holding Registers (код функции 3) начиная с адреса 0
        await server.async_setValues(slave_id, 3, 0, registers)
        await asyncio.sleep(1.0)


async def run_plc_simulator() -> None:
    config = load_config()

    # Современная модель устройства в PyModbus 3.13+: 20 регистров начиная с адреса 0
    device = SimDevice(
        id=config.plc_slave_id,
        simdata=[SimData(0, count=20, datatype=DataType.REGISTERS)],
    )
    server = ModbusTcpServer(
        context=device,
        address=(config.plc_host, config.plc_port),
    )

    logger.info(
        f"Запуск имитатора ПЛК ({config.line_name}) на {config.plc_host}:{config.plc_port} "
        f"(Device ID: {config.plc_slave_id})"
    )

    asyncio.create_task(update_plc_process(server, config.plc_slave_id))
    await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(run_plc_simulator())
    except KeyboardInterrupt:
        logger.info("Имитатор ПЛК остановлен оператором.")
