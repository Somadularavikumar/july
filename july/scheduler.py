"""Background thread: fires reminders and the daily briefing."""
import threading
import time
import traceback
from datetime import datetime

import httpx

from . import db
from .config import Config
from .tools.core import due_reminders


def telegram_owners():
    """Telegram accounts allowed to use July: from .env, plus the phone you paired with a code."""
    paired = db.kv_get("telegram_owner")
    return list(dict.fromkeys(Config.TELEGRAM_ALLOWED_USER_IDS + ([str(paired)] if paired else [])))


def telegram_pair_code():
    """"July, connect my phone": a one-time 6-digit code you send to your bot (good for 10 minutes)."""
    import secrets
    code = f"{secrets.randbelow(900000) + 100000}"
    db.kv_set("telegram_code", code)
    db.kv_set("telegram_code_until", time.time() + 600)
    db.kv_set("telegram_code_tries", 0)
    return code


def telegram_try_pair(user_id, text):
    """True if this message is the current pairing code (then this Telegram account becomes yours)."""
    code = db.kv_get("telegram_code")
    if not code or time.time() > float(db.kv_get("telegram_code_until", 0) or 0):
        return False
    if "".join(ch for ch in str(text) if ch.isdigit()) == str(code) and len(str(text).strip()) <= 12:
        db.kv_set("telegram_owner", str(user_id))
        db.kv_set("telegram_code", "")
        return True
    tries = int(db.kv_get("telegram_code_tries", 0) or 0) + 1
    db.kv_set("telegram_code_tries", tries)
    from . import security
    if tries >= 5:                       # too many wrong codes: the code is thrown away
        db.kv_set("telegram_code", "")
        security.alert("pair-blocked", f"Telegram user {user_id} got the pairing code wrong 5 times. I cancelled the "
                       "code. If that wasn't you, someone else found your bot.", source=str(user_id))
    return False


def telegram_send(text, chat_id=None, reply_markup=None):
    """Plain HTTPS call to the Telegram Bot API (works from any thread)."""
    if not Config.TELEGRAM_BOT_TOKEN:
        return
    targets = [chat_id] if chat_id else telegram_owners()
    for t in targets:
        payload = {"chat_id": t, "text": text[:4000]}
        if reply_markup:
            payload["reply_markup"] = reply_markup
        try:
            httpx.post(f"https://api.telegram.org/bot{Config.TELEGRAM_BOT_TOKEN}/sendMessage", json=payload, timeout=15)
        except Exception as e:
            print("telegram send failed:", e)


class Scheduler(threading.Thread):
    def __init__(self, notify, brain=None, interval=20):
        """notify(text) delivers a message to you (print / speak / telegram)."""
        super().__init__(daemon=True)
        self.notify, self.brain, self.interval = notify, brain, interval

    def tick(self, now=None):
        now = now or datetime.now(Config.tz())
        for r in due_reminders(now):
            self.notify(f"⏰ Reminder: {r['text']}")
        self.battery_check()
        if self.brain and Config.BRIEFING_TIME:
            today = now.date().isoformat()
            hh, mm = map(int, Config.BRIEFING_TIME.split(":"))
            if (now.hour, now.minute) >= (hh, mm) and db.kv_get("briefing_last") != today:
                db.kv_set("briefing_last", today)
                from .brain import BRIEFING_PROMPT
                self.notify("☀️ Morning briefing\n" + self.brain.ask(BRIEFING_PROMPT, chat_id="briefing", save=False))

    def battery_check(self):
        """Warn once when the battery drops to 20% and again at 10% (unplugged only)."""
        try:
            import psutil
            b = psutil.sensors_battery()
        except Exception:
            b = None
        if not b or b.power_plugged:
            db.kv_set("battery_warned", 100)
            return
        warned = int(db.kv_get("battery_warned", 100))
        for level in (10, 20):
            if b.percent <= level < warned:
                db.kv_set("battery_warned", level)
                self.notify(f"🔋 Battery at {int(b.percent)}%. Plug in your charger soon.")
                return

    def run(self):
        while True:
            try:
                self.tick()
            except Exception:
                traceback.print_exc()
            time.sleep(self.interval)
