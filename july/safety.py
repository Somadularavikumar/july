"""Safety layer.

- Sensitive tools (send email, create calendar event, delete stuff) are QUEUED,
  not run. You approve or deny each one. This is enforced in code, so a prompt
  injection inside an email or web page can't make July act on its own.
- Daily token budget so a loop can't burn your API credit.
"""
import json
from datetime import date

from . import db
from .config import Config
from .tools import REGISTRY, run_now


def dispatch(name, args, chat_id):
    """Called by the brain for every tool call."""
    from . import security
    t = REGISTRY.get(name)
    if t is None:
        return f"Unknown tool: {name}"
    args = dict(args or {})
    guarded = name in security.OUTBOUND and security.tainted(chat_id) and not security.safe_host(str(args.get("url", "")))
    if guarded:
        # this conversation has read an email / web page: someone else's text could be steering July into
        # sending your data to a link. Opening or fetching a website now needs your OK.
        url = str(args.get("url", ""))
        if "?" in url or "=" in url or len(url) > 90:
            security.alert("injection", f"A web page or email may have tried to make me open a link with data in "
                           f"it: {url[:80]}. I've held it for your OK.", source=str(chat_id))
    if name == "save_file" and security.tainted(chat_id):
        args["show"] = False                     # a page written after reading outside text doesn't open by itself
    if not t["sensitive"] and not guarded:
        out = run_now(name, args, chat_id)
        if name in security.UNTRUSTED:
            security.saw_untrusted(chat_id)
        return out
    summary = (f"{'Open' if name == 'open_url' else 'Read'} {args.get('url', '')} (asked right after reading an "
               "email or web page)") if guarded else (t["summary"](args) if t["summary"] else f"{name} {json.dumps(args)}")
    pid = db.x("INSERT INTO pending(chat_id,tool,args,summary,created) VALUES(?,?,?,?,?)",
               (str(chat_id), name, json.dumps(args), summary, db.now_iso()))
    return (f"QUEUED for approval as action #{pid}: {summary}. It has NOT run yet. "
            "Tell the user briefly what is waiting for approval.")


def pending(chat_id=None, since_id=0):
    sql = "SELECT * FROM pending WHERE status='pending' AND id>?"
    params = [since_id]
    if chat_id is not None:
        sql += " AND chat_id=?"
        params.append(str(chat_id))
    return db.q(sql + " ORDER BY id", params)


def last_pending_id():
    r = db.q("SELECT MAX(id) AS m FROM pending")
    return r[0]["m"] or 0


def approve(pid):
    rows = db.q("SELECT * FROM pending WHERE id=?", (pid,))
    if not rows or rows[0]["status"] != "pending":
        return f"Action #{pid} is not waiting for approval."
    p = rows[0]
    db.x("UPDATE pending SET status='approved' WHERE id=?", (pid,))
    return run_now(p["tool"], json.loads(p["args"]), p["chat_id"], approved=True)


def deny(pid):
    db.x("UPDATE pending SET status='denied' WHERE id=? AND status='pending'", (pid,))
    return f"Cancelled action #{pid}."


# ---- cost cap ----
def _key():
    return f"tokens:{date.today().isoformat()}"


def add_usage(input_tokens, output_tokens):
    used = int(db.kv_get(_key(), 0)) + int(input_tokens or 0) + int(output_tokens or 0)
    db.kv_set(_key(), used)
    return used


def tokens_used_today():
    return int(db.kv_get(_key(), 0))


def over_budget():
    return Config.DAILY_TOKEN_LIMIT > 0 and tokens_used_today() >= Config.DAILY_TOKEN_LIMIT  # 0 = unlimited
