import time
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from src.config import load_config
from src.database import DatabaseManager
from src.logger import setup_logger
from src.mqtt_bus import IndustrialMQTTClient

logger = setup_logger(name="WEB_DASHBOARD")
cfg = load_config()
db = DatabaseManager(db_path=cfg.db_path)

live_nodes: dict[str, dict[str, Any]] = {
    "plc1": {"name": "ПЛК-1: INVT IVC1L (RTU)", "online": False, "last_seen": 0.0, "data": {}},
    "plc2": {"name": "ПЛК-2: ОВЕН ПЛК110-60 (TCP)", "online": False, "last_seen": 0.0, "data": {}},
}


def on_mqtt_message(topic: str, payload: dict) -> None:
    now = time.time()
    if topic.endswith("/plc/telemetry"):
        live_nodes["plc1"]["online"] = True
        live_nodes["plc1"]["last_seen"] = now
        live_nodes["plc1"]["data"] = payload
    elif topic.endswith("/plc2/telemetry"):
        live_nodes["plc2"]["online"] = True
        live_nodes["plc2"]["last_seen"] = now
        live_nodes["plc2"]["data"] = payload


mqtt_client = IndustrialMQTTClient(client_id="web_dashboard_viewer")


@asynccontextmanager
async def lifespan(app: FastAPI):
    mqtt_client.connect()
    time.sleep(0.3)
    mqtt_client.subscribe("#", on_mqtt_message)
    logger.info("Web-дашборд запущен: http://127.0.0.1:8080")
    yield
    mqtt_client.stop()


app = FastAPI(title="IIoT Pro Line — Web SCADA & OEE", lifespan=lifespan)


def calculate_shift_oee() -> dict[str, Any]:
    """Считает показатели OEE (Availability, Performance, Quality) за текущую смену."""
    now = datetime.now()
    shift_date = now.strftime("%Y-%m-%d")
    is_day = 8 <= now.hour < 20
    shift_name = "Смена 1 (День)" if is_day else "Смена 2 (Ночь)"

    shift_start = now.replace(hour=8 if is_day else 20, minute=0, second=0, microsecond=0)
    if not is_day and now.hour < 8:
        shift_start = shift_start.replace(day=now.day - 1)

    planned_sec = max(60.0, (now - shift_start).total_seconds())

    rows = db.get_shift_stats(shift_date=shift_date, shift_name=shift_name)
    stats = rows[0] if rows else {"total_bottles": 0, "defect_bottles": 0, "total_downtime_sec": 0.0}

    total_bottles = int(stats["total_bottles"])
    defect_bottles = int(stats["defect_bottles"])
    downtime_sec = float(stats["total_downtime_sec"])

    run_sec = max(0.0, planned_sec - downtime_sec)
    availability = min(100.0, round((run_sec / planned_sec) * 100, 1))

    ideal_rate_bpm = 120.0
    expected_bottles = (run_sec / 60.0) * ideal_rate_bpm
    performance = min(100.0, round((total_bottles / expected_bottles) * 100, 1)) if expected_bottles > 0 else 0.0

    good_bottles = max(0, total_bottles - defect_bottles)
    quality = round((good_bottles / total_bottles) * 100, 1) if total_bottles > 0 else 100.0

    oee = round((availability / 100.0) * (performance / 100.0) * (quality / 100.0) * 100, 1)

    return {
        "shift_name": shift_name,
        "total_bottles": total_bottles,
        "good_bottles": good_bottles,
        "defect_bottles": defect_bottles,
        "downtime_sec": round(downtime_sec, 1),
        "availability": availability,
        "performance": performance,
        "quality": quality,
        "oee": oee,
    }


