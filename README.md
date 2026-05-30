# Alerts_OPS 🚨

Bot de Slack que monitorea automáticamente las Órdenes de Trabajo (OTs) de **Visita Previa** en Metabase y notifica por DM cuando detecta casos críticos que requieren acción manual.

Corre 1×día (08:30 hora Bogotá por default), consulta Metabase API, cruza datos con HubSpot General y envía alertas accionables al equipo de operaciones.

---

## ¿Qué problema resuelve?

Antes de Alerts_OPS, el equipo de operaciones revisaba Metabase manualmente cada día (≈1h/día) para detectar OTs vencidas, sin asignar o atascadas. El proceso era propenso a omisiones: una OT vencida podía pasar inadvertida varios días.

Ahora el bot detecta los casos en segundos, los notifica una sola vez y permite reaccionar a tiempo.

| | Antes | Después |
|---|---|---|
| Tiempo invertido | ~5 h/semana | ~25 min/semana |
| Detección | Manual, diaria | Automática, en cuanto entra el estado |
| Casos perdidos | Posibles | Cero |

---

## Las 4 reglas de alerta

| # | Tipo | Trigger | Mensaje incluye |
|---|---|---|---|
| 1 | ⏰ `por_asignar_proxima` | `Estado='Por asignar'` y `Fecha Visita` entre HOY+1 y HOY+2 | Datos de la OT + electricistas pendientes |
| 2 | 🚨 `cierre_vencida` | `Estado='Cierre vencida'` (nunca se asignó contratista) | Datos de la OT + fecha vencida |
| 3 | ⚠️ `cierre_fallido` | `Estado='Cierre fallido'` | Datos + `Reason` + `Observation` |
| 4 | 🐢 `fase_no_avanza` | `Estado='Cierre Exitoso'` + `Fecha Visita ≤ HOY-4` + Fase HubSpot sigue en `'Visita previa'` | Datos + fase actual + link al acta |

Las alertas se notifican **solo la primera vez** que se detectan. El estado se guarda en `data/visitas_notificadas.json` para evitar spam.

---

## Stack técnico

