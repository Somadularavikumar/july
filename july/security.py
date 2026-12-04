"""Security alerts: every blocked attempt to get into July is logged and you're told about it.

What raises an alert:
- someone who isn't you messages your Telegram bot, or sends wrong pairing codes
- another website (or a program on this PC) calls July's server without the secret key
- a web page / email tried to make July send your data somewhere (blocked by the safety gate)

Alerts go to data/security.log, the Island (a red drip), the dashboard and your phone (Telegram).
The same kind of attempt from the same source is only announced once every 10 minutes, so an attack
can't flood you, but every single attempt is still written to the log.
"""
import threading
import time

from .config import Config

LOG = Config.DATA_DIR / "security.log"
QUIET = 600                      # seconds between alerts for the same kind + source
_last = {}
_lock = threading.Lock()


def alert(kind, detail, source=""):
    """Log a blocked attempt and (rate-limited) notify you."""
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"{stamp}  {kind:<14} {source[:60]:<20} {detail[:300]}"
    with _lock:
        try:
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(line.replace("\n", " ") + "\n")
        except Exception:
            pass
        key = (kind, source)
        if time.time() - _last.get(key, 0) < QUIET:
            return False
        _last[key] = time.time()
    print("[security]", line, flush=True)
    text = f"🛡️ Security: {detail}"
    threading.Thread(target=_tell, args=(text,), daemon=True).start()
    return True


def _tell(text):
    try:
        from .scheduler import telegram_send
        telegram_send(text)                       # your phone (only paired / allowed accounts)
    except Exception:
        pass
    try:
        from .interfaces import web
        with web._notes_lock:                     # dashboard toast
            web._notes.append({"id": len(web._notes) + 1, "text": text, "ts": web.db.now_iso()})
    except Exception:
        pass
    try:
        from . import island
        if island.current:                        # red drip on the Island
            island.current.island.add_drip(text[:120], (255, 107, 107))
    except Exception:
        pass


def recent(n=20):
    try:
        return LOG.read_text(encoding="utf-8").splitlines()[-n:]
    except FileNotFoundError:
        return []


# ---------------- prompt-injection guard ----------------
# Tools that bring outside text into the conversation (anyone can write an email or a web page).
UNTRUSTED = {"gmail_search", "gmail_read", "read_url", "research", "search_web", "look_at_screen",
             "calendar_upcoming", "canvas_announcements", "canvas_assignments"}
# Tools that could carry your data out of the laptop, or open something, after reading that text.
OUTBOUND = {"open_url", "read_url"}
TAINT_FOR = 30 * 60              # a conversation stays "has seen outside text" for 30 minutes
_tainted = {}


# Big, well-known sites: a trick link can't hand your data to an attacker through them, so they open without asking.
SAFE_HOSTS = ("google.com", "youtube.com", "youtu.be", "wikipedia.org", "bing.com", "duckduckgo.com", "github.com",
              "microsoft.com", "office.com", "live.com", "instructure.com", "uwstout.edu", "apple.com", "spotify.com",
              "weather.gov", "nasa.gov")


def safe_host(url):
    from urllib.parse import urlparse
    u = url if "://" in url else "https://" + url
    h = (urlparse(u).hostname or "").lower().rstrip(".")
    return any(h == d or h.endswith("." + d) for d in SAFE_HOSTS)


def saw_untrusted(chat_id):
    _tainted[str(chat_id)] = time.time()


def tainted(chat_id):
    return time.time() - _tainted.get(str(chat_id), 0) < TAINT_FOR
