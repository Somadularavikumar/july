"""July desktop launcher (no console window).

Double-click the July icon -> if July is already running, just show her window;
otherwise start her in the background (log: data/july.log) and she opens herself.
"""
import os
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

from july.config import Config  # noqa: E402


def running():
    try:
        with socket.create_connection(("127.0.0.1", Config.WEB_PORT), timeout=0.5):
            return True
    except OSError:
        return False


if running():
    from july.interfaces.web import _open_browser
    _open_browser(f"http://127.0.0.1:{Config.WEB_PORT}/")
else:
    pyw = Path(sys.executable).with_name("pythonw.exe")
    log = open(Config.DATA_DIR / "july.log", "a", encoding="utf-8")
    env = dict(os.environ, PYTHONIOENCODING="utf-8")   # the log is UTF-8: emoji in messages must not crash a print
    subprocess.Popen([str(pyw if pyw.exists() else sys.executable), "-u", "-m", "july", "web"], cwd=ROOT,
                     stdout=log, stderr=log, stdin=subprocess.DEVNULL, env=env,
                     creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS)
