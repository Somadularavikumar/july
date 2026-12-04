"""Voice lock: once July has learned your voice, she only answers you.

How it works (all offline, nothing leaves the laptop):
- "July, learn my voice": you read 5 short sentences. A small speaker-recognition model (Vosk spk, in
  data/models) turns each into a "voiceprint" (a list of 128 numbers that describes how a voice sounds,
  not what was said). Their average is saved in data/voiceprint.json.
- Every command is turned into a voiceprint the same way and compared with yours (cosine similarity,
  1.0 = identical). Below your personal threshold, July ignores it.
- A single word like "July" is too short to judge reliably, so the check runs on the whole command.
- Each confident match nudges your voiceprint a little, so it adapts to your mic and room over time.

"July, forget my voice" deletes it (or VOICE_LOCK=0 in .env turns the check off).
"""
import json
import threading
import time

from .config import Config

RATE = 16000
SPK_DIR = Config.DATA_DIR / "models" / "vosk-model-spk-0.4"
FILE = Config.DATA_DIR / "voiceprint.json"

SENTENCES = [
    "July, what's the weather going to be like this afternoon?",
    "Remind me to finish my assignment before nine o'clock tonight.",
    "July, play some music and turn the volume up a little.",
    "The quick brown fox jumps over the lazy dog by the river.",
    "July, open my calendar and tell me what I have tomorrow.",
]

_lock = threading.Lock()
_spk = None
_asr = None
_print = None          # {"vec": [...], "thr": float, "n": int}
_loaded = False
_saved_t = 0


def available():
    return SPK_DIR.exists()


def _models(asr=None):
    """The speaker model, plus a speech model (Vosk needs one to run the recogniser)."""
    global _spk, _asr
    from vosk import Model, SetLogLevel, SpkModel
    SetLogLevel(-1)
    if _spk is None:
        _spk = SpkModel(str(SPK_DIR))
    if asr is not None:
        _asr = asr
    if _asr is None:
        from .clap import MODEL_DIR
        _asr = Model(str(MODEL_DIR))
    return _spk, _asr


def speech_only(audio, block=320):
    """Keep just the parts of a clip where someone is talking (silence and hum make voiceprints worse)."""
    import numpy as np
    if audio is None or len(audio) < block:
        return audio
    b = audio[: len(audio) // block * block].reshape(-1, block)
    rms = np.sqrt((b * b).mean(axis=1))
    thr = max(np.percentile(rms, 20) * 2.5, rms.max() * 0.08, 1e-4)
    keep = rms > thr
    keep = keep | np.roll(keep, 1) | np.roll(keep, -1)          # keep a little either side of each word
    return b[keep].reshape(-1) if keep.any() else audio


def embed(audio, asr=None):
    """Voiceprint of a whole clip -> (unit vector, seconds of speech) or (None, 0). Takes about as long as the
    clip itself, so July normally builds voiceprints live while you talk (clap.py) and uses this for tests."""
    import numpy as np
    from vosk import KaldiRecognizer
    x = speech_only(audio)
    if x is None or len(x) < RATE * 0.3:
        return None, 0.0
    spk, model = _models(asr)
    gain = 0.9 / max(float(np.max(np.abs(x))), 1e-4)
    rec = KaldiRecognizer(model, RATE)
    rec.SetSpkModel(spk)
    rec.AcceptWaveform(np.clip(x * gain * 32767, -32768, 32767).astype("<i2").tobytes())
    res = json.loads(rec.FinalResult())
    v = np.array(res.get("spk") or [], dtype=np.float32)
    if not len(v):
        return None, 0.0
    return v / (np.linalg.norm(v) + 1e-9), len(x) / RATE


# ---------------- the saved voiceprint ----------------
def _load():
    global _print, _loaded
    if not _loaded:
        _loaded = True
        try:
            _print = json.loads(FILE.read_text())
        except Exception:
            _print = None
    return _print


def enrolled():
    return bool(_load()) and available()


def active():
    """Should July check voices right now?"""
    return Config.VOICE_LOCK and enrolled()


def forget():
    global _print
    with _lock:
        _print = None
        try:
            FILE.unlink()
        except FileNotFoundError:
            pass


def _save():
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(_print))


def learn(prints):
    """Save your voiceprint from the enrolment recordings: a list of (voiceprint, seconds). Returns a report."""
    import numpy as np
    global _print
    vecs = [np.asarray(v, dtype=np.float32) for v, secs in prints if v is not None and secs >= 0.8]
    if len(vecs) < 3:
        return {"ok": False, "why": "I couldn't hear enough of your voice. Let's try again somewhere a bit quieter."}
    V = np.stack([v / np.linalg.norm(v) for v in vecs])
    mean = V.mean(axis=0)
    mean /= np.linalg.norm(mean)
    # how alike your recordings are to each other = how steady your voice sounds on this mic
    loo = []
    for i in range(len(V)):
        m = np.delete(V, i, axis=0).mean(axis=0)
        loo.append(float(V[i] @ (m / np.linalg.norm(m))))
    # real commands sound less steady than read-out sentences (tested: owner 0.54-0.64, another voice 0.33)
    thr = float(min(0.55, max(0.42, np.mean(loo) - 0.32)))
    with _lock:
        _print = {"vec": [round(float(a), 5) for a in mean], "thr": round(thr, 3), "n": len(vecs),
                  "consistency": round(float(np.mean(loo)), 3), "made": time.strftime("%Y-%m-%d %H:%M")}
        _save()
    return {"ok": True, "clips": len(vecs), "thr": thr, "consistency": float(np.mean(loo))}


def judge(voice, adapt=True):
    """voice = (voiceprint, seconds of speech) or None. -> (True you / False someone else / None can't tell, score).
    Very short commands ("stop") are judged a bit more gently; confident matches slowly adapt your voiceprint."""
    import numpy as np
    global _saved_t
    p = _load()
    if not (Config.VOICE_LOCK and p and available()):
        return None, 0.0
    if voice is None or voice[0] is None:
        return None, 0.0
    v, secs = np.asarray(voice[0], dtype=np.float32), voice[1]
    v = v / (np.linalg.norm(v) + 1e-9)
    ref = np.array(p["vec"], dtype=np.float32)
    score = float(v @ ref)
    if secs < 1.0:
        # under a second of speech ("Hey July", "stop") can't be told apart reliably (measured: the owner's own
        # short phrases scored 0.13-0.40, same as strangers), so don't guess: let it through, judge the real command
        print(f"[voice lock] score={score:.2f} speech={secs:.1f}s -> too short to judge, allowed", flush=True)
        return None, score
    need = p["thr"] - (0.05 if secs < 2.5 else 0.02)     # everyday commands are short and casual: a little gentler
    ok = score >= need
    print(f"[voice lock] score={score:.2f} need={need:.2f} speech={secs:.1f}s -> {'you' if ok else 'NOT you'}", flush=True)
    if adapt and ok and score >= p["thr"] + 0.06 and secs >= 1.5:
        with _lock:
            new = ref * 0.97 + v * 0.03
            p["vec"] = [round(float(a), 5) for a in new / np.linalg.norm(new)]
            if time.time() - _saved_t > 60:
                _saved_t = time.time()
                _save()
    return ok, score


def check(audio, asr=None):
    """Is this clip your voice? (for tests: decodes the whole clip first)"""
    if not active():
        return None, 0.0
    v = embed(audio, asr)
    return judge(v if v[0] is not None else None, adapt=False)
