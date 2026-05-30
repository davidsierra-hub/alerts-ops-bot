"""
Servicio de alertas de OTs de Visita Previa.

Corre 1×día desde el scheduler de bot.py. Aplica 4 reglas sobre los datos
de Metabase y envía DM a Slack con las novedades.

Reglas:
  1. POR_ASIGNAR_PROXIMA   → OT con Estado='Por asignar' y Fecha Visita
                              entre HOY+1 y HOY+2 días.
  2. CIERRE_VENCIDA        → OT con Estado='Cierre vencida' (nuevas).
  3. CIERRE_FALLIDO        → OT con Estado='Cierre fallido' (nuevas).
  4. FASE_NO_AVANZA        → OT con Estado='Cierre Exitoso', Fecha Visita
                              < HOY-4 días, y la fase en Hubspot sigue en
                              'Visita Previa'.

Cada OT se notifica una sola vez por regla. El registro se guarda en
`data/visitas_notificadas.json`.

IDs de tablas Metabase (database 21):
  - 19440  Visitas General
  - 19438  Hubspot General
"""

import asyncio
import json
import logging
import os
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

import httpx
from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger("visitas-previas")

METABASE_URL     = os.getenv("METABASE_URL")
METABASE_API_KEY = os.getenv("METABASE_API_KEY")

TABLE_VISITAS_GENERAL = 19440
TABLE_HUBSPOT_GENERAL = 19438
DATABASE_ID           = 21

# Estados (capitalización exacta como aparecen en Metabase)
ESTADO_POR_ASIGNAR    = "Por asignar"
ESTADO_CIERRE_VENCIDA = "Cierre vencida"
ESTADO_CIERRE_FALLIDO = "Cierre fallido"
ESTADO_CIERRE_EXITOSO = "Cierre Exitoso"

FASE_VISITA_PREVIA = "Visita previa"

SERVICE_NAME_VISITA_PREVIA = "Visita previa"

# Parámetros de las reglas (configurables vía env)
DIAS_ANTES_VISITA       = int(os.getenv("VIPES_DIAS_ANTES", "2"))
DIAS_POST_CIERRE_EXITOSO = int(os.getenv("VIPES_DIAS_POST_CIERRE", "4"))

# Persistencia local
_DATA_DIR  = Path(__file__).resolve().parent.parent / "data"
_DATA_FILE = _DATA_DIR / "visitas_notificadas.json"

# Tipos de alerta (van como clave en el JSON de notificadas)
TIPO_POR_ASIGNAR     = "por_asignar_proxima"
TIPO_CIERRE_VENCIDA  = "cierre_vencida"
TIPO_CIERRE_FALLIDO  = "cierre_fallido"
TIPO_FASE_NO_AVANZA  = "fase_no_avanza"


# ---------------------------------------------------------------------------
# Persistencia de OTs ya notificadas
# ---------------------------------------------------------------------------
def cargar_notificadas() -> dict[str, dict[str, str]]:
    """Devuelve {ot_id: {tipo_alerta: fecha_iso}}."""
    if not _DATA_FILE.exists():
        return {}
    try:
        return json.loads(_DATA_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        log.warning(f"No se pudo leer {_DATA_FILE}: {e} — empezando vacío")
        return {}


def guardar_notificadas(data: dict[str, dict[str, str]]) -> None:
    _DATA_DIR.mkdir(parents=True, exist_ok=True)
    _DATA_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _marcar(notificadas: dict, ot_id: str, tipo: str) -> None:
    notificadas.setdefault(ot_id, {})[tipo] = datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# Helpers Metabase
# ---------------------------------------------------------------------------
def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s or "")
    return "".join(c for c in s if unicodedata.category(c) != "Mn").lower().strip()


def _headers() -> dict:
    return {"X-API-KEY": METABASE_API_KEY, "Content-Type": "application/json"}


async def _query_metadata(client: httpx.AsyncClient, table_id: int) -> list[dict]:
    r = await client.get(
        f"{METABASE_URL}/api/table/{table_id}/query_metadata",
        headers=_headers(),
    )
    r.raise_for_status()
    return r.json()["fields"]


def _find_field(fields: list[dict], *candidates: str) -> dict:
    by_norm = {_norm(f["display_name"]): f for f in fields}
    for c in candidates:
        f = by_norm.get(_norm(c))
        if f:
            return f
    raise ValueError(
        f"No encuentro ninguna de las columnas {candidates}. "
        f"Disponibles: {sorted(f['display_name'] for f in fields)[:30]}"
    )


async def _run_query(client: httpx.AsyncClient, query: dict) -> dict:
    body = {"database": DATABASE_ID, "type": "query", "query": query}
    r = await client.post(f"{METABASE_URL}/api/dataset", json=body, headers=_headers())
    r.raise_for_status()
    return r.json()


