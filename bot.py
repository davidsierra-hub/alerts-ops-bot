"""
Alerts_OPS 🚨 — Bot de alertas de OTs de Visita Previa.

Corre 1×día (08:30 hora Bogotá por default), consulta Metabase y envía
DM a Slack cuando detecta:

  1. OTs sin asignar próximas a fecha (Estado='Por asignar' y Fecha Visita
     en los próximos 2 días).
  2. OTs vencidas (Estado='Cierre vencida').
  3. OTs con cierre fallido (incluye Reason y Observation en el mensaje).
  4. OTs con Cierre Exitoso cuya fase en Hubspot sigue atascada en
     'Visita previa' tras 4+ días.

Uso:
    python bot.py                                      # arranca el scheduler
    python services/visitas_previas_service.py bootstrap   # marca histórico como notificado
    python services/visitas_previas_service.py check       # corre el chequeo manual una vez

Variables de entorno requeridas (ver .env.example):
    METABASE_URL, METABASE_API_KEY
    SLACK_BOT_TOKEN, SLACK_APP_TOKEN, SLACK_NOTIFY_USER_ID
    VIPES_HORA_DIARIA (opcional, default '08:30')

Para arranque automático al encender el PC en Windows, crear un acceso
directo en shell:startup que apunte a Reiniciar Alerts_OPS.bat.
"""

import logging
import os
from datetime import datetime, timedelta

from dotenv import load_dotenv

load_dotenv()

from apscheduler.schedulers.background import BackgroundScheduler
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from services.slack_service import mensaje_directo
from services.visitas_previas_service import chequeo_visitas_previas


logging.basicConfig(
    level  = logging.INFO,
    format = "%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("alerts_ops")


app = App(token=os.environ.get("SLACK_BOT_TOKEN"))


def main() -> None:
    required = ["SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "SLACK_NOTIFY_USER_ID",
                "METABASE_URL", "METABASE_API_KEY"]
    faltantes = [v for v in required if not os.getenv(v)]
    if faltantes:
        log.error(f"Variables faltantes en .env: {faltantes}")
        raise SystemExit(1)

    vipes_hora = os.getenv("VIPES_HORA_DIARIA", "08:30")
    vh, vm = (int(x) for x in vipes_hora.split(":"))

    sched = BackgroundScheduler(timezone="America/Bogota")
    sched.add_job(
        chequeo_visitas_previas,
        "cron",
        hour   = vh,
        minute = vm,
        id     = "vipes_diario",
    )
    sched.start()

    try:
        mensaje_directo(
            "🚨 *Alerts_OPS* iniciado.\n"
            f"• Alertas Visitas Previas: diario a las {vipes_hora} (Bogotá)."
        )
    except Exception as e:
        log.warning(f"No se pudo enviar mensaje de inicio a Slack: {e}")

    log.info("🚨 Alerts_OPS escuchando eventos Slack (Socket Mode)…")
    SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"]).start()


if __name__ == "__main__":
    main()