@app.get("/api/dashboard")
def get_dashboard_data() -> dict[str, Any]:
    now = time.time()
    for node in live_nodes.values():
        if now - node["last_seen"] > 5.0:
            node["online"] = False

    with db._get_connection() as conn:
        trend_rows = conn.execute(
            "SELECT timestamp, line_speed, temperature, bottle_weight FROM telemetry ORDER BY id DESC LIMIT 40"
        ).fetchall()
        trends = [dict(r) for r in reversed(trend_rows)]

    return {
        "line_name": cfg.line_name,
        "server_time": datetime.now().strftime("%d.%m.%Y %H:%M:%S"),
        "nodes": live_nodes,
        "oee": calculate_shift_oee(),
        "active_alarms": db.get_active_alarms(),
        "trends": trends,
    }


HTML_PAGE = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<title>IIoT Pro Line — SCADA & OEE</title>
<style>
  body { background:#0f172a; color:#e2e8f0; font-family:Segoe UI,sans-serif; margin:0; padding:20px; }
  .header { display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid #334155; padding-bottom:12px; margin-bottom:20px; }
  .grid-2 { display:grid; grid-template-columns:1fr 1fr; gap:16px; margin-bottom:16px; }
  .grid-4 { display:grid; grid-template-columns:repeat(4,1fr); gap:16px; margin-bottom:16px; }
  .card { background:#1e293b; border:1px solid #334155; border-radius:10px; padding:16px; }
  .badge-on { background:#16a34a; color:#fff; padding:3px 10px; border-radius:12px; font-size:12px; font-weight:600; }
  .badge-off { background:#dc2626; color:#fff; padding:3px 10px; border-radius:12px; font-size:12px; font-weight:600; }
  .kpi-val { font-size:28px; font-weight:700; color:#38bdf8; margin-top:6px; }
  .alarm-box { background:#450a0a; border:1px solid #ef4444; padding:10px 14px; border-radius:8px; margin-bottom:8px; }
  .ok-box { background:#052e16; border:1px solid #22c55e; padding:10px 14px; border-radius:8px; color:#86efac; }
  canvas { width:100%; height:140px; display:block; margin-top:8px; }
</style>
</head>
<body>
  <div class="header">
    <h2 style="margin:0;">🏭 <span id="lineName">IIoT Pro Line</span> — Панель оператора & OEE</h2>
    <div id="clock" style="color:#94a3b8;font-weight:600;">Подключение...</div>
  </div>

  <div class="grid-2">
    <div class="card">
      <div style="display:flex;justify-content:space-between;"><b>ПЛК-1: INVT IVC1L (Modbus RTU)</b><span id="p1_badge" class="badge-off">OFFLINE</span></div>
      <p id="p1_info" style="color:#cbd5e1;margin-bottom:0;">Ожидание данных...</p>
    </div>
    <div class="card">
      <div style="display:flex;justify-content:space-between;"><b>ПЛК-2: ОВЕН ПЛК110-60 (Modbus TCP)</b><span id="p2_badge" class="badge-off">OFFLINE</span></div>
      <p id="p2_info" style="color:#cbd5e1;margin-bottom:0;">Ожидание данных...</p>
    </div>
  </div>

  <div class="grid-4">
    <div class="card"><div>Итоговый OEE смены</div><div class="kpi-val" id="oee_val">0%</div></div>
    <div class="card"><div>Доступность (Availability)</div><div class="kpi-val" id="avail_val">0%</div></div>
    <div class="card"><div>Производительность</div><div class="kpi-val" id="perf_val">0%</div></div>
    <div class="card"><div>Качество / Выпуск</div><div class="kpi-val" id="qual_val">100%</div></div>
  </div>

  <div class="grid-2">
    <div class="card"><b>📈 Скорость линии (бут/мин)</b><canvas id="speedCanvas"></canvas></div>
    <div class="card"><b>🌡 Температура узла (°C)</b><canvas id="tempCanvas"></canvas></div>
  </div>

  <div class="card">
    <h3 style="margin-top:0;">🚨 Активные аварии линии</h3>
    <div id="alarmsList"><div class="ok-box">🟢 Активных аварий нет. Оборудование в норме.</div></div>
  </div>

<script>
function drawSparkline(canvasId, values, color, minVal, maxVal) {
  const c = document.getElementById(canvasId);
  const ctx = c.getContext('2d');
  const w = c.width = c.clientWidth;
  const h = c.height = 140;
  ctx.clearRect(0, 0, w, h);

  ctx.strokeStyle = '#334155';
  ctx.lineWidth = 1;
  for (let i = 1; i <= 3; i++) {
    const y = (h / 4) * i;
    ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
  }
  if (!values || values.length < 2) return;

  const span = Math.max(1, maxVal - minVal);
  ctx.strokeStyle = color;
  ctx.lineWidth = 2.5;
  ctx.beginPath();
  values.forEach((v, i) => {
    const x = (i / (values.length - 1)) * (w - 10) + 5;
    const norm = Math.min(1, Math.max(0, (v - minVal) / span));
    const y = h - 12 - norm * (h - 24);
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  });
  ctx.stroke();
}

async function refresh() {
  try {
    const res = await fetch('/api/dashboard');
    if (!res.ok) {
      document.getElementById('clock').innerText = 'Ошибка API: ' + res.status;
      return;
    }
    const d = await res.json();
    document.getElementById('lineName').innerText = d.line_name;
    document.getElementById('clock').innerText = d.server_time + ' | ' + d.oee.shift_name;

    const p1 = d.nodes.plc1;
    document.getElementById('p1_badge').className = p1.online ? 'badge-on' : 'badge-off';
    document.getElementById('p1_badge').innerText = p1.online ? 'ONLINE' : 'OFFLINE';
    if (p1.data && p1.data.bottles_count !== undefined) {
      document.getElementById('p1_info').innerText = `Счётчик: ${p1.data.bottles_count} шт. | T: ${p1.data.temperature_c}°C | Маска аварий: ${p1.data.alarm_mask}`;
    }

    const p2 = d.nodes.plc2;
    document.getElementById('p2_badge').className = p2.online ? 'badge-on' : 'badge-off';
    document.getElementById('p2_badge').innerText = p2.online ? 'ONLINE' : 'OFFLINE';
    if (p2.data && p2.data.bottles_count !== undefined) {
      document.getElementById('p2_info').innerText = `Скорость: ${p2.data.speed_bpm} бут/мин | T: ${p2.data.temperature_c}°C | P: ${p2.data.pressure_bar} бар | Бут: ${p2.data.bottles_count}`;
    }

    document.getElementById('oee_val').innerText = d.oee.oee + '%';
    document.getElementById('avail_val').innerText = d.oee.availability + '%';
    document.getElementById('perf_val').innerText = d.oee.performance + '%';
    document.getElementById('qual_val').innerText = `${d.oee.quality}% (${d.oee.good_bottles}/${d.oee.total_bottles})`;

    drawSparkline('speedCanvas', d.trends.map(t => t.line_speed), '#38bdf8', 0, 160);
    drawSparkline('tempCanvas', d.trends.map(t => t.temperature), '#f97316', 0, 100);

    const alBox = document.getElementById('alarmsList');
    if (d.active_alarms.length === 0) {
      alBox.innerHTML = '<div class="ok-box">🟢 Активных аварий нет. Оборудование в норме.</div>';
    } else {
      alBox.innerHTML = d.active_alarms.map(a => `<div class="alarm-box">🔴 <b>[Код ${a.alarm_code}] ${a.alarm_name}</b> — с ${a.start_time.slice(11)}</div>`).join('');
    }
  } catch (e) {
    document.getElementById('clock').innerText = 'Сбой JS: ' + e.message;
  }
}
setInterval(refresh, 1500);
refresh();
</script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return HTML_PAGE


if __name__ == "__main__":
    import socket

    selected_port = 8090
    for p in (8090, 8091, 8092, 8095, 8100):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                selected_port = p
                break

    logger.info(f"Откройте в браузере: http://127.0.0.1:{selected_port}")
    uvicorn.run(app, host="127.0.0.1", port=selected_port, log_level="warning")