def _rows_to_dicts(data: dict) -> list[dict]:
    cols = [c["display_name"] for c in data["data"]["cols"]]
    return [dict(zip(cols, row)) for row in data["data"]["rows"]]


# ---------------------------------------------------------------------------
# Consultas
# ---------------------------------------------------------------------------
async def _consultar_vipes_problematicas(client: httpx.AsyncClient) -> list[dict]:
    """
    Trae OTs de Visita Previa con Estado problemático (Por asignar / Cierre
    vencida / Cierre fallido). Cubre reglas 1, 2 y 3. Volumen esperado: bajo
    (≪ 2000).
    """
    fields = await _query_metadata(client, TABLE_VISITAS_GENERAL)
    f_service = _find_field(fields, "Service Name")
    f_estado  = _find_field(fields, "Estado")

    query = {
        "source-table": TABLE_VISITAS_GENERAL,
        "filter": [
            "and",
            ["=", ["field", f_service["id"], None], SERVICE_NAME_VISITA_PREVIA],
            ["=", ["field", f_estado["id"], None],
             ESTADO_POR_ASIGNAR, ESTADO_CIERRE_VENCIDA, ESTADO_CIERRE_FALLIDO],
        ],
        "limit": 2000,
    }
    data = await _run_query(client, query)
    return _rows_to_dicts(data)


async def _consultar_codigos_en_fase_visita_previa(
    client: httpx.AsyncClient,
) -> list[str]:
    """
    Devuelve los códigos BIA que actualmente están en fase 'Visita Previa'
    según Hubspot General. Estos son los candidatos para la regla 4.
    """
    fields = await _query_metadata(client, TABLE_HUBSPOT_GENERAL)
    f_codigo = _find_field(fields, "Codigo Bia", "Código Bia")
    f_fase   = _find_field(fields, "Fase Actual")

    query = {
        "source-table": TABLE_HUBSPOT_GENERAL,
        "filter": ["=", ["field", f_fase["id"], None], FASE_VISITA_PREVIA],
        "fields": [["field", f_codigo["id"], None]],
        "limit": 2000,
    }
    data = await _run_query(client, query)
    rows = data["data"]["rows"]
    return [str(r[0]).strip() for r in rows if r and r[0]]


async def _consultar_vipes_cierre_exitoso_por_codigos(
    client: httpx.AsyncClient,
    codigos: list[str],
) -> list[dict]:
    """
    Trae OTs de Visita Previa con Cierre Exitoso cuyos códigos BIA están
    en la lista dada. Solo se invoca con los códigos que están en fase
    'Visita Previa' en Hubspot → conjunto chico.
    """
    if not codigos:
        return []

    fields = await _query_metadata(client, TABLE_VISITAS_GENERAL)
    f_service = _find_field(fields, "Service Name")
    f_estado  = _find_field(fields, "Estado")
    f_codigo  = _find_field(fields, "Internal Bia Code")

    query = {
        "source-table": TABLE_VISITAS_GENERAL,
        "filter": [
            "and",
            ["=", ["field", f_service["id"], None], SERVICE_NAME_VISITA_PREVIA],
            ["=", ["field", f_estado["id"], None], ESTADO_CIERRE_EXITOSO],
            ["=", ["field", f_codigo["id"], None], *codigos],
        ],
        "limit": 2000,
    }
    data = await _run_query(client, query)
    return _rows_to_dicts(data)




# ---------------------------------------------------------------------------
# Evaluación de reglas
# ---------------------------------------------------------------------------
def _parse_fecha_visita(valor: Any) -> date | None:
    if not valor:
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    s = str(valor).rstrip("Z")
    try:
        return datetime.fromisoformat(s).date()
    except ValueError:
        return None


def _ot_id(ot: dict) -> str:
    return str(ot.get("ID") or ot.get("Card ID") or ot.get("Title") or "").strip()


