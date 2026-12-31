# Despliegue gratuito en Render Free (modo webhook)

Esta guía explica cómo desplegar **Telegram Visual Bot** en **Render Free** sin pings externos.

## 🧠 Cómo funciona

- El bot usa **webhook**: Telegram envía cada mensaje al servicio por HTTPS. No hay conexión permanente (long polling).
- **Render Free duerme el servicio tras 15 min sin tráfico entrante**. Cuando llega un mensaje, Telegram lo despierta. El primer mensaje tras un periodo de inactividad tarda ~1 minuto. Telegram conserva los mensajes pendientes y los reintenta.
- **No uses pings periódicos** (auto-ping, cron-job.org, GitHub Actions). Cada ping mantiene el servicio despierto y consume las **750 horas gratuitas al mes** del workspace. Un servicio encendido todo el mes ya gasta casi todas esas horas (744 h en un mes de 31 días).
- Si tienes **otros servicios gratuitos en el mismo workspace**, también consumen esas 750 h. Suspende los que no uses.

> ⚠️ **No ejecutes dos instancias a la vez con el mismo `BOT_TOKEN`.** Telegram solo admite un consumidor. En modo webhook, la última instancia que registre el webhook recibe los mensajes.

## 1. Crear el servicio

1. En Render → **New + → Blueprint**, o conecta el repositorio como **Web Service** (Python).
2. Plan: **Free**. Instancias: **1**.
3. Build command: `pip install -r requirements.txt`
4. Start command: `./start.sh`
5. Health check path: `/health`

El `render.yaml` ya define esta configuración.

## 2. Variables de entorno

| Variable | Obligatoria | Descripción |
|---|---|---|
| `BOT_TOKEN` | Sí | Token de BotFather |
| `TMDB_API_KEY` | Sí | Clave de TMDb |
| `GROUP_CHAT_ID` | Sí | ID numérico del grupo (`-100...`) |
| `OMDB_API_KEY` | No | Clave de OMDb |
| `ADMIN_CHAT_ID` | No | Chat para avisos de errores repetidos |
| `WEBHOOK_SECRET` | No | Secreto del webhook. Si no se define, se genera al arrancar |
| `SELF_PING_INTERVAL` | No | Déjalo sin definir (0). Un valor > 0 mantiene el servicio despierto |

`PUBLIC_URL` no hace falta: Render define `RENDER_EXTERNAL_URL` y el bot la usa como URL del webhook.

## 3. Comprobar

1. Revisa los logs: debe aparecer `Webhook activo en https://<tu-servicio>.onrender.com/telegram-webhook`.
2. Abre `https://<tu-servicio>.onrender.com/health`. Debe responder `OK` (200).
3. Escribe al bot en el grupo. Si el servicio estaba dormido, el primer mensaje puede tardar ~1 minuto.

## Notas

- **Límite de horas**: si ves *"Free usage limit reached"*, el servicio queda suspendido hasta el siguiente periodo de facturación. Revisa en Render que no haya otros servicios gratuitos consumiendo horas.
- **Hugging Face Spaces**: ya no permite crear Spaces Docker gratis en cuentas personales. Esta guía no lo recomienda.
- **Local o VPS**: sin `PUBLIC_URL` el bot usa long polling (`./start.sh`). En un VPS siempre encendido puedes dejarlo así; no hay límite de horas.
