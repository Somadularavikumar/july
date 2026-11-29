"""Voice mode for your laptop: say "July, ..." and it answers out loud.

Needs: pip install -r requirements-voice.txt  (SpeechRecognition, PyAudio, pyttsx3)
"""
import queue
import threading

from .. import brain as brain_mod, safety
from ..scheduler import Scheduler, telegram_send

WAKE = ("july", "hey july", "ok july", "julie", "hey julie", "ok julie", "jolie", "hey jolie")  # common mishearings included


class Voice:
    def __init__(self):
        import pyttsx3
        import speech_recognition as sr
        self.sr = sr
        self.rec = sr.Recognizer()
        self.rec.pause_threshold = 0.8
        self.mic = sr.Microphone()
        self.q = queue.Queue()
        self.engine = pyttsx3.init()
        self.engine.setProperty("rate", 185)
        # Emma is a browser-only voice, so use the closest female Windows voice here (Zira).
        female = next((v for v in self.engine.getProperty("voices") if "zira" in v.name.lower()), None)
        if female:
            self.engine.setProperty("voice", female.id)
        threading.Thread(target=self._speaker, daemon=True).start()

    def _speaker(self):  # pyttsx3 isn't thread safe, so one thread speaks
        while True:
            text = self.q.get()
            self.engine.say(text)
            self.engine.runAndWait()
            self.q.task_done()

    def say(self, text):
        print(f"july> {text}")
        self.q.put(text.replace("*", "").replace("#", ""))
        self.q.join()

    def listen(self, timeout=None, limit=12):
        with self.mic as src:
            self.rec.adjust_for_ambient_noise(src, duration=0.3)
            try:
                audio = self.rec.listen(src, timeout=timeout, phrase_time_limit=limit)
            except self.sr.WaitTimeoutError:
                return ""
        try:
            return self.rec.recognize_google(audio)  # free Google web STT
        except (self.sr.UnknownValueError, self.sr.RequestError):
            return ""


def run():
    b = brain_mod.Brain()
    v = Voice()

    def notify(text):
        v.say(text.replace("⏰", "").replace("☀️", ""))
        telegram_send(text)

    Scheduler(notify, b).start()
    v.say("July online.")
    print("Say 'July' followed by your request. Ctrl+C to quit.")
    while True:
        heard = v.listen().strip()
        if not heard:
            continue
        low = heard.lower()
        wake = next((w for w in WAKE if low.startswith(w)), None)
        if not wake:
            continue
        print(f"you> {heard}")
        cmd = heard[len(wake):].strip(" ,.")
        if not cmd:
            v.say("Yes?")
            cmd = v.listen(timeout=6)
            if not cmd:
                continue
        since = safety.last_pending_id()
        try:
            reply = b.ask(cmd + "\n(voice mode: answer in 1-3 spoken sentences)", "voice")
        except Exception as e:
            reply = f"Something went wrong: {e}"
        v.say(reply)
        for p in safety.pending("voice", since):
            v.say(f"Waiting for approval: {p['summary'][:200]}. Say yes or no.")
            ans = v.listen(timeout=8).lower()
            v.say(safety.approve(p["id"]) if ans.startswith(("yes", "yeah", "approve", "do it"))
                  else safety.deny(p["id"]))
