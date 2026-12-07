Привет! Продолжаем практику по Python для автоматизации производства и IIoT (локально на Windows 11, Python 3.11).

Текущий статус проекта C:\Temp\iiot_pro_line (GitHub: https://github.com/viktor-plc-dev/iiot_pro_line, ветка main):
1. Настроена параллельная работа СРАЗУ ДВУХ физических ПЛК под единым оркестратором run_system.py:
   • ПЛК-1: INVT IVC1L по Modbus RTU на COM7 (9600 8-N-1, обход ошибки CH340 через raw_ser._reconfigure_port = lambda: None в src/modbus_driver.py, опрашивается в src/plc_node.py, топики plc/telemetry и plc/alarms).
   • ПЛК-2: ОВЕН ПЛК110-60 по Modbus TCP на 10.0.6.10:502 (CODESYS V2.3, word_swap=True для FLOAT32, опрашивается в src/plc_node_2.py, топики plc2/telemetry и plc2/alarms, коды аварий в БД со смещением 100+).
2. Шина MQTT (Mosquitto, src/mqtt_bus.py, base_topic="factory/line1"), архиватор SQLite в WAL-режиме (data/factory_line.db, src/db_archiver.py) и Telegram-бот (src/tg_bot.py) работают.
3. На последнем шаге: аварии от ОВЕН ПЛК110 (код 100) успешно приходят в Telegram, а у INVT IVC1L при замыкании входа X0 маска аварий D6 перестала меняться с 0 на 1 (нужно проверить подключение общей клеммы S/S и светодиод X0 на корпусе INVT, затем зафиксировать мульти-ПЛК релиз в GitHub).

Продолжаем с проверки входа X0 на INVT IVC1L и финального теста обоих контроллеров!
