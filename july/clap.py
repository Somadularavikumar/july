"""Open July by voice ("July") or with a clap, even when her window is closed.

Runs inside July's background process and listens to the microphone:
- Wake word: offline speech recognition (Vosk, small English model in data/models) listening only for "July".
  Works without internet and nothing leaves the laptop.
- Clap: a sudden sharp sound that dies away within ~0.1 s (speech, music and typing don't).
Audio is analysed in memory and thrown away immediately; nothing is recorded.

.env: CLAP_TO_OPEN = 1 single clap (default) / 2 double clap / 0 off
      VOICE_TO_OPEN = 1 say "July" to open (default) / 0 off
      CLAP_DEBUG = 1 writes sound levels to data/july.log (for tuning)
"""
import json
import os
import threading
import time

from .config import Config

RATE = 16000
BLOCK = 320            # 20 ms
DEBUG = os.getenv("CLAP_DEBUG") == "1"
MODEL_DIR = Config.DATA_DIR / "models" / "vosk-model-small-en-us-0.15"


class ClapListener(threading.Thread):
    def __init__(self, on_clap, claps=1, on_word=None):
        super().__init__(daemon=True, name="wake")
        self.on_clap, self.claps, self.on_word = on_clap, claps, on_word
        self.ambient = 0.001          # running background loudness (RMS of the raw mic signal)
        self.pending = None           # (time, peak, rms) of a possible clap waiting for its decay check
        self.after = []
        self.last_claps = []
        self.cooldown = 0
        self.paused = False           # True while July's window is open (the browser listens then)
        self.level = 0.01             # slow follower of loud sounds, used for automatic gain
        self.rec = None
        self._dbg_t = 0
        self.recent = [0.0, 0.0, 0.0]   # RMS of the last 3 blocks (60 ms)

    # ---------- main loop ----------
    def run(self):
        try:
            import numpy as np
            import sounddevice as sd
        except ImportError:
            print("Clap/voice-to-open needs: pip install sounddevice numpy", flush=True)
            return
        self.rec = self._vosk() if self.on_word else None
        while True:
            try:
                with sd.InputStream(samplerate=RATE, channels=1, blocksize=BLOCK, dtype="float32") as stream:
                    print("Listening for claps" + (' and "July"' if self.rec else "") + " (window closed).", flush=True)
                    while True:
                        block, _ = stream.read(BLOCK)
                        if not self.paused:
                            self.feed(np.asarray(block[:, 0]), time.time())
            except Exception as e:     # mic unplugged / busy: try again in a bit
                print("wake listener:", e, flush=True)
                time.sleep(10)

    def _vosk(self):
        if not MODEL_DIR.exists():
            print(f"Voice-to-open: speech model missing at {MODEL_DIR}", flush=True)
            return None
        try:
            from vosk import KaldiRecognizer, Model, SetLogLevel
            SetLogLevel(-1)
            rec = KaldiRecognizer(Model(str(MODEL_DIR)), RATE, json.dumps(["july", "hey july", "julie", "[unk]"]))
            rec.SetWords(True)
            return rec
        except Exception as e:
            print("Voice-to-open unavailable:", e, flush=True)
            return None

    def feed(self, x, now):
        import numpy as np
        peak = float(np.max(np.abs(x)))
        rms = float(np.sqrt(np.mean(x * x))) + 1e-9
        self.level = max(rms, self.level * 0.9995)       # remembers how loud speech usually is
        if self.rec is not None and self.on_word:
            self._listen_word(x, now)
        self._listen_clap(x, peak, rms, now)
        if DEBUG and peak > self.ambient * 8 and now - self._dbg_t > 0.3:
            self._dbg_t = now
            print(f"[sound] peak={peak:.4f} rms={rms:.4f} ambient={self.ambient:.5f}", flush=True)

    # ---------- "July" ----------
    def _listen_word(self, x, now):
        import numpy as np
        gain = min(200.0, max(1.0, 0.08 / max(self.level, 1e-5)))      # quiet laptop mics: boost to a usable level
        pcm = np.clip(x * gain * 32767, -32768, 32767).astype("<i2").tobytes()
        if self.rec.AcceptWaveform(pcm):
            res = json.loads(self.rec.Result())
            words = [w for w in res.get("result", []) if w.get("word") in ("july", "julie")]
            if DEBUG and res.get("text"):
                print(f"[voice] heard '{res.get('text')}' conf={[round(w.get('conf', 0), 2) for w in res.get('result', [])]}", flush=True)
            if words and max(w.get("conf", 0) for w in words) > 0.6 and now > self.cooldown:
                self.cooldown = now + 4
                self._fire(self.on_word, "voice")

    # ---------- clap ----------
    def _listen_clap(self, x, peak, rms, now):
        if self.pending:
            self.after.append(rms)
            if len(self.after) >= 5:                       # ~100 ms later: did it die away like a clap?
                t, p_peak, p_rms = self.pending
                decayed = max(self.after[2:]) < p_rms * 0.35
                if DEBUG:
                    print(f"[clap?] peak={p_peak:.4f} rms={p_rms:.4f} after={max(self.after[2:]):.4f} -> {decayed}", flush=True)
                if decayed:
                    self.clap(t)
                self.pending, self.after = None, []
            return
        sharp = peak / rms > 3.0                           # spiky, not a smooth sound
        loud = peak > max(0.02, self.ambient * 15) and rms > self.ambient * 5
        sudden = max(self.recent) < rms * 0.25             # jumped out of quiet (speech ramps up/down instead)
        self.recent = self.recent[1:] + [rms]
        if loud and sharp and sudden and now > self.cooldown:
            if _crisp(x):
                self.pending, self.after = (now, peak, rms), []
                return
            if DEBUG:
                print(f"[clap?] peak={peak:.4f} rejected: low thud, not a crisp clap (hf={_crisp(x, ratio=True):.2f})", flush=True)
        # background level = the QUIET floor: drops quickly, rises only very slowly, so talking or music
        # doesn't raise it (otherwise claps after a conversation would no longer stand out)
        if rms < self.ambient:
            self.ambient = 0.9 * self.ambient + 0.1 * rms
        else:
            self.ambient = min(rms, self.ambient * 1.0007)

    def clap(self, t):
        self.last_claps = [c for c in self.last_claps if t - c < 1.2] + [t]
        if len(self.last_claps) >= self.claps:
            if self.claps == 1 or 0.2 < self.last_claps[-1] - self.last_claps[-2] < 1.0:
                self.last_claps = []
                self.cooldown = t + 4
                self._fire(self.on_clap, "clap")

    def _fire(self, fn, why):
        try:
            fn()
            print(f"{'👏 Clap' if why == 'clap' else '🗣 \"July\"'} detected: opening July.", flush=True)
        except Exception as e:
            print("wake action failed:", e, flush=True)


