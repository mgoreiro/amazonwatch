from __future__ import annotations

import os
from pathlib import Path


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv(Path(".env"))

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
ALLOWED_CHAT_IDS = {
    int(x) for x in os.environ.get("ALLOWED_CHAT_IDS", "").replace(" ", "").split(",") if x
}
CHECK_INTERVAL_MIN = int(os.environ.get("CHECK_INTERVAL_MIN", "60"))
DB_PATH = os.environ.get("DB_PATH", "amazonwatch.db")

# Búsqueda por foto (opcional). Proveedor: "gemini" (plan gratuito), "anthropic" o "auto"
# (auto = Gemini si hay GEMINI_API_KEY, si no Anthropic).
VISION_PROVIDER = os.environ.get("VISION_PROVIDER", "auto").lower()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
VISION_MODEL = os.environ.get("VISION_MODEL", "claude-haiku-5-5")
AMAZON_DOMAIN = os.environ.get("AMAZON_DOMAIN", "amazon.es")

# Log de errores de la IA (rotativo). Vacío = no escribir fichero.
AI_LOG_FILE = os.environ.get("AI_LOG_FILE", "ai-errors.log")
