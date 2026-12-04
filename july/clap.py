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
import collections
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
    active = None                      # the running listener (the web server asks it about voices)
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
        # for the desktop Island: hear the command that comes after "July"
        self.ring = collections.deque(maxlen=int(8 * RATE / BLOCK))   # last 8 s of raw audio (memory only)
        self.fed = 0                  # samples given to the wake-word recogniser so far
        self.model = None             # Vosk model (also used as an offline fallback for transcribing)
        self.capture = None           # set while recording a spoken command
        self.mute = False             # True while July herself is talking
        self.on_level = None          # callback(0..1) with the mic level while recording
        self.on_hint = None           # callback the moment "July" starts to be heard (before it's confirmed)
        self.on_unhint = None         # ...and when it turned out not to be "July"
        self.hinted = False
        # voice lock: a voiceprint is worked out live while anyone talks, so it's ready when they stop
        self.voices = collections.deque(maxlen=24)   # (start, end, voiceprint, seconds) of recent utterances
        self._utt = None
        self._vrec = None
        self._flush = False                         # someone wants the current utterance's voiceprint right now
        self.heard_voice = None                     # (voiceprint, seconds) of the last recorded command
        # dead-mic watch: a mic switched off in hardware (e.g. a mute key) still "works" but only gives silence
        self.on_mic = None                          # callback(True/False) when the mic goes silent / comes back
        self.mic_dead = False
        self._heard_t = time.time()
        ClapListener.active = self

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
                        x = np.asarray(block[:, 0])
                        self._mic_watch(x)
                        if self.capture is not None:
                            self._record(x)
                        elif not self.mute:
                            now = time.time()
                            self.ring.append(x.copy())
                            if not self.paused:
                                self.feed(x, now)
                            else:
                                self._levels(x)              # keep "how loud is speech here" up to date
                            self._voice(x, now)              # (runs while the dashboard is open too)
                        elif self._utt is not None:
                            self._utt = None                 # July started talking: drop the half-heard bit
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
            self.model = Model(str(MODEL_DIR))
            rec = KaldiRecognizer(self.model, RATE, json.dumps(["july", "hey july", "julie", "[unk]"]))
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

    MIC_SILENT_AFTER = 180        # seconds of complete silence before saying the mic seems off

    def _mic_watch(self, x):
        import numpy as np
        now = time.time()
        if float(np.max(np.abs(x))) > 0.0004:      # any real sound at all (a working mic in a quiet room still hears some)
            self._heard_t = now
            if self.mic_dead:
                self.mic_dead = False
                print("🎤 Mic is hearing sound again.", flush=True)
                self._tell_mic(True)
        elif not self.mic_dead and now - self._heard_t > self.MIC_SILENT_AFTER:
            self.mic_dead = True
            print("🎤 Mic has heard nothing at all for a few minutes: probably muted (mic key / switch).", flush=True)
            self._tell_mic(False)

    def _tell_mic(self, ok):
        if self.on_mic:
            threading.Thread(target=self.on_mic, args=(ok,), daemon=True).start()

    def _levels(self, x):
        """Follow the room's background and speech loudness (feed() does this when the wake word is listening)."""
        import numpy as np
        rms = float(np.sqrt(np.mean(x * x))) + 1e-9
        self.level = max(rms, self.level * 0.9995)
        if rms < self.ambient:
            self.ambient = 0.9 * self.ambient + 0.1 * rms
        else:
            self.ambient = min(rms, self.ambient * 1.0007)

    # ---------- voice lock: whose voice is this? ----------
    def _pcm(self, x):
        import numpy as np
        gain = min(200.0, max(1.0, 0.08 / max(self.level, 1e-5)))
        return np.clip(x * gain * 32767, -32768, 32767).astype("<i2").tobytes()

    def _voice(self, x, now):
        """Follow each utterance and build its voiceprint as it's spoken (only once a voice has been learned)."""
        from . import voiceprint
        if self.model is None or not voiceprint.active():
            self._utt = None
            return
        import numpy as np
        speaking = float(np.sqrt(np.mean(x * x))) > self._speech_thr()
        u = self._utt
        try:
            if u is None:
                if not speaking:
                    return
                if self._vrec is None:
                    from vosk import KaldiRecognizer
                    self._vrec = KaldiRecognizer(self.model, RATE)
                    self._vrec.SetSpkModel(voiceprint._models(self.model)[0])
                self._vrec.Reset()
                for b in list(self.ring)[-13:-1]:            # the 0.25 s just before, so the first word isn't cut
                    self._vrec.AcceptWaveform(self._pcm(b))
                u = self._utt = {"t0": now - 0.25, "silent": 0.0, "len": 0.0, "spk": []}
            if self._vrec.AcceptWaveform(self._pcm(x)):
                self._spk(u["spk"], json.loads(self._vrec.Result()))
            u["silent"] = 0.0 if speaking else u["silent"] + BLOCK / RATE
            u["len"] += BLOCK / RATE
            if u["silent"] > 0.6 or u["len"] > 15 or self._flush:
                self._flush = False
                self._utt = None
                self._spk(u["spk"], json.loads(self._vrec.FinalResult()))
                v = self._mix(u["spk"])
                if v is not None:
                    self.voices.append((u["t0"], now, v[0], v[1]))
        except Exception as e:
            print("voice lock:", e, flush=True)
            self._utt = None

    @staticmethod
    def _spk(out, res):
        if res.get("spk") and res.get("spk_frames"):
            out.append((res["spk"], res["spk_frames"]))

    @staticmethod
    def _mix(parts):
        """Average several voiceprints (weighted by how much speech each came from) -> (unit vector, seconds)."""
        import numpy as np
        if not parts:
            return None
        tot = sum(f for _, f in parts)
        v = sum(np.asarray(p, dtype=np.float32) / (np.linalg.norm(p) + 1e-9) * f for p, f in parts)
        return v / (np.linalg.norm(v) + 1e-9), tot / 100.0

    def voice_since(self, t0, wait=1.2):
        """Voiceprint of everything said since t0 -> (unit vector, seconds) or None.
        Waits a moment if someone is still mid-sentence."""
        end = time.time() + wait
        while self._utt is not None and time.time() < end:
            if time.time() > end - wait * 0.6:
                self._flush = True                  # still going (a chime, background noise): finish it now
            time.sleep(0.03)
        self._flush = False
        parts = [(v, secs * 100) for a, b, v, secs in list(self.voices) if b >= t0]
        return self._mix(parts)

    # ---------- "July" ----------
    def _listen_word(self, x, now):
        import numpy as np
        gain = min(200.0, max(1.0, 0.08 / max(self.level, 1e-5)))      # quiet laptop mics: boost to a usable level
        pcm = np.clip(x * gain * 32767, -32768, 32767).astype("<i2").tobytes()
        self.fed += len(x)
        final = self.rec.AcceptWaveform(pcm)
        if not final:
            self._blocks = getattr(self, "_blocks", 0) + 1
            if self.hinted and self.on_level:          # live mic meter while she waits for the end of the sentence
                self.on_level(min(1.0, float(np.sqrt(np.mean(x * x))) / max(self.level * 0.6, 1e-4)))
            if self.on_hint and not self.hinted and self._blocks % 4 == 0 and now > self.cooldown:
                if "july" in json.loads(self.rec.PartialResult()).get("partial", "").split():
                    self.hinted = True                 # probably "July": react now, confirm when the sentence ends
                    try:
                        self.on_hint()
                    except Exception as e:
                        print("wake hint:", e, flush=True)
            return
        hinted, self.hinted = self.hinted, False
        res = json.loads(self.rec.Result())
        words = [w for w in res.get("result", []) if w.get("word") in ("july", "julie")]
        if DEBUG and res.get("text"):
            print(f"[voice] heard '{res.get('text')}' conf={[round(w.get('conf', 0), 2) for w in res.get('result', [])]}", flush=True)
        if words and max(w.get("conf", 0) for w in words) > 0.6 and now > self.cooldown:
            self.cooldown = now + 4
            after = self._after(words[-1].get("end", 0))
            self._fire(lambda: self.on_word(after) if getattr(self.on_word, "wants_audio", False) else self.on_word(), "voice")
        elif hinted and self.on_unhint:                # it wasn't "July" after all
            self.on_unhint()

    def _after(self, end_s):
        """Audio from just after the word "July" until now (for "July, what's the weather" in one breath)."""
        import numpy as np
        n = int(self.fed - end_s * RATE)
        if n <= RATE * 0.25 or not self.ring:
            return None
        audio = np.concatenate(list(self.ring))
        return audio[-min(n, len(audio)):]

    # ---------- recording a command (Island) ----------
    def voiced(self, audio):
        """Seconds of speech in a clip."""
        import numpy as np
        if audio is None or not len(audio):
            return 0.0
        blocks = audio[: len(audio) // BLOCK * BLOCK].reshape(-1, BLOCK)
        rms = np.sqrt((blocks * blocks).mean(axis=1))
        return float((rms > self._speech_thr()).sum() * BLOCK / RATE)

    def _speech_thr(self):
        return max(self.ambient * 3.5, self.level * 0.12, 0.0015)

    def start_capture(self, cb, wait=6.0, longest=12.0):
        """Record the next thing said; cb(audio or None) runs in a new thread when they stop talking.
        The offline recogniser listens along, so self.heard_text is ready the moment they stop."""
        rec = None
        if self.model is not None:
            try:
                from vosk import KaldiRecognizer
                if getattr(self, "_live", None) is None:
                    self._live = KaldiRecognizer(self.model, RATE)
                    from . import voiceprint
                    if voiceprint.available():       # voice lock: whose voice it is, worked out while they talk
                        self._live.SetSpkModel(voiceprint._models(self.model)[0])
                rec = self._live
                rec.Reset()
            except Exception:
                rec = None
        self.heard_text = ""
        self.heard_voice = None
        self.capture = {"cb": cb, "buf": [], "speech": 0.0, "silent": 0.0, "started": False, "wait": wait,
                        "max": longest, "rec": rec, "parts": [], "spk": []}

    def cancel_capture(self):
        self.capture = None

    def _record(self, x):
        import numpy as np
        c = self.capture
        if c is None:
            return
        c["buf"].append(x.copy())
        rms = float(np.sqrt(np.mean(x * x)))
        if c["rec"] is not None:
            gain = min(200.0, max(1.0, 0.08 / max(self.level, 1e-5)))
            if c["rec"].AcceptWaveform(np.clip(x * gain * 32767, -32768, 32767).astype("<i2").tobytes()):
                res = json.loads(c["rec"].Result())                                   # a pause mid-sentence
                c["parts"].append(res.get("text", ""))
                self._spk(c["spk"], res)
        if self.on_level:
            self.on_level(min(1.0, rms / max(self.level * 0.6, 1e-4)))
        if rms > self._speech_thr():
            c["speech"] += BLOCK / RATE
            c["silent"] = 0.0
            c["started"] = c["started"] or c["speech"] > 0.15
        else:
            c["silent"] += BLOCK / RATE
        dur = len(c["buf"]) * BLOCK / RATE
        if (c["started"] and c["silent"] > 0.7) or dur > c["max"] or (not c["started"] and dur > c["wait"]):
            self.capture = None
            audio = np.concatenate(c["buf"]) if c["started"] else None
            if c["rec"] is not None and audio is not None:
                try:
                    res = json.loads(c["rec"].FinalResult())
                    c["parts"].append(res.get("text", ""))
                    self._spk(c["spk"], res)
                    self.heard_text = " ".join(p for p in c["parts"] if p)
                    self.heard_voice = self._mix(c["spk"])
                except Exception:
                    self.heard_text = ""
            if self.on_level:
                self.on_level(0.0)
            threading.Thread(target=c["cb"], args=(audio,), daemon=True, name="command").start()

    def recent_audio(self, secs):
        """The last few seconds the mic heard (memory only), for the voice lock."""
        import numpy as np
        if not self.ring:
            return None
        a = np.concatenate(list(self.ring))
        return a[-int(secs * RATE):]

    def record_once(self, wait=8.0, longest=10.0):
        """Record the next thing said and return it (blocks). Used to learn your voice."""
        done, out = threading.Event(), {}
        def cb(audio):
            out["a"] = audio
            done.set()
        self.start_capture(cb, wait=wait, longest=longest)
        done.wait(wait + longest + 2)
        return out.get("a")

    def transcribe(self, audio):
        """Offline speech-to-text with the small Vosk model (fallback when Gemini can't be reached)."""
        import numpy as np
        if self.model is None or audio is None:
            return ""
        from vosk import KaldiRecognizer
        if getattr(self, "_free", None) is None:
            self._free, self._free_lock = KaldiRecognizer(self.model, RATE), threading.Lock()
        gain = 0.9 / max(float(np.max(np.abs(audio))), 1e-4)
        with self._free_lock:
            self._free.Reset()
            self._free.AcceptWaveform(np.clip(audio * gain * 32767, -32768, 32767).astype("<i2").tobytes())
            return json.loads(self._free.FinalResult()).get("text", "")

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
