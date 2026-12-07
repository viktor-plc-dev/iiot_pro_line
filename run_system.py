import logging
import subprocess
import sys
import time
from pathlib import Path
from src.config import load_config

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | ORCHESTRATOR | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
logger = logging.getLogger("ORCHESTRATOR")


def build_modules_list(plc_mode: str) -> list[dict]:
    """Формирует список сервисов в зависимости от режима ПЛК (TCP или RTU)."""
    modules = []

    if plc_mode == "TCP":
        modules.append(
            {"name": "PLC Simulator", "cmd": [sys.executable, "-m", "src.line_plc"], "delay": 2.0}
        )

    modules.extend([
        {"name": "PLC-1 INVT (RTU/TCP)", "cmd": [sys.executable, "-m", "src.plc_node"], "delay": 1.0},
        {"name": "PLC-2 OWEN110 (TCP)", "cmd": [sys.executable, "-m", "src.plc_node_2"], "delay": 1.0},
        {"name": "Scales MQTT Node", "cmd": [sys.executable, "-m", "src.scales_node"], "delay": 1.0},
        {"name": "CV Defect Node", "cmd": [sys.executable, "-m", "src.cv_node"], "delay": 1.0},
        {"name": "SQLite DB Archiver", "cmd": [sys.executable, "-m", "src.db_archiver"], "delay": 1.5},
        {"name": "Telegram Bot", "cmd": [sys.executable, "-m", "src.tg_bot"], "delay": 1.0},
        {"name": "Web SCADA & OEE", "cmd": [sys.executable, "-m", "src.web_dashboard"], "delay": 1.0},

    ])
    return modules


def main():
    config = load_config()
    modules = build_modules_list(config.plc_mode)
    processes = []

    logger.info(f"Запуск промышленной системы мониторинга IIoT (Режим ПЛК: {config.plc_mode})...")

    try:
        for mod in modules:
            module_rel_path = mod["cmd"][-1].replace(".", "/") + ".py"
            if not Path(module_rel_path).exists():
                logger.warning(f"Модуль {module_rel_path} не найден — пропускаем.")
                continue

            logger.info(f"Запуск [{mod['name']}]: {' '.join(mod['cmd'])}")
            proc = subprocess.Popen(mod["cmd"])
            processes.append((mod, proc))
            time.sleep(mod["delay"])

        if not processes:
            logger.error("Ни один модуль не запущен. Проверьте имена файлов в списке MODULES.")
            return

        logger.info("Все модули запущены! Нажмите Ctrl+C для корректной остановки системы.")

        # Цикл контроля (Watchdog): перезапускаем модуль, если он неожиданно завершился
        while True:
            time.sleep(3)
            for idx, (mod, proc) in enumerate(processes):
                ret_code = proc.poll()
                if ret_code is not None:
                    logger.error(f"Модуль [{mod['name']}] упал с кодом {ret_code}! Перезапуск через 2 сек...")
                    time.sleep(2)
                    new_proc = subprocess.Popen(mod["cmd"])
                    processes[idx] = (mod, new_proc)

    except KeyboardInterrupt:
        logger.info("Получен сигнал остановки (Ctrl+C). Завершаем процессы...")
    finally:
        for mod, proc in reversed(processes):
            if proc.poll() is None:
                logger.info(f"Остановка [{mod['name']}]...")
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
        logger.info("Система полностью остановлена.")


if __name__ == "__main__":
    main()
