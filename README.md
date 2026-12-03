# 🏭 IIoT Pro Line — Промышленный мониторинг линии розлива

Полноценная IIoT-система сбора телеметрии, контроля аварий в реальном времени и формирования сменных отчетов для производственных линий (Modbus TCP/RTU + MQTT + SQLite + Telegram + Excel).

## 🏗 Архитектура решения

```text
[ПЛК INVT / Симулятор] ──(Modbus TCP/RTU)──┐
[Весы (RS-232/COM)]     ──(pyserial)────────┼──► [Edge Nodes (Python)] ──► [MQTT Broker (Mosquitto)]
[Камера ОТК (CV)]       ──(OpenCV)──────────┘                                       │
                                                    ┌───────────────────────────────┴───────────────────────────────┐
                                                    ▼                                                               ▼
                                         [SQLite DB (WAL-режим)]                                        [Telegram Bot (aiogram 3)]
                                         (telemetry, alarms, shift_stats)                               (Алерты + Антиспам 24/7)
                                                    │                                                               ▲
                                                    ▼                                                               │
                                         [Excel Shift Reports (openpyxl)] ──────(Отправка .xlsx по /report)─────────┘
```

## 🚀 Быстрый запуск

1. Клонируйте репозиторий и создайте виртуальное окружение:
   ```bash
   git clone https://github.com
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
