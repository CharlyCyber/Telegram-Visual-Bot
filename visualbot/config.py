"""Configuración compartida; los secretos se leen únicamente del entorno."""
import os
import secrets
from dotenv import load_dotenv

load_dotenv()


def _env_int(name: str, default: int, minimum: int = 0) -> int:
    raw = (os.getenv(name) or "").strip()
    try:
        value = int(raw) if raw else default
    except ValueError:
        value = default
    return max(minimum, value)


BOT_TOKEN = os.getenv("BOT_TOKEN")
TMDB_API_KEY = os.getenv("TMDB_API_KEY")
OMDB_API_KEY = os.getenv("OMDB_API_KEY")
CHAT_ID = int(os.environ["GROUP_CHAT_ID"]) if os.getenv("GROUP_CHAT_ID") else None

FIRME = "\n\n💻ANDY (el+lin2)🛠️🪛 📍Ave 3️⃣7️⃣ - #️⃣4️⃣2️⃣1️⃣1️⃣ ➗4️⃣2️⃣ y 4️⃣8️⃣ cerca del CVD 🏟️ 📌MAYABEQUE SAN JOSÉ"

# Estados de la conversación
SELECCIONANDO = 11
SELECCIONANDO_TEMPORADA = 12

# --- Separadores visuales ---
SEP = "━━━━━━━━━━━━━━━━━━━━━━"
SEP_SOFT = "┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈"
SEP_STAR = "･ﾟ✧ ━━━━━━━━━━━━━ ✧ﾟ･"

ADMIN_CHAT_ID = int(os.environ["ADMIN_CHAT_ID"]) if os.getenv("ADMIN_CHAT_ID") else None

# URL pública externa para auto-ping 24/7 (Render y Hugging Face Spaces la rellenan si no se define PUBLIC_URL).
_space_host = (os.getenv("SPACE_HOST") or "").strip()
_default_public = f"https://{_space_host}" if _space_host else ""
PUBLIC_URL = (
    os.getenv("PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL") or _default_public
).strip().rstrip("/")

# Modo webhook: si hay URL pública, Telegram empuja las actualizaciones al servicio
# (sin long polling). Así el servicio puede dormirse sin consumir horas gratuitas.
# Sin URL pública (ejecución local) el bot usa long polling.
WEBHOOK_MODE = bool(PUBLIC_URL)
# Secreto que Telegram envía en cada petición del webhook. Si no se define, se genera al arrancar.
WEBHOOK_SECRET = (os.getenv("WEBHOOK_SECRET") or "").strip() or secrets.token_urlsafe(32)

# Auto-ping interno a /health en segundos (0 lo desactiva; por defecto desactivado).
# Un ping periódico a la propia URL impide que el servicio duerma y agota las horas gratuitas.
SELF_PING_INTERVAL = _env_int("SELF_PING_INTERVAL", 0, minimum=0)
