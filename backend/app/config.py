import os

SECRET_KEY = os.getenv("MUVPACK_SECRET_KEY", "dev-secret-change-me")
SESSION_COOKIE = "muvpack_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 7

PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "https://muvpack.it").rstrip("/")
PUBLIC_DOMAIN = PUBLIC_BASE_URL.split("://", 1)[-1]

DATABASE_URL = os.getenv("MUVPACK_DATABASE_URL", "sqlite:///./muvpack.db")

STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY", "")
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "")

SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", "noreply@muvpack.it")

# Copia nascosta (BCC) di tutte le email in uscita; vuoto = nessuna copia.
# L'amministrazione riceve solo le notifiche dedicate (es. nuove spedizioni).
MAIL_BCC = os.getenv("MAIL_BCC", "").strip()
# Casella dell'ufficio/supporto che riceve i nuovi ticket e le risposte dei clienti
SUPPORT_EMAIL = os.getenv("SUPPORT_EMAIL", "info@muvpack.it").strip()

COOKIE_SECURE = os.getenv("MUVPACK_COOKIE_SECURE", "0") == "1"
SESSION_SAMESITE = os.getenv("MUVPACK_SESSION_SAMESITE", "lax").lower()
if SESSION_SAMESITE not in ("lax", "strict", "none"):
    SESSION_SAMESITE = "lax"

CORS_ORIGINS = [origin.strip() for origin in os.getenv("CORS_ORIGINS", "").split(",") if origin.strip()]
CORS_ORIGIN_REGEX = os.getenv(
    "CORS_ORIGIN_REGEX",
    r"https://([a-z0-9-]+\.)*muvpack\.it|"
    r"https://([a-z0-9-]+\.)*run\.app|"
    r"https://([a-z0-9-]+\.)*onrender\.com|"
    r"https://([a-z0-9-]+\.)*vercel\.app|"
    r"http://localhost(:\d+)?|http://127\.0\.0\.1(:\d+)?",
)

TOPUP_PACKAGES = (50, 100, 250, 500)

# MoovExpress (API v1): una API key per contratto/corriere.
MOOVEXPRESS_API_KEY = os.getenv("MOOVEXPRESS_API_KEY", "").strip()
MOOVEXPRESS_BASE_URL = os.getenv("MOOVEXPRESS_BASE_URL", "https://moovexpress.com/api/v1").rstrip("/")
MOOVEXPRESS_TIMEOUT = float(os.getenv("MOOVEXPRESS_TIMEOUT", "20"))
MOOVEXPRESS_ENABLED = os.getenv("MOOVEXPRESS_ENABLED", "1") == "1" and bool(MOOVEXPRESS_API_KEY)

# Se disattivato (default), i rivenditori non possono ricaricare da soli: devono
# inviare una richiesta all'amministrazione.
SELF_TOPUP_ENABLED = os.getenv("SELF_TOPUP_ENABLED", "0") == "1"

TRAVELBOX_QUOTES_ENABLED = os.getenv("TRAVELBOX_QUOTES_ENABLED", "1") == "1"
TRAVELBOX_QUOTES_PUBLIC = os.getenv("TRAVELBOX_QUOTES_PUBLIC", "0") == "1"
TRAVELBOX_QUOTE_CACHE_TTL = int(os.getenv("TRAVELBOX_QUOTE_CACHE_TTL", "300"))
# Dopo la scadenza il preventivo viene comunque servito subito (stale) mentre
# un thread in background lo aggiorna dal portale.
TRAVELBOX_QUOTE_STALE_TTL = int(os.getenv("TRAVELBOX_QUOTE_STALE_TTL", "21600"))
TRAVELBOX_SENDER_ID = os.getenv("TRAVELBOX_SENDER_ID", "").strip()
TRAVELBOX_SENDER_CITY = os.getenv("TRAVELBOX_SENDER_CITY", "").strip()
TRAVELBOX_SENDER_CAP = os.getenv("TRAVELBOX_SENDER_CAP", "").strip()
TRAVELBOX_SENDER_PROVINCE = os.getenv("TRAVELBOX_SENDER_PROVINCE", "").strip()
