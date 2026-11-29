"""Text chat in the terminal."""
from .. import brain as brain_mod, safety
from ..config import Config
from ..scheduler import Scheduler, telegram_send

HELP = "Commands: /reset (clear chat), /pending, /usage, /briefing, /quit"


def handle_pending(chat_id, since, ask=input, say=print):
    for p in safety.pending(chat_id, since):
        say(f"\n⚠️  Approve action #{p['id']}?\n{p['summary']}")
        ans = ask("Approve? [y/N] ").strip().lower()
        say(safety.approve(p["id"]) if ans in ("y", "yes") else safety.deny(p["id"]))


def run():
    b = brain_mod.Brain()

    def notify(text):
        print(f"\n{text}\nyou> ", end="", flush=True)
        telegram_send(text)  # also ping your phone if Telegram is set up

    Scheduler(notify, b).start()
    print(f"July online ({Config.model_name()}). {HELP}")
    chat = "cli"
    while True:
        try:
            text = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nbye")
            return
        if not text:
            continue
        if text == "/quit":
            return
        if text == "/reset":
            brain_mod.reset(chat); print("Chat cleared."); continue
        if text == "/usage":
            print(f"{safety.tokens_used_today():,} / {Config.DAILY_TOKEN_LIMIT:,} tokens today"); continue
        if text == "/briefing":
            text = brain_mod.BRIEFING_PROMPT
        if text == "/pending":
            handle_pending(chat, 0); continue
        since = safety.last_pending_id()
        try:
            reply = b.ask(text, chat, on_tool=lambda n, a: print(f"  · {n}"))
        except Exception as e:
            reply = f"Error: {e}"
        print(f"july> {reply}")
        handle_pending(chat, since)
