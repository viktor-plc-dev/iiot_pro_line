import struct
from dataclasses import dataclass
from typing import Optional, Union
import serial
from pymodbus.client import ModbusTcpClient, ModbusSerialClient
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


def registers_to_float(registers: list[int], word_swap: bool = True) -> float:
    """Склеивает два 16-битных регистра обратно в FLOAT32."""
    r0, r1 = (registers[1], registers[0]) if word_swap else (registers[0], registers[1])
    raw_bytes = struct.pack(">HH", r0, r1)
    return round(struct.unpack(">f", raw_bytes)[0], 2)


def registers_to_dint(registers: list[int], word_swap: bool = True) -> int:
    """Склеивает два 16-битных регистра в 32-битное целое DINT."""
    r0, r1 = (registers[1], registers[0]) if word_swap else (registers[0], registers[1])
    raw_bytes = struct.pack(">HH", r0, r1)
    return struct.unpack(">i", raw_bytes)[0]


def decode_alarm_mask(mask: int) -> list[str]:
    """Разбирает 16-битную маску на список активных аварий."""
    alarms = []
    for bit, description in ALARM_BITS.items():
        if mask & (1 << bit):
            alarms.append(description)
    return alarms


class BottlingPLCDriver:
    """Отказоустойчивый Modbus TCP/RTU драйвер линии розлива."""

    def __init__(
        self,
        mode: str = "TCP",
        host: str = "127.0.0.1",
        port: int = 502,
        serial_port: str = "COM7",
        baudrate: int = 9600,
        parity: str = "N",
        stopbits: int = 1,
        bytesize: int = 8,
        slave_id: int = 1,
        timeout: float = 2.0,
    ) -> None:
        self.mode = mode.upper()
        self.serial_port = serial_port
        self.baudrate = baudrate
        self.parity = parity
        self.stopbits = stopbits
        self.bytesize = bytesize
        self.timeout = timeout
        self.slave_id = slave_id
        self._is_connected = False

        if self.mode == "RTU":
            self.target = f"{serial_port} ({baudrate} 8-{parity}-{stopbits})"
            self.client: Union[ModbusTcpClient, ModbusSerialClient] = ModbusSerialClient(
                port=serial_port,
                baudrate=baudrate,
                parity=parity,
                stopbits=stopbits,
                bytesize=bytesize,
                timeout=timeout,
            )
        else:
            self.target = f"{host}:{port}"
            self.client = ModbusTcpClient(host=host, port=port, timeout=timeout)

    def connect(self) -> bool:
        """Устанавливает соединение с ПЛК."""
        if self.client.connected:
            return True

        if self.mode == "RTU":
            try:
                raw_ser = serial.Serial()
                raw_ser.port = self.serial_port
                raw_ser.baudrate = self.baudrate
                raw_ser.parity = self.parity
                raw_ser.stopbits = self.stopbits
                raw_ser.bytesize = self.bytesize
                raw_ser.timeout = self.timeout
                # Обход ошибки Win32 #31 (SetCommState) на драйвере CH340 в Windows 11
                raw_ser._reconfigure_port = lambda: None
                raw_ser.open()

                self.client.socket = raw_ser
                if not self._is_connected:
                    logger.info(f"Связь с ПЛК [RTU] {self.target} установлена.")
                    self._is_connected = True
                return True
            except Exception as err:
                if self._is_connected:
                    logger.error(f"Потеряна связь с ПЛК [RTU] {self.target}: {err}")
                self._is_connected = False
                return False

        connected = self.client.connect()
        if connected and not self._is_connected:
            logger.info(f"Связь с ПЛК [{self.mode}] {self.target} установлена.")
            self._is_connected = True
        elif not connected:
            if self._is_connected:
                logger.error(f"Потеряна связь с ПЛК [{self.mode}] {self.target}!")
            self._is_connected = False
        return connected
    
    def read_telemetry(self) -> Optional[LineTelemetry]:
        """Читает блок регистров D0..D7 и возвращает структурированную телеметрию."""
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

            if self.mode == "RTU":
                alarm_mask = regs[6]  # D6 <- MOV K4X0 D6
                return LineTelemetry(
                    status=1 if alarm_mask == 0 else 2,
                    speed_bpm=regs[2],
                    temperature_c=registers_to_float(regs[0:2], word_swap=False),
                    pressure_bar=3.5,
                    bottles_count=registers_to_dint(regs[4:6], word_swap=False),
                    alarm_mask=alarm_mask,
                    active_alarms=decode_alarm_mask(alarm_mask),
                )

            alarm_mask = regs[7]
            return LineTelemetry(
                status=regs[0],
                speed_bpm=regs[1],
                temperature_c=registers_to_float(regs[2:4], word_swap=False),
                pressure_bar=registers_to_float(regs[4:6], word_swap=False),
                bottles_count=regs[6],
                alarm_mask=alarm_mask,
                active_alarms=decode_alarm_mask(alarm_mask),
            )

        except (ModbusException, OSError) as err:
            logger.error(f"Сбой при чтении данных с ПЛК: {err}")
            self.close()
            return None

    def close(self) -> None:
        """Корректно закрывает соединение."""
        try:
            if getattr(self.client, "socket", None) is not None:
                self.client.socket.close()
            self.client.close()
        except Exception:
            pass
        self._is_connected = False
        logger.info("Соединение с ПЛК закрыто.")
