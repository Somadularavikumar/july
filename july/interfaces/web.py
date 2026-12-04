"""HUD dashboard: python -m july web  ->  http://127.0.0.1:8765

Security:
- Binds to 127.0.0.1 by default and rejects other Host headers (blocks DNS-rebinding).
- Every API call needs a per-run token that only the page itself gets (blocks other sites
  in your browser from POSTing to July).
- To open it from your phone on the LAN set WEB_HOST=0.0.0.0 AND WEB_TOKEN=<long secret>,
  then visit http://<pc-ip>:8765/?key=<secret>.
"""
import base64
import binascii
import hmac
import ipaddress
import secrets
import sys
import threading
import time
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_from_directory

from .. import brain as brain_mod, db, safety
from ..config import Config
from ..scheduler import Scheduler, telegram_send
from ..tools import core, food_tools, xray

STATIC = Path(__file__).resolve().parent.parent / "web"
SESSION_TOKEN = secrets.token_urlsafe(32)
app = Flask(__name__, static_folder=None)
B = None
_cache = {}
_notes, _notes_lock = [], threading.Lock()


def cached(key, ttl, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    try:
        val = fn()
    except Exception as e:
        val = {"error": str(e)[:200]}
    _cache[key] = (time.time(), val)
    return val


def notify(text):
    with _notes_lock:
        _notes.append({"id": len(_notes) + 1, "text": text, "ts": db.now_iso()})
    telegram_send(text)
    from .. import island
    if island.current:  # reminders drip out of the desktop Island too
        island.current.notify(text)


def _is_loopback(host):
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def _intruder(what):
    """A blocked request: log it and tell you (old dashboard tabs after a restart are yours, not an attack)."""
    from .. import security as sec
    if request.headers.get("Sec-Fetch-Site") == "same-origin" and request.method != "OPTIONS":
        return                                   # July's own page with an old key: it reloads itself
    origin = request.headers.get("Origin") or request.headers.get("Referer") or ""
    who = origin.split("/")[2] if origin.count("/") >= 2 else (request.remote_addr or "unknown")
    sec.alert("web-blocked", f"{what} ({request.method} {request.path[:60]} from {who}). Blocked.", source=who)


@app.before_request
def security():
    host = (request.host or "").rsplit(":", 1)[0].strip("[]")
    if _is_loopback(Config.WEB_HOST) and not _is_loopback(host):
        _intruder(f"A website tried to reach July through the address '{host[:40]}' (DNS-rebinding trick)")
        abort(403)  # DNS rebinding guard
    if request.path.startswith("/api/"):
        if not hmac.compare_digest(request.headers.get("X-July-Token", ""), SESSION_TOKEN):
            _intruder("Something tried to use July without the secret key")
            abort(401)


@app.after_request
def headers(resp):
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    resp.headers["Cross-Origin-Resource-Policy"] = "same-origin"     # other sites can't load July's files
    return resp


@app.get("/")
def index():
    if Config.WEB_TOKEN and not hmac.compare_digest(request.args.get("key", ""), Config.WEB_TOKEN):
        _intruder("Someone tried to open the dashboard with a wrong key")
        abort(401)
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    html = html.replace("__TOKEN__", SESSION_TOKEN).replace("__NAME__", Config.USER_NAME)
    return html, 200, {"Content-Type": "text/html; charset=utf-8"}


@app.get("/static/<path:p>")
def static_files(p):
    return send_from_directory(STATIC, p)


def _google():
    from ..tools import google_tools as g
    if not g.connected():
        return {"connected": False}
    return {"connected": True, "events": g.calendar_events(2), "unread": g.unread_count(), "latest": g.latest_unread(3)}


def _canvas():
    from ..tools import canvas_tools as c
    if not c.connected():
        return {"connected": False}
    items = c.upcoming(10)[:8]
    return {"connected": True, "items": [{"title": e["title"], "course": e["course"], "url": e["url"],
                                          "due": e["due"].isoformat() if e["due"] else None,
                                          "submitted": e["submitted"]} for e in items]}


def _spending():
    rows = db.q("SELECT category, SUM(amount) s FROM expenses WHERE ts >= date('now','-30 day') "
                "GROUP BY category ORDER BY s DESC")
    return {"total": round(sum(r["s"] for r in rows), 2), "top": [[r["category"], round(r["s"], 2)] for r in rows[:4]]}


def _calories():
    t = food_tools.today_data()
    return {k: t[k] for k in ("goal", "calories", "protein", "carbs", "fat", "left")} | {"count": len(t["meals"])}


@app.post("/api/food_scan")
def food_scan():
    """The browser sends one camera frame (base64 JPEG); Gemini estimates the food and July logs it."""
    data = request.get_json(force=True) or {}
    raw = (data.get("image") or "").split(",")[-1]
    try:
        jpeg = base64.b64decode(raw, validate=True)
    except (ValueError, binascii.Error):
        return jsonify({"reply": "That photo didn't come through."}), 400
    if not jpeg or len(jpeg) > 4_000_000:
        return jsonify({"reply": "That photo didn't come through."}), 400
    reply = food_tools.scan_food(jpeg)
    db.x("INSERT INTO audit(ts,chat_id,tool,args,result,approved) VALUES(?,?,?,?,?,?)",
         (db.now_iso(), "web", "scan_food", "{}", reply[:500], None))
    return jsonify({"reply": reply, "tools": ["scan_food"]})


_scans = {}   # scan id -> photo, kept in memory only for the parts step (last few scans)


def _photo(data):
    raw = (data.get("image") or "").split(",")[-1]
    try:
        jpeg = base64.b64decode(raw, validate=True)
    except (ValueError, binascii.Error):
        return None
    return jpeg if jpeg and len(jpeg) <= 4_000_000 else None


@app.post("/api/xray/identify")
def xray_identify():
    """X-Ray scan step 1: one camera frame -> what the object is and where it is in the photo."""
    jpeg = _photo(request.get_json(force=True) or {})
    if not jpeg:
        return jsonify({"error": "That photo didn't come through."}), 400
    try:
        r = xray.identify(jpeg)
    except Exception as e:
        return jsonify({"error": str(e)[:200]}), 502
    sid = secrets.token_hex(6)
    _scans[sid] = jpeg
    while len(_scans) > 3:
        _scans.pop(next(iter(_scans)))
    return jsonify(r | {"scan": sid})


@app.post("/api/xray/parts")
def xray_parts():
    """Step 2: what's inside it, laid out for the exploded hologram."""
    d = request.get_json(force=True) or {}
    try:
        return jsonify(xray.parts(str(d.get("name", "")), str(d.get("category", "")), _scans.get(str(d.get("scan", ""))),
                                deep=bool(d.get("deep"))))
    except Exception as e:
        return jsonify({"error": str(e)[:200]}), 502


@app.post("/api/xray/part")
def xray_part():
    """Step 3 (when you grab a part): the detailed info card."""
    d = request.get_json(force=True) or {}
    try:
        return jsonify(xray.part_info(str(d.get("name", "")), str(d.get("part", "")), str(d.get("model", "")),
                                      str(d.get("role", ""))))
    except Exception as e:
        return jsonify({"error": str(e)[:200]}), 502


@app.get("/api/security")
def security_log():
    """The last blocked attempts (newest last)."""
    from .. import security as sec
    return jsonify({"log": sec.recent(30)})


@app.post("/api/xray/assembly")
def xray_assembly():
    """Build mode: the order the parts go together in, one spoken line per step."""
    d = request.get_json(force=True) or {}
    try:
        return jsonify(xray.assembly(str(d.get("name", "")), d.get("parts") or []))
    except Exception as e:
        return jsonify({"error": str(e)[:200]}), 502


@app.post("/api/xray/diagnose")
def xray_diagnose():
    """"What's wrong with it?": the parts that most likely cause the problem you describe."""
    d = request.get_json(force=True) or {}
    try:
        return jsonify(xray.diagnose(str(d.get("name", "")), d.get("parts") or [], str(d.get("problem", "")),
                                     _scans.get(str(d.get("scan", "")))))
    except Exception as e:
        return jsonify({"error": str(e)[:200]}), 502


# ---------------- voice lock (only answer the owner's voice) ----------------
_enroll = {}    # sentence number -> (voiceprint, seconds) while learning your voice


def _listener():
    from ..clap import ClapListener
    return ClapListener.active


@app.get("/api/voice/status")
def voice_status():
    from .. import voiceprint
    from .. import island
    li = _listener()
    return jsonify({"active": voiceprint.active(), "enrolled": voiceprint.enrolled(), "available": voiceprint.available(),
                    "listening": li is not None and li.model is not None,
                    # July's own listener hears you and hands the dashboard your words (no online browser speech needed)
                    "ears": island.current is not None and li is not None and li.model is not None and li.is_alive(),
                    "sentences": voiceprint.SENTENCES})


@app.post("/api/voice/listen")
def voice_listen():
    """Dashboard asks July's listener for the next thing said (follow-up after an answer, or the mic button)."""
    from .. import island
    d = request.get_json(silent=True) or {}
    c = island.current
    ok = bool(c and c.dash_listen(follow=bool(d.get("follow", True)), wait=float(d.get("wait", 4.5))))
    return jsonify({"ok": ok})


@app.post("/api/voice/enroll")
def voice_enroll():
    """Learn your voice: the page shows a sentence, this records you saying it (step 0..4), then done=true saves."""
    from .. import voiceprint
    d = request.get_json(silent=True) or {}
    li = _listener()
    if not voiceprint.available() or li is None or li.model is None:
        return jsonify({"ok": False, "why": "Voice learning needs July's offline speech models in data/models."}), 503
    if d.get("done"):
        r = voiceprint.learn([_enroll[k] for k in sorted(_enroll)])
        _enroll.clear()
        return jsonify(r)
    step = int(d.get("step", 0))
    if step == 0:
        _enroll.clear()
    li.mute = False
    audio = li.record_once(wait=8.0, longest=12.0)
    secs = li.voiced(audio)
    if audio is None or li.heard_voice is None or secs < 0.8:
        return jsonify({"ok": False, "why": "I didn't hear that clearly. Let's try that one again."})
    _enroll[step] = li.heard_voice
    return jsonify({"ok": True, "heard": li.heard_text, "secs": round(secs, 1)})


@app.post("/api/voice/forget")
def voice_forget():
    from .. import voiceprint
    voiceprint.forget()
    return jsonify({"ok": True})


@app.post("/api/voice/check")
def voice_check():
    """Was what was just said (since the page started hearing it) the owner's voice?"""
    from .. import voiceprint
    if not voiceprint.active():
        return jsonify({"ok": True, "active": False})
    li = _listener()
    if li is None:
        return jsonify({"ok": True, "active": False, "why": "no listener"})
    d = request.get_json(silent=True) or {}
    since = float(d.get("since", 0)) / 1000.0 or time.time() - 6
    voice = li.voice_since(since - 0.4)
    if voice is None:                                  # no speech measured at all: ask them to repeat
        print("[voice lock] dashboard: couldn't measure the voice (no clear speech captured)", flush=True)
        return jsonify({"ok": False, "active": True, "score": 0, "unsure": True})
    ok, score = voiceprint.judge(voice)                # None = too short to judge -> allowed
    return jsonify({"ok": ok is not False, "active": True, "score": round(score, 2), "unsure": False})


@app.post("/api/voice/speaking")
def voice_speaking():
    """The page tells us while July is talking out loud, so her own voice isn't mistaken for someone else's."""
    li = _listener()
    if li is not None:
        li.mute = bool((request.get_json(silent=True) or {}).get("on"))
    return jsonify({"ok": True})


_actions = []   # one-shot things the Island asks the open dashboard to do (e.g. "scan")


def request_action(name):
    _actions.append((time.time(), name))
    del _actions[:-5]


@app.get("/api/actions")
def actions():
    now = time.time()
    out = [n for t, n in _actions if now - t < 8]   # stale requests are dropped, not replayed later
    _actions.clear()
    return jsonify(out)


@app.get("/api/state")
def state():
    since = int(request.args.get("notes_since", 0))
    with _notes_lock:
        notes = [n for n in _notes if n["id"] > since]
    return jsonify({
        "user": Config.USER_NAME, "model": Config.model_name(), "tz": Config.TIMEZONE,
        "system": cached("sys", 3, core.system_data),
        "weather": cached("weather", 600, core.weather_data),
        "google": cached("google", 300, _google),
        "canvas": cached("canvas", 600, _canvas),
        "todos": db.q("SELECT id, task, due FROM todos WHERE done=0 ORDER BY due IS NULL, due, id LIMIT 8"),
        "reminders": db.q("SELECT id, text, due_ts, recur FROM reminders WHERE active=1 ORDER BY due_ts LIMIT 6"),
        "spending": _spending(),
        "calories": _calories(),
        "memories": db.q("SELECT COUNT(*) n FROM memories")[0]["n"],
        "pending": safety.pending(),
        "usage": {"used": safety.tokens_used_today(), "limit": Config.DAILY_TOKEN_LIMIT},
        "notes": notes,
    })


@app.post("/api/quit")
def quit_july():
    """'July, shut down' -> stop the whole app (the Desktop icon starts her again)."""
    import os
    threading.Timer(1.5, lambda: os._exit(0)).start()
    return jsonify({"ok": True})


@app.post("/api/log")
def browser_log():
    """The HUD reports microphone events here so problems show up in the console."""
    msg = str((request.get_json(force=True) or {}).get("e", ""))[:300]
    print(f"[browser] {msg}", flush=True)
    return jsonify({"ok": True})


@app.post("/api/chat")
def chat():
    data = request.get_json(force=True) or {}
    text = (data.get("text") or "").strip()[:4000]
    if not text:
        return jsonify({"reply": ""})
    if text == "/briefing":
        text = brain_mod.BRIEFING_PROMPT
    if text == "/reset":
        brain_mod.reset("web")
        return jsonify({"reply": "Chat cleared.", "tools": []})
    if data.get("voice"):
        text += ("\n(voice mode: start with 1-3 short spoken sentences. If they asked for code, a list, an email or "
                 "anything long, ALSO include the full thing after that, e.g. in a ``` block - the screen shows it, "
                 "only the plain sentences are read aloud.)")
    tools = []
    since = safety.last_pending_id()
    try:
        reply = B.ask(text, "web", on_tool=lambda n, a: tools.append(n))
    except Exception as e:
        reply = f"Error: {e}"
    _cache.pop("google", None)  # data may have changed
    return jsonify({"reply": reply, "tools": tools, "pending": safety.pending("web", since)})


@app.post("/api/approve/<int:pid>")
def approve(pid):
    return jsonify({"result": safety.approve(pid)})


@app.post("/api/deny/<int:pid>")
def deny(pid):
    return jsonify({"result": safety.deny(pid)})


@app.post("/api/todo/<int:tid>/done")
def todo_done(tid):
    return jsonify({"result": core.complete_todo(tid)})


def _grant_media(profile, url):
    """Keep camera + microphone allowed for July's own page in July's own Edge profile (never your normal Edge),
    so a click on "Block" once can't leave her blind or deaf. Only touched while that window is closed."""
    import json
    from urllib.parse import urlsplit
    prefs = profile / "Default" / "Preferences"
    try:
        u = urlsplit(url)
        origins = {f"{u.scheme}://{u.netloc},*"}
        d = json.loads(prefs.read_text(encoding="utf-8")) if prefs.exists() else {}
        ex = d.setdefault("profile", {}).setdefault("content_settings", {}).setdefault("exceptions", {})
        changed = False
        for kind in ("media_stream_camera", "media_stream_mic"):
            for o in origins:
                if ex.setdefault(kind, {}).get(o, {}).get("setting") != 1:
                    ex[kind][o] = {"setting": 1}
                    changed = True
        if changed:
            prefs.parent.mkdir(parents=True, exist_ok=True)
            prefs.write_text(json.dumps(d), encoding="utf-8")
    except Exception as e:
        print("couldn't pre-allow July's camera/mic:", e, flush=True)


@app.post("/api/settings/camera")
def open_camera_settings():
    """The dashboard's "open camera settings" button: Windows' camera privacy page (you decide there)."""
    import os
    try:
        os.startfile("ms-settings:privacy-webcam")
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)[:120]})
    return jsonify({"ok": True})


