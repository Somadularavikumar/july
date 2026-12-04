"""Talk to July from your phone via Telegram. This is the 24/7 mode."""
import asyncio
import logging
import tempfile

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler,
                          filters)

from .. import brain as brain_mod, safety
from ..config import Config
from ..scheduler import Scheduler, telegram_owners, telegram_send, telegram_try_pair

logging.basicConfig(level=logging.WARNING)
B = None
_whisper = None


def allowed(update: Update):
    return str(update.effective_user.id) in telegram_owners()


async def guard(update: Update):
    if allowed(update):
        return True
    msg = update.effective_message
    if msg and msg.text and await asyncio.to_thread(telegram_try_pair, update.effective_user.id, msg.text):
        await msg.reply_text("✅ Connected! This phone can talk to July now. Try: what's on my calendar today?")
        from .. import island
        if island.current:
            island.current.island.add_drip("📱  Your phone is connected to July.", (61, 255, 168))
        return False
    from .. import security
    u = update.effective_user
    who = f"{u.full_name or 'someone'} (@{u.username or '-'}, id {u.id})"
    security.alert("telegram", f"A stranger messaged your July bot: {who}. Blocked.", source=str(u.id))
    if msg:
        await msg.reply_text("This is a private assistant. To connect your phone, say “July, connect my phone” "
                             "on your laptop and send me the 6-digit code it shows.")
    return False


async def send_pending(update: Update, chat_id, since):
    for p in safety.pending(chat_id, since):
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("✅ Approve", callback_data=f"ok:{p['id']}"),
                                    InlineKeyboardButton("❌ Deny", callback_data=f"no:{p['id']}")]])
        await update.effective_message.reply_text(f"Approve action #{p['id']}?\n\n{p['summary']}", reply_markup=kb)


async def think(update: Update, text: str):
    chat_id = str(update.effective_chat.id)
    since = safety.last_pending_id()
    await update.effective_chat.send_action("typing")
    try:
        reply = await asyncio.to_thread(B.ask, text, chat_id)
    except Exception as e:
        reply = f"Error: {e}"
    for i in range(0, len(reply), 4000):
        await update.effective_message.reply_text(reply[i:i + 4000])
    await send_pending(update, chat_id, since)


async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if await guard(update):
        await think(update, update.message.text)


async def on_voice(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Voice notes -> text with faster-whisper (optional, runs locally)."""
    global _whisper
    if not await guard(update):
        return
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        await update.message.reply_text("Voice notes need: pip install faster-whisper")
        return
    if _whisper is None:
        _whisper = WhisperModel("base", device="cpu", compute_type="int8")
    f = await (update.message.voice or update.message.audio).get_file()
    with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as tmp:
        await f.download_to_drive(tmp.name)
        segs, _ = await asyncio.to_thread(_whisper.transcribe, tmp.name)
        text = " ".join(s.text for s in segs).strip()
    await update.message.reply_text(f"🎙 “{text}”")
    if text:
        await think(update, text)


async def on_button(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not allowed(update):
        from .. import security
        security.alert("telegram", f"Someone who isn't you pressed an approve/deny button (id "
                       f"{update.effective_user.id}). Blocked.", source=str(update.effective_user.id))
        return
    kind, pid = q.data.split(":")
    result = await asyncio.to_thread(safety.approve if kind == "ok" else safety.deny, int(pid))
    await q.edit_message_text(f"{q.message.text}\n\n→ {result}")


async def cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    c = update.message.text.split()[0].lstrip("/").split("@")[0]
    chat_id = str(update.effective_chat.id)
    if c in ("start", "help"):
        await update.message.reply_text(
            "July here. Just talk normally.\n/todos /reminders /briefing /pending /usage /reset")
    elif c == "reset":
        brain_mod.reset(chat_id); await update.message.reply_text("Chat cleared.")
    elif c == "usage":
        await update.message.reply_text(f"{safety.tokens_used_today():,} / {Config.DAILY_TOKEN_LIMIT:,} tokens today")
    elif c == "pending":
        await send_pending(update, chat_id, 0)
    elif c == "todos":
        from ..tools.core import list_todos
        await update.message.reply_text(list_todos())
    elif c == "reminders":
        from ..tools.core import list_reminders
        await update.message.reply_text(list_reminders())
    elif c == "briefing":
        await think(update, brain_mod.BRIEFING_PROMPT)


def _build():
    app = Application.builder().token(Config.TELEGRAM_BOT_TOKEN).build()
    app.add_handler(CommandHandler(["start", "help", "reset", "usage", "pending", "todos", "reminders", "briefing"], cmd))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, on_voice))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    return app


def start_in_background(brain):
    """Run the bot inside another interface (the HUD), sharing its brain and scheduler."""
    import threading
    global B
    B = brain

    def _run():
        asyncio.set_event_loop(asyncio.new_event_loop())
        try:
            _build().run_polling(stop_signals=None, close_loop=False)
        except Exception as e:
            print("Telegram bot stopped:", e)
    threading.Thread(target=_run, daemon=True, name="telegram").start()
    print("Telegram bot running too.")


def run():
    global B
    if not Config.TELEGRAM_BOT_TOKEN:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN in .env (get one from @BotFather).")
    B = brain_mod.Brain()
    Scheduler(telegram_send, B).start()
    print("July Telegram bot running. Ctrl+C to stop.")
    _build().run_polling()