def _crisp(x, ratio=False):
    """Claps are a high, crisp 'snap' (lots of energy above ~1.2 kHz); desk knocks and thuds are low."""
    import numpy as np
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
    freqs = np.fft.rfftfreq(len(x), 1 / RATE)
    total = spec[freqs > 80].sum() + 1e-12
    r = spec[freqs > 1200].sum() / total
    return r if ratio else r > 0.35


def show_july(url):
    """Bring July's window to the front, or open it if it's closed."""
    import ctypes
    from .tools.pc_tools import _july_window
    hwnd = _july_window()
    if hwnd:
        user32 = ctypes.windll.user32
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)               # restore if minimized
        user32.SetForegroundWindow(hwnd)
        return "focused"
    from .interfaces.web import _open_browser
    _open_browser(url)
    return "opened"


def start(url):
    claps, voice = Config.CLAP_TO_OPEN, Config.VOICE_TO_OPEN
    if claps <= 0 and not voice:
        return None
    opener = lambda: show_july(url)  # noqa: E731
    listener = ClapListener(opener if claps > 0 else (lambda: None), claps=max(claps, 1),
                            on_word=opener if voice else None)
    if claps <= 0:
        listener.clap = lambda t: None

    def watch_window():  # only listen while July's window is closed (her own browser listens when it's open)
        from .tools.pc_tools import _july_window
        while True:
            try:
                listener.paused = bool(_july_window())
            except Exception:
                listener.paused = False
            time.sleep(1)
    threading.Thread(target=watch_window, daemon=True, name="wake-window").start()
    listener.start()
    return listener