def _open_browser(url):
    """Open July in its own Edge app window. It uses a separate profile so that:
    - July may talk as soon as it starts (browsers normally block speech until you click), and
    - the mic/camera 'Allow' you give once is remembered just for July."""
    import os
    import shutil
    import subprocess
    import webbrowser
    edge = shutil.which("msedge") or next((p for p in (
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe")) if os.path.exists(p)), None)
    if not edge:
        return webbrowser.open(url)
    _grant_media(Config.DATA_DIR / "edge-profile", url)
    subprocess.Popen([edge, f"--app={url}", f"--user-data-dir={Config.DATA_DIR / 'edge-profile'}",
                      "--autoplay-policy=no-user-gesture-required", "--start-fullscreen",
                      "--no-first-run", "--no-default-browser-check"])


@app.post("/api/window")
def window_action():
    """Minimize / close July's window (her own buttons, since the title bar is gone)."""
    import ctypes
    from ..tools.pc_tools import _july_window
    action = (request.get_json(force=True) or {}).get("action")
    hwnd = _july_window()
    if hwnd and action == "minimize":
        ctypes.windll.user32.ShowWindow(hwnd, 6)
    elif hwnd and action == "close":
        ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE; July keeps running in the background
    return jsonify({"ok": bool(hwnd)})


def run():
    global B
    if not _is_loopback(Config.WEB_HOST) and not Config.WEB_TOKEN:
        raise SystemExit("Refusing to listen on the network without WEB_TOKEN set in .env.")
    B = brain_mod.Brain()
    Scheduler(notify, B).start()
    if Config.TELEGRAM_BOT_TOKEN:  # one program runs both: HUD + phone bot
        from .telegram_bot import start_in_background
        start_in_background(B)
    url = f"http://{'127.0.0.1' if Config.WEB_HOST in ('0.0.0.0', '::') else Config.WEB_HOST}:{Config.WEB_PORT}/"
    if Config.WEB_TOKEN:
        url += "?key=<WEB_TOKEN>"
    print(f"July HUD running at {url}  (Ctrl+C to stop)")
    island_on = False
    if not Config.WEB_TOKEN and Config.ISLAND and sys.platform == "win32":
        try:  # the desktop Island: say "July" and it pops up; "open dashboard" opens this HUD
            from .. import island
            island.start(url, B)
            island_on = True
        except Exception as e:
            print("Island unavailable, falling back to the dashboard:", e, flush=True)
    if not Config.WEB_TOKEN and not island_on:
        from .. import clap
        clap.start(url)  # clap to open July even when her window is closed

    if Config.WEB_OPEN_BROWSER and not Config.WEB_TOKEN and not island_on:
        threading.Timer(1.2, lambda: _open_browser(url)).start()
    app.run(host=Config.WEB_HOST, port=Config.WEB_PORT, threaded=True)
