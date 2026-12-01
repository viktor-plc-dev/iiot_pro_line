import struct
from dataclasses import dataclass
from typing import Optional
from pymodbus.client import ModbusTcpClient
from pymodbus.exceptions import ModbusException

from src.logger import setup_logger

logger = setup_logger(name="MODBUS_DRV")

ALARM_BITS: dict[int, str] = {
    0: "Аварийный стоп (E-Stop)",
    1: "Перегрев двигателя конвейера",
    2: "Падение давления в магистрали розлива",
    3: "Затор бутылок на выходе",
}


@dataclass
class LineTelemetry:
    status: int
    speed_bpm: int
    temperature_c: float
    pressure_bar: float
    bottles_count: int
    alarm_mask: int
    active_alarms: list[str]


def registers_to_float(registers: list[int]) -> float:
    """Склеивает два 16-битных регистра обратно в FLOAT32."""
    raw_bytes = struct.pack(">HH", registers[0], registers[1])
    return round(struct.unpack(">f", raw_bytes)[0], 2)


def decode_alarm_mask(mask: int) -> list[str]:
    """Разбирает 16-битную маску на список активных аварий."""
    alarms = []
    for bit, description in ALARM_BITS.items():
        if mask & (1 << bit):
            alarms.append(description)
    return alarms


class BottlingPLCDriver:
    """Отказоустойчивый Modbus TCP драйвер линии розлива."""

    def __init__(self, host: str, port: int, slave_id: int, timeout: float = 2.0) -> None:
        self.host = host
        self.port = port
        self.slave_id = slave_id
        self.client = ModbusTcpClient(host=host, port=port, timeout=timeout)
        self._is_connected = False

    def connect(self) -> bool:
        """Устанавливает соединение с ПЛК."""
        if self.client.connected:
            return True

        connected = self.client.connect()
        if connected and not self._is_connected:
            logger.info(f"Связь с ПЛК {self.host}:{self.port} установлена.")
            self._is_connected = True
        elif not connected:
            if self._is_connected:
                logger.error(f"Потеряна связь с ПЛК {self.host}:{self.port}!")
            self._is_connected = False
        return connected

    def read_telemetry(self) -> Optional[LineTelemetry]:
        """Читает блок регистров 0..7 и возвращает структурированную телеметрию."""
        if not self.connect():
            return None

        try:
            response = self.client.read_holding_registers(
                address=0, count=8, device_id=self.slave_id
            )
            if response.isError():
                logger.warning(f"ПЛК вернул ошибку Modbus: {response}")
                return None

            regs = response.registers
            alarm_mask = regs[7]

            return LineTelemetry(
                status=regs[0],
                speed_bpm=regs[1],
                temperature_c=registers_to_float(regs[2:4]),
                pressure_bar=registers_to_float(regs[4:6]),
                bottles_count=regs[6],
                alarm_mask=alarm_mask,
                active_alarms=decode_alarm_mask(alarm_mask),
            )

        except (ModbusException, OSError) as err:
            logger.error(f"Сбой при чтении данных с ПЛК: {err}")
            self.client.close()
            self._is_connected = False
            return None

    def close(self) -> None:
        """Корректно закрывает TCP-соединение."""
        self.client.close()
        self._is_connected = False
        logger.info("Соединение с ПЛК закрыто.")