- **Python 3.12+**
- [`apscheduler`](https://apscheduler.readthedocs.io/) → scheduler diario
- [`slack-bolt`](https://slack.dev/bolt-python/) + [`slack-sdk`](https://slack.dev/python-slack-sdk/) → integración Slack (Socket Mode)
- [`httpx`](https://www.python-httpx.org/) → consultas async a Metabase API
- **Metabase API** (database Postgres) — tablas `Visitas General` (19440) y `Hubspot General` (19438)

---

## Instalación

```bash
git clone https://github.com/<tu-usuario>/alerts-ops-bot.git
cd alerts-ops-bot
python -m venv .venv
.venv\Scripts\activate         # Windows
# source .venv/bin/activate    # Linux/Mac
pip install -r requirements.txt
```

---

## Configuración

1. Copia `.env.example` a `.env`:
   ```bash
   copy .env.example .env
   ```

2. Edita `.env` con tus credenciales:

   | Variable | Cómo obtenerla |
   |---|---|
   | `METABASE_URL` | URL de tu instancia Metabase (ej. `https://tu-empresa.metabaseapp.com`) |
   | `METABASE_API_KEY` | Metabase → Settings → Authentication → API Keys → Create |
   | `SLACK_BOT_TOKEN` | api.slack.com → tu app → OAuth & Permissions → Bot User OAuth Token (`xoxb-...`) |
   | `SLACK_APP_TOKEN` | api.slack.com → tu app → Basic Information → App-Level Tokens (`xapp-...`) con scope `connections:write` |
   | `SLACK_NOTIFY_USER_ID` | En Slack: tu perfil → ⋯ More → Copy member ID (`U0...`) |

3. **Crear la app de Slack** (si no existe):
   - Ir a https://api.slack.com/apps → Create New App → From scratch
   - Habilitar **Socket Mode** (Settings → Socket Mode)
   - **OAuth & Permissions** → agregar scopes:
     - `chat:write`
     - `im:write`
   - Install to Workspace
   - Copiar el Bot Token y guardarlo en `.env`

---

## Cómo correrlo

### Primer arranque (importante)

Si tienes muchas OTs históricas en estados problemáticos, el primer chequeo
generaría una avalancha de DMs. Corre el bootstrap silencioso para marcarlas
todas como "ya notificadas" sin enviar nada:

```bash
python services/visitas_previas_service.py bootstrap
```

A partir de ahí, solo se notificarán OTs nuevas.

### Arranque normal

```bash
python bot.py
```

Verás en consola:
```
INFO alerts_ops: 🚨 Alerts_OPS escuchando eventos Slack (Socket Mode)…
INFO slack_bolt.App: Bolt app is running!
```

Y un DM en Slack:
> 🚨 *Alerts_OPS* iniciado.
> • Alertas Visitas Previas: diario a las 08:30 (Bogotá).

### Comandos útiles

```bash
# Chequeo manual una vez (sin esperar al cron)
python services/visitas_previas_service.py check

# Marcar todo el histórico actual como notificado (sin enviar)
python services/visitas_previas_service.py bootstrap

# Reset total (volverá a alertar todo el histórico al próximo chequeo)
del data\visitas_notificadas.json    # Windows
# rm data/visitas_notificadas.json   # Linux/Mac
```

### Autostart en Windows

Coloca `Reiniciar Alerts_OPS.bat` (o un acceso directo a él) en la carpeta:
```
%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup
```
(o ejecuta `shell:startup` en Win+R)

El bot arrancará minimizado al iniciar sesión en Windows.

---

## Estructura del proyecto

```
alerts-ops-bot/
├── bot.py                              # Entry point: scheduler + Slack Socket Mode
├── services/
│   ├── visitas_previas_service.py      # Consultas Metabase + 4 reglas + persistencia
│   └── slack_service.py                # Formateo y envío de DMs a Slack
├── data/
│   └── visitas_notificadas.json        # Estado local (gitignored)
├── .env.example                        # Plantilla de variables de entorno
├── .gitignore                          # Excluye .env, credenciales, data/
├── requirements.txt                    # Dependencias Python
├── Reiniciar Alerts_OPS.bat            # Script de reinicio fácil (Windows)
└── README.md
```

---

## Personalización

Editar las constantes al inicio de [`services/visitas_previas_service.py`](services/visitas_previas_service.py):

```python
ESTADO_POR_ASIGNAR    = "Por asignar"
ESTADO_CIERRE_VENCIDA = "Cierre vencida"
ESTADO_CIERRE_FALLIDO = "Cierre fallido"
ESTADO_CIERRE_EXITOSO = "Cierre Exitoso"

FASE_VISITA_PREVIA          = "Visita previa"
SERVICE_NAME_VISITA_PREVIA  = "Visita previa"

DIAS_ANTES_VISITA            = 2  # cuántos días antes de visita alertar OT sin asignar
DIAS_POST_CIERRE_EXITOSO     = 4  # cuántos días tras Fecha Visita alertar fase no avanza

TABLE_VISITAS_GENERAL = 19440  # ID de la tabla "Visitas General" en Metabase
TABLE_HUBSPOT_GENERAL = 19438  # ID de la tabla "Hubspot General" en Metabase
```

---

## Decisiones de diseño

- **3 queries enfocadas en vez de 1 grande**: Metabase MBQL topa a 2000 filas. Hacer 3 queries chicas (problemáticas / códigos en fase Visita previa / cierres exitosos cruzados) evita pegar el tope.
- **Persistencia en JSON local**: simple y suficiente para single-user. Si crece a multi-user o se quiere historial completo, migrar a SQLite o Google Sheets.
- **Una alerta por OT por tipo**: si una OT cambia de estado y vuelve al mismo, NO se re-alerta. Diseño intencional para evitar ruido.
- **Cruce dinámico de columnas**: el código descubre los `field_id` de Metabase vía `query_metadata` en lugar de hardcodearlos. Si renombran una columna en Metabase, basta agregar el alias al `_find_field()`.

---

## Licencia

Uso interno BIA Energy. No redistribuir sin autorización.