def _evaluar(
    ots_problematicas: list[dict],
    ots_fase_no_avanza_candidatas: list[dict],
    notificadas: dict[str, dict[str, str]],
    hoy: date,
) -> list[dict]:
    """Aplica las 4 reglas y devuelve la lista de alertas nuevas."""
    alertas: list[dict] = []

    rango_proximo_inicio = hoy + timedelta(days=1)
    rango_proximo_fin    = hoy + timedelta(days=DIAS_ANTES_VISITA)
    umbral_post_exitoso  = hoy - timedelta(days=DIAS_POST_CIERRE_EXITOSO)

    # Reglas 1, 2, 3 sobre OTs problemáticas
    for ot in ots_problematicas:
        ot_id = _ot_id(ot)
        if not ot_id:
            continue
        estado = (ot.get("Estado") or "").strip()
        fecha  = _parse_fecha_visita(ot.get("Fecha Visita"))
        ya     = notificadas.get(ot_id, {})

        if estado == ESTADO_POR_ASIGNAR:
            if fecha and rango_proximo_inicio <= fecha <= rango_proximo_fin:
                if TIPO_POR_ASIGNAR not in ya:
                    alertas.append({"tipo": TIPO_POR_ASIGNAR, "ot": ot})

        elif estado == ESTADO_CIERRE_VENCIDA:
            if TIPO_CIERRE_VENCIDA not in ya:
                alertas.append({"tipo": TIPO_CIERRE_VENCIDA, "ot": ot})

        elif estado == ESTADO_CIERRE_FALLIDO:
            if TIPO_CIERRE_FALLIDO not in ya:
                alertas.append({"tipo": TIPO_CIERRE_FALLIDO, "ot": ot})

    # Regla 4: solo las OTs con Cierre Exitoso cuya cuenta sigue en fase Visita Previa
    for ot in ots_fase_no_avanza_candidatas:
        ot_id = _ot_id(ot)
        if not ot_id:
            continue
        fecha = _parse_fecha_visita(ot.get("Fecha Visita"))
        ya    = notificadas.get(ot_id, {})
        if fecha and fecha <= umbral_post_exitoso and TIPO_FASE_NO_AVANZA not in ya:
            alertas.append({
                "tipo": TIPO_FASE_NO_AVANZA,
                "ot": ot,
                "fase_actual": FASE_VISITA_PREVIA,
            })

    return alertas


# ---------------------------------------------------------------------------
# Orquestación pública
# ---------------------------------------------------------------------------
async def evaluar_alertas_visitas_previas(
    hoy: date | None = None,
) -> list[dict]:
    """Evalúa las 4 reglas y devuelve las alertas nuevas, sin enviarlas."""
    hoy = hoy or datetime.now(timezone.utc).astimezone().date()

    async with httpx.AsyncClient(timeout=60) as client:
        # Reglas 1-3: OTs con Estado problemático
        ots_problematicas = await _consultar_vipes_problematicas(client)

        # Regla 4: cuentas que en Hubspot siguen en fase Visita Previa
        codigos_visita_previa = await _consultar_codigos_en_fase_visita_previa(client)
        ots_fase_no_avanza = await _consultar_vipes_cierre_exitoso_por_codigos(
            client, codigos_visita_previa
        )

    notificadas = cargar_notificadas()
    return _evaluar(ots_problematicas, ots_fase_no_avanza, notificadas, hoy)


def chequeo_visitas_previas() -> None:
    """
    Punto de entrada para el scheduler de bot.py.

    Evalúa reglas, manda DM a Slack por cada alerta nueva y persiste
    el registro de notificadas. Idempotente: si lo corres dos veces
    el mismo día, la segunda no manda nada.
    """
    from services.slack_service import notificar_alerta_visita

    log.info("🔔 Iniciando chequeo de Visitas Previas…")

    try:
        alertas = asyncio.run(evaluar_alertas_visitas_previas())
    except Exception as e:
        log.exception(f"Error consultando Metabase: {e}")
        return

    if not alertas:
        log.info("✓ Sin novedades en Visitas Previas.")
        return

    notificadas = cargar_notificadas()
    enviadas    = 0
    for alerta in alertas:
        try:
            notificar_alerta_visita(alerta)
            _marcar(notificadas, _ot_id(alerta["ot"]), alerta["tipo"])
            enviadas += 1
        except Exception as e:
            log.exception(f"Error notificando alerta {alerta['tipo']}: {e}")

    guardar_notificadas(notificadas)
    log.info(f"✅ Chequeo Visitas Previas: {enviadas}/{len(alertas)} alertas enviadas.")


def bootstrap_silencioso() -> int:
    """
    Marca TODAS las alertas que se generarían hoy como 'ya notificadas',
    SIN enviar nada a Slack. Útil para el primer arranque del bot, para
    evitar spam de alertas históricas.

    Después del bootstrap, solo se notificarán OTs que pasen al estado
    problemático A PARTIR DE AHORA.

    Devuelve el número de alertas marcadas como notificadas.
    """
    log.info("🧹 Bootstrap silencioso: marcando alertas históricas como notificadas…")

    try:
        alertas = asyncio.run(evaluar_alertas_visitas_previas())
    except Exception as e:
        log.exception(f"Error consultando Metabase: {e}")
        return 0

    notificadas = cargar_notificadas()
    for alerta in alertas:
        _marcar(notificadas, _ot_id(alerta["ot"]), alerta["tipo"])
    guardar_notificadas(notificadas)

    log.info(f"✅ Bootstrap completado: {len(alertas)} alertas marcadas como notificadas.")
    return len(alertas)


if __name__ == "__main__":
    # Permite correr `python -m services.visitas_previas_service bootstrap`
    # o `python services/visitas_previas_service.py bootstrap` para hacer el bootstrap.
    import sys
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    if cmd == "bootstrap":
        bootstrap_silencioso()
    elif cmd == "check":
        chequeo_visitas_previas()
    else:
        print(f"Comando desconocido: {cmd}. Usa 'bootstrap' o 'check'.")
