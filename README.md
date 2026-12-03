# 🏭 IIoT Pro Line — Промышленный мониторинг линии розлива

Полноценная IIoT-система сбора телеметрии, контроля аварий в реальном времени и формирования сменных отчетов для производственных линий (Modbus TCP/RTU + MQTT + SQLite + Telegram + Excel).

## 🏗 Архитектура системы

- **Сбор данных (Edge):** Modbus TCP/RTU (`pymodbus`), весовой терминал (`pyserial`), детекция брака (CV).
- **Шина сообщений:** MQTT (`paho-mqtt`) с разделением топиков телеметрии и аварий.
- **Хранение:** SQLite в режиме WAL (`telemetry`, `alarms`, `shift_stats`).
- **Уведомления и аналитика:** Telegram-бот (`aiogram 3`) с антиспамом и генератор сменных Excel-отчетов (`openpyxl`).

## 🚀 Быстрый запуск

1. Клонируйте репозиторий и создайте виртуальное окружение:
   ```bash
   git clone https://github.com/viktor-plc-dev/iiot_pro_line.git
   cd iiot_pro_line
   python -m venv venv
   venv\Scripts\activate
   pip install -r requirements.txt
   ```
2. Скопируйте `.env.example` в `.env` и заполните свои параметры (`BOT_TOKEN`, `CHAT_ID`, настройки Modbus/MQTT).
3. Запустите всю систему одной командой:
   ```bash
   python run_system.py
   ```
