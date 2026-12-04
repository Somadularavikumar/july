"""Settings, loaded from .env (see .env.example)."""
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _get(name, default=None):
    v = os.getenv(name)
    return v if v not in (None, "") else default


def _list(name):
    return [x.strip() for x in (_get(name, "") or "").split(",") if x.strip()]


class Config:
    # Brain: "gemini" (free tier) or "claude" (paid)
    LLM_PROVIDER = (_get("LLM_PROVIDER", "gemini") or "gemini").lower()
    GEMINI_API_KEY = _get("GEMINI_API_KEY")
    # tried in order; when one runs out of free quota July moves to the next
    GEMINI_MODELS = _list("GEMINI_MODELS") or ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3.8-flash"]
    ANTHROPIC_API_KEY = _get("ANTHROPIC_API_KEY")
    MODEL = _get("JULY_MODEL", "claude-sonnet-5-5")
    MAX_TOKENS = int(_get("JULY_MAX_TOKENS", "2048"))
    DAILY_TOKEN_LIMIT = int(_get("DAILY_TOKEN_LIMIT", "400000"))  # cost cap
    ENABLE_WEB_SEARCH = _get("ENABLE_WEB_SEARCH", "true").lower() == "true"

    # You
    USER_NAME = _get("USER_NAME", "friend")
    TIMEZONE = _get("TIMEZONE", "America/Chicago")
    HOME_CITY = _get("HOME_CITY", "Chicago, IL")

    # Telegram
    TELEGRAM_BOT_TOKEN = _get("TELEGRAM_BOT_TOKEN")
    TELEGRAM_ALLOWED_USER_IDS = _list("TELEGRAM_ALLOWED_USER_IDS")

    # Daily briefing (HH:MM local time, blank = off)
    BRIEFING_TIME = _get("BRIEFING_TIME", "07:30")

    # Canvas (school). Token OR calendar-feed link; see july/tools/canvas_tools.py
    CANVAS_URL = _get("CANVAS_URL", "https://canvas.instructure.com")
    SCHOOL_NAME = _get("SCHOOL_NAME", "")
    CANVAS_TOKEN = _get("CANVAS_TOKEN")
    CANVAS_ICS_URL = _get("CANVAS_ICS_URL")

    # Clap to open July's window when it's closed: 1 = single clap, 2 = double clap, 0 = off
    CLAP_TO_OPEN = int(_get("CLAP_TO_OPEN", "1"))
    VOICE_TO_OPEN = _get("VOICE_TO_OPEN", "1") == "1"   # say "July" to open her window (offline)
    VOICE_LOCK = _get("VOICE_LOCK", "1") == "1"         # once your voice is learned, only answer you (0 = answer anyone)

    # HUD web interface
    WEB_HOST = _get("WEB_HOST", "127.0.0.1")
    WEB_PORT = int(_get("WEB_PORT", "8765"))
    WEB_TOKEN = _get("WEB_TOKEN")  # required if WEB_HOST isn't localhost
    WEB_OPEN_BROWSER = _get("WEB_OPEN_BROWSER", "true").lower() == "true"
    ISLAND = _get("ISLAND", "1") == "1"   # desktop Island; the dashboard only opens when you say "open dashboard"

    # Storage
    DATA_DIR = Path(_get("JULY_DATA_DIR", str(ROOT / "data")))
    DB_PATH = DATA_DIR / "july.db"
    GOOGLE_CREDENTIALS = DATA_DIR / "credentials.json"
    GOOGLE_TOKEN = DATA_DIR / "token.json"
    FILES_DIR = Path(_get("JULY_FILES_DIR", str(Path.home() / "Documents" / "July")))  # files July creates

    @classmethod
    def model_name(cls):
        return cls.GEMINI_MODELS[0] if cls.LLM_PROVIDER == "gemini" else cls.MODEL

    @classmethod
    def tz(cls):
        return ZoneInfo(cls.TIMEZONE)


Config.DATA_DIR.mkdir(parents=True, exist_ok=True)
