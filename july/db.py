"""SQLite storage: memory, todos, reminders, notes, expenses, meals, pending actions, audit log."""
import sqlite3
import threading
from datetime import datetime

from .config import Config

_lock = threading.RLock()
_conn = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS memories (id INTEGER PRIMARY KEY, fact TEXT NOT NULL, created TEXT);
CREATE TABLE IF NOT EXISTS todos (id INTEGER PRIMARY KEY, task TEXT NOT NULL, due TEXT, done INTEGER DEFAULT 0, created TEXT);
CREATE TABLE IF NOT EXISTS reminders (id INTEGER PRIMARY KEY, text TEXT NOT NULL, due_ts TEXT NOT NULL,
    recur TEXT, active INTEGER DEFAULT 1, created TEXT);
CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, title TEXT, body TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS expenses (id INTEGER PRIMARY KEY, amount REAL, category TEXT, note TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS meals (id INTEGER PRIMARY KEY, food TEXT, calories REAL, protein REAL, carbs REAL, fat REAL, ts TEXT);
CREATE TABLE IF NOT EXISTS pending (id INTEGER PRIMARY KEY, chat_id TEXT, tool TEXT, args TEXT,
    summary TEXT, status TEXT DEFAULT 'pending', created TEXT);
CREATE TABLE IF NOT EXISTS audit (id INTEGER PRIMARY KEY, ts TEXT, chat_id TEXT, tool TEXT, args TEXT,
    result TEXT, approved INTEGER);
CREATE TABLE IF NOT EXISTS history (id INTEGER PRIMARY KEY, chat_id TEXT, role TEXT, content TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
"""


def conn():
    global _conn
    with _lock:
        if _conn is None:
            _conn = sqlite3.connect(Config.DB_PATH, check_same_thread=False)
            _conn.row_factory = sqlite3.Row
            _conn.executescript(SCHEMA)
        return _conn


def reset_for_tests(path):
    """Point the DB at a new file (used by tests)."""
    global _conn
    with _lock:
        if _conn:
            _conn.close()
        _conn = sqlite3.connect(path, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.executescript(SCHEMA)


def q(sql, params=()):
    with _lock:
        return [dict(r) for r in conn().execute(sql, params).fetchall()]


def x(sql, params=()):
    with _lock:
        c = conn()
        cur = c.execute(sql, params)
        c.commit()
        return cur.lastrowid


def now_iso():
    return datetime.now(Config.tz()).isoformat(timespec="seconds")


def kv_get(k, default=None):
    r = q("SELECT v FROM kv WHERE k=?", (k,))
    return r[0]["v"] if r else default


def kv_set(k, v):
    x("INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, str(v)))
