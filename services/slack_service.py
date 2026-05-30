"""
Wrappers Slack para Alerts_OPS.

Las notificaciones van por DM al usuario configurado en SLACK_NOTIFY_USER_ID
(formato 'U0...' — se obtiene desde Slack profile → 'More' → 'Copy member ID').
"""

import os
from slack_sdk import WebClient


def _client() -> WebClient:
    token = os.getenv("SLACK_BOT_TOKEN")
    if not token:
        raise ValueError("SLACK_BOT_TOKEN no configurado en .env")
    return WebClient(token=token)


def _channel() -> str:
    ch = os.getenv("SLACK_NOTIFY_USER_ID")
    if not ch:
        raise ValueError("SLACK_NOTIFY_USER_ID no configurado en .env")
    return ch


def mensaje_directo(texto: str) -> None:
    """Helper genérico para mandar un DM al usuario configurado."""
    _client().chat_postMessage(channel=_channel(), text=texto, unfurl_links=False)


# ---------------------------------------------------------------------------
# Alertas de Visitas Previas
# ---------------------------------------------------------------------------
_EMOJI_POR_TIPO = {
    "por_asignar_proxima": "⏰",
    "cierre_vencida":      "🚨",
    "cierre_fallido":      "⚠️",
    "fase_no_avanza":      "🐢",
}

_TITULO_POR_TIPO = {
    "por_asignar_proxima": "OT sin asignar próxima a fecha de visita",
    "cierre_vencida":      "OT vencida (nunca se asignó contratista)",
    "cierre_fallido":      "Visita Previa con Cierre Fallido",
    "fase_no_avanza":      "Cierre Exitoso pero fase sigue en Visita Previa",
}


def _fmt_fecha(valor) -> str:
    from datetime import datetime
    if not valor:
        return "(sin fecha)"
    s = str(valor).rstrip("Z")
    try:
        d = datetime.fromisoformat(s)
        return d.strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return str(valor)


def notificar_alerta_visita(alerta: dict) -> None:
    """
    Envía DM a Slack para una alerta de Visita Previa.

    `alerta` es un dict con:
      - tipo: 'por_asignar_proxima' | 'cierre_vencida' | 'cierre_fallido' | 'fase_no_avanza'
      - ot:   dict con campos de Visitas General (Title, Internal Bia Code, ...)
      - fase_actual (opcional, solo para fase_no_avanza)
    """
    tipo  = alerta["tipo"]
    ot    = alerta["ot"]
    emoji = _EMOJI_POR_TIPO.get(tipo, "🔔")
    titulo = _TITULO_POR_TIPO.get(tipo, "Alerta Visita Previa")

    codigo_bia    = ot.get("Internal Bia Code") or "—"
    company       = ot.get("Company Name") or ot.get("Contract Name") or "—"
    fecha         = _fmt_fecha(ot.get("Fecha Visita"))
    contratista   = ot.get("Contratista") or "(sin contratista)"
    electricistas = ot.get("Electricistas") or "—"
    operador      = ot.get("Operador De Red") or "—"
    title_ot      = ot.get("Title") or "—"
    estado        = ot.get("Estado") or "—"

    lineas = [
        f"{emoji} *{titulo}*",
        f"• *Código BIA:* `{codigo_bia}`",
        f"• *Cuenta:* {company}",
        f"• *Fecha visita:* {fecha}",
        f"• *Estado:* {estado}",
        f"• *Operador de red:* {operador}",
        f"• *Contratista:* {contratista}",
        f"• *Electricistas:* {electricistas}",
        f"• *OT:* `{title_ot}`",
    ]

    if tipo == "cierre_fallido":
        reason = (ot.get("Reason") or "").strip() or "(sin razón)"
        obs    = (ot.get("Observation") or "").strip() or "(sin observación)"
        lineas.append(f"• *Razón:* {reason}")
        lineas.append(f"• *Observación:* {obs}")

    if tipo == "fase_no_avanza":
        fase = alerta.get("fase_actual") or "—"
        lineas.append(f"• *Fase Hubspot actual:* {fase} (no avanzó tras Cierre Exitoso)")

    pdf_url = (ot.get("Act Pdf URL") or "").strip()
    blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(lineas)}}]
    if pdf_url:
        blocks.append({
            "type": "actions",
            "elements": [{
                "type": "button",
                "text": {"type": "plain_text", "text": "📄 Abrir acta"},
                "url":  pdf_url,
            }],
        })

    _client().chat_postMessage(
        channel = _channel(),
        text    = f"{emoji} {titulo} — {codigo_bia}",
        blocks  = blocks,
        unfurl_links = False,
        unfurl_media = False,
    )
