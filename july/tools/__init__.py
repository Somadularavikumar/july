"""Tool registry. Each tool = a Python function + a JSON schema Claude sees.

Tools marked sensitive=True never run straight from the model: they are queued
and only run after you approve them (see july/safety.py).
"""
import json

from .. import db

REGISTRY = {}


def tool(name, description, properties=None, required=None, sensitive=False, summary=None):
    def wrap(fn):
        REGISTRY[name] = {
            "fn": fn,
            "sensitive": sensitive,
            "summary": summary,  # fn(args) -> human readable line for approval prompt
            "schema": {
                "name": name,
                "description": description,
                "input_schema": {
                    "type": "object",
                    "properties": properties or {},
                    "required": required or [],
                },
            },
        }
        return fn
    return wrap


def schemas():
    return [t["schema"] for t in REGISTRY.values()]


def run_now(name, args, chat_id="local", approved=None):
    """Actually execute a tool and write it to the audit log."""
    t = REGISTRY.get(name)
    if not t:
        return f"Unknown tool: {name}"
    try:
        result = t["fn"](**args)
    except TypeError as e:
        result = f"Bad arguments for {name}: {e}"
    except Exception as e:  # a tool error should never crash July
        result = f"Error in {name}: {type(e).__name__}: {e}"
    result = result if isinstance(result, str) else json.dumps(result, default=str, indent=1)
    db.x("INSERT INTO audit(ts,chat_id,tool,args,result,approved) VALUES(?,?,?,?,?,?)",
         (db.now_iso(), str(chat_id), name, json.dumps(args), result[:500],
          None if approved is None else int(approved)))
    return result


def load_all():
    # importing registers the tools
    from . import canvas_tools, core, food_tools, google_tools, pc_tools  # noqa: F401
    return REGISTRY
