"""July's desktop Island: a little black pill with eyes at the top of the screen (the "Twin Islands" design).

- Say "July" (or clap) and it drops down, listens, answers out loud with Emma's voice, then tucks away.
- Timers bud off as a baby Island on the right that counts down and squishes back in.
- Music July plays becomes a baby on the left; click it and they swap: it grows into a player (⏮ ⏯ ⏭).
- Reminders/notifications drip out of it as a bubble; click to slurp it back.
- "Open dashboard" opens the full July HUD. The dashboard stays closed until you ask for it.

Drawn with Pillow into a per-pixel-alpha (layered) Windows window, so the edges are smooth, clicks on empty
space go straight through to your desktop, and it never steals focus. Windows only.
"""
import ctypes
import io
import math
import os
import queue
import random
import re
import tempfile
import threading
import time
import wave
from ctypes import wintypes as wt
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from .config import Config

current = None          # the running Companion (web.notify uses it)

# ============================================================== Win32 plumbing
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32")
kernel32 = ctypes.WinDLL("kernel32")
winmm = ctypes.WinDLL("winmm")
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON), ("hCursor", wt.HANDLE),
                ("hbrBackground", wt.HBRUSH), ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR), ("hIconSm", wt.HICON)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte), ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wt.ATOM
user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
user32.CreateWindowExW.restype = wt.HWND
user32.UpdateLayeredWindow.argtypes = [wt.HWND, wt.HDC, ctypes.POINTER(wt.POINT), ctypes.POINTER(wt.SIZE), wt.HDC,
                                       ctypes.POINTER(wt.POINT), wt.COLORREF, ctypes.POINTER(BLENDFUNCTION), wt.DWORD]
user32.PeekMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
user32.LoadCursorW.argtypes = [wt.HINSTANCE, ctypes.c_void_p]
user32.LoadCursorW.restype = wt.HANDLE
user32.GetDC.argtypes = [wt.HWND]
user32.GetDC.restype = wt.HDC
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
kernel32.GetModuleHandleW.restype = wt.HMODULE
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateDIBSection.argtypes = [wt.HDC, ctypes.POINTER(BITMAPINFOHEADER), wt.UINT, ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]
gdi32.CreateDIBSection.restype = wt.HBITMAP
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.SelectObject.restype = wt.HGDIOBJ
winmm.mciSendStringW.argtypes = [wt.LPCWSTR, wt.LPWSTR, wt.UINT, wt.HANDLE]


def media_key(name):
    vk = {"play": 0xB3, "next": 0xB0, "prev": 0xB1}[name]
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, 2, 0)


# ============================================================== look
AMBER, GREEN, PINK, BLUE, GOLD, RED = (255, 173, 64), (61, 255, 168), (255, 95, 210), (90, 184, 255), (255, 211, 77), (255, 107, 107)
LAVENDER = (199, 210, 254)              # sleeping mode: closed eyes and floating z's
LW, LH = 760, 330                       # window size in logical pixels; the Island hangs from the top centre
CX = LW / 2
FONTS = Path(r"C:\Windows\Fonts")


def _font(names, size):
    for n in names:
        try:
            return ImageFont.truetype(str(FONTS / n), size)
        except OSError:
            continue
    return ImageFont.load_default()


def ease(x):
    return max(0.0, min(1.0, x))


class Blob:
    """A gooey shape with spring physics (position and size bounce into place)."""

    def __init__(self, kind, x, y, w, h, k=170, d=16, color=AMBER):
        self.kind, self.x, self.y, self.w, self.h = kind, x, y, w, h
        self.tx, self.ty, self.tw, self.th = x, y, w, h
        self.vx = self.vy = self.vw = self.vh = 0.0
        self.k, self.d, self.color = k, d, color
        self.blink, self.nb, self.mood = 0.0, random.uniform(1, 4), ""
        self.ex = self.ey = None          # where the eyes sit (smoothed)

    def set(self, x=None, y=None, w=None, h=None):
        self.tx = self.tx if x is None else x
        self.ty = self.ty if y is None else y
        self.tw = self.tw if w is None else w
        self.th = self.th if h is None else h

    def squish(self, f=1.0):
        self.vw += 320 * f
        self.vh -= 160 * f

    def step(self, dt):
        for _ in range(max(1, int(dt / 0.012) + 1)):
            h = dt / max(1, int(dt / 0.012) + 1)
            self.vx += ((self.tx - self.x) * self.k - self.vx * self.d) * h
            self.vy += ((self.ty - self.y) * self.k - self.vy * self.d) * h
            self.vw += ((self.tw - self.w) * 200 - self.vw * 18) * h
            self.vh += ((self.th - self.h) * 200 - self.vh * 18) * h
            self.x += self.vx * h
            self.y += self.vy * h
            self.w = max(0.0, self.w + self.vw * h)
            self.h = max(0.0, self.h + self.vh * h)

    def moving(self):
        return max(abs(self.vx), abs(self.vy), abs(self.vw), abs(self.vh)) > 2 or \
            max(abs(self.tx - self.x), abs(self.ty - self.y), abs(self.tw - self.w), abs(self.th - self.h)) > .5

    def box(self):
        return self.x - self.w / 2, self.y - self.h / 2, self.x + self.w / 2, self.y + self.h / 2

    def hit(self, x, y):
        l, t, r, b = self.box()
        return l <= x <= r and t <= y <= b


# ============================================================== the Island window
class Island:
    def __init__(self, on_main_click=None, on_timer_done=None, on_sleep_click=None):
        self.q = queue.Queue()
        self.on_main_click, self.on_timer_done = on_main_click, on_timer_done
        self.on_sleep_click = on_sleep_click
        self.main = Blob("main", CX, -30, 44, 20)
        self.state, self.state_t = "hidden", time.time()
        self.txt, self.txt_t, self.placeholder = "", 0.0, ""
        self.title, self.body, self.body_t, self.color = "", "", 0.0, AMBER
        self.card_h = 140
        self.timer = None        # {"b": Blob, "end": t, "merge": t|None}
        self.music = None        # {"b": Blob, "title": str, "big": bool, "merge": t|None}
        self.drip = None         # {"b": Blob, "text", "phase", "t"}
        self.drip_q = []
        self.pops = []
        self.level = 0.0
        self.talking = False
        self.dash = False
        self.hide_at = None
        self.shown = False
        self.mouse = (CX, 200)
        self.last_mouse = None
        self.ready = threading.Event()

    # ---------- thread-safe API (called from other threads) ----------
    def call(self, fn, *a):
        self.q.put((fn, a))

    def wake(self, placeholder="Listening…"):
        self.call(self._set_state, "listen", "", placeholder)

    def peek(self):
        self.call(self._peek)

    def unpeek(self):
        self.call(self._unpeek)

    def heard(self, text):
        self.call(self._heard, text)

    def think(self):
        self.call(self._set_state, "think")

    def answer(self, title, body, color=AMBER, mood=""):
        self.call(self._answer, title, body, color, mood)

    def idle(self):
        self.call(self._set_state, "idle")

    def hide(self):
        self.call(self._set_state, "hidden")

    def sleep(self):
        """The Sleepy Blob: a small pill with closed eyes and z's drifting off it, until she wakes up."""
        self.call(self._set_state, "sleep")

    def start_timer(self, seconds):
        self.call(self._timer, seconds)

    def start_music(self, title):
        self.call(self._music, title)

    def stop_timer(self):
        self.call(self._timer_off)

    def _timer_off(self):
        if self.timer and not self.timer["merge"]:
            self.timer["merge"] = time.time()          # folds back into July without the "done" alarm

    def stop_music(self):
        self.call(self._music_off)

    def add_drip(self, text, color=BLUE):
        self.call(self.drip_q.append, (text, color))

    def set_dashboard(self, is_open):
        self.call(setattr, self, "dash", is_open)

    def set_level(self, v):
        self.level = v

    # ---------- state changes (island thread) ----------
    def _set_state(self, s, txt=None, placeholder=None):
        if s in ("listen", "card") and self.music and self.music["big"]:
            self.music["big"] = False
        prev, self.state, self.state_t = self.state, s, time.time()
        if s == "sleep":
            self.main.mood = "sleep"
        elif prev == "sleep" and self.main.mood == "sleep":
            self.main.mood = ""
        if txt is not None:
            self.txt, self.txt_t = txt, time.time()
        if placeholder is not None:
            self.placeholder = placeholder
        if s == "listen" and prev in ("hidden", "idle"):
            self.main.squish(.6)
        if s == "idle":
            self.main.squish(-.5)
            self.hide_at = time.time() + 8
            self.main.mood = "happy" if prev == "card" else self.main.mood
            self._mood_until = time.time() + .9
        else:
            self.hide_at = None

    def _peek(self):
        if self.state in ("hidden", "idle"):
            self.peek_prev = self.state
            self._set_state("listen", "", "Listening…")

    def _unpeek(self):
        prev = getattr(self, "peek_prev", None)
        if self.state == "listen" and not self.txt and prev:
            self._set_state(prev)
        self.peek_prev = None

    def _heard(self, text):
        self.txt, self.txt_t = text, time.time()

    def _answer(self, title, body, color, mood):
        self.title, self.body, self.body_t, self.color = title, body, time.time(), color
        lines = self._wrap(body, self.f_body, 378)
        self.card_h = 72 + 21 * min(len(lines), 4) + 6
        self._set_state("card")
        self.main.squish(.8)
        self.main.mood = mood
        self._mood_until = time.time() + 99 if mood else 0

    def _timer(self, seconds):
        if self.timer:
            self.timer["end"] = time.time() + seconds
            return
        self._ensure_visible()
        b = Blob("timer", self.main.x + 30, 24, 26, 26, k=110, d=12, color=GREEN)
        self.timer = {"b": b, "end": time.time() + seconds, "merge": None}
        self.main.squish(-.4)

    def _music(self, title):
        self._ensure_visible()
        if self.music:
            self.music["title"] = title
            return
        b = Blob("music", self.main.x - 30, 24, 26, 26, k=110, d=12, color=PINK)
        self.music = {"b": b, "title": title, "big": False, "merge": None}
        self.main.squish(-.4)

    def _music_off(self):
        if self.music and not self.music["merge"]:
            self.music["big"] = False
            self.music["merge"] = time.time()

    def _ensure_visible(self):
        if self.state == "hidden":
            self._set_state("idle")

    def _pop(self, x, y, glyph, color):
        self.pops.append([x, y, time.time(), glyph, color])

    # ---------- clicks ----------
    def _click(self, px, py):
        x, y = px / self.s, py / self.s
        if self.drip and self.drip["b"].hit(x, y):
            if self.drip["phase"] == "drop":
                self.drip["phase"], self.drip["t"] = "up", time.time()
            return
        if self.music and self.music["b"].hit(x, y) and not self.music["merge"]:
            m, b = self.music, self.music["b"]
            if m["big"]:
                rel = x - (b.x + b.w / 2)
                if rel > -100:
                    key = "prev" if rel < -66 else "play" if rel < -34 else "next"
                    media_key(key)
                    b.squish(.4)
                    self._pop(x, b.y - b.h / 2, {"prev": "⏮", "play": "⏯", "next": "⏭"}[key], PINK)
                    return
                m["big"] = False
            elif self.state in ("idle", "hidden"):
                m["big"] = True
            return
        if self.timer and self.timer["b"].hit(x, y):
            self.timer["b"].squish(.6)
            return
        if self.main.hit(x, y):
            if self.state == "sleep":
                if self.on_sleep_click:                  # poke the Sleepy Blob to wake her up
                    self.main.squish(.6)
                    threading.Thread(target=self.on_sleep_click, daemon=True).start()
                return
            if self.state == "card":
                self._set_state("idle")
            elif self.state in ("idle", "hidden") and self.on_main_click:
                if self.music and self.music["big"]:
                    self.music["big"] = False
                    return
                threading.Thread(target=self.on_main_click, daemon=True).start()

    # ---------- layout: where everything should be ----------
    def _layout(self, now):
        m = self.main
        busy = bool(self.timer or self.music or self.drip or self.drip_q)
        if self.state == "hidden" and busy:
            self._set_state("idle")
        if self.state == "idle" and not busy and self.hide_at and now > self.hide_at:
            self._set_state("hidden")
        if self.state == "idle" and busy:
            self.hide_at = None
        expanded = self.state in ("listen", "think", "card")
        big = bool(self.music and self.music["big"] and not expanded)
        if self.state == "hidden":
            m.set(CX, -30, 44, 20)
        elif big:
            m.set(CX + 166, 24, 64, 32)
        else:
            w, h = {"idle": (118, 32), "sleep": (78, 26), "listen": (420, 48), "think": (420, 48),
                    "card": (420, self.card_h)}[self.state]
            m.set(CX, 8 + h / 2, w, h)
        half = max(m.tw / 2, 59) if not big else 0
        if self.timer:
            b, t = self.timer["b"], self.timer
            if t["merge"]:
                b.k = 90
                b.set(m.x, m.y, 24, 22)
                if now - t["merge"] > .65:
                    self.timer = None
                    m.squish(1)
                    m.mood, self._mood_until = "star", now + 1.4
                    self._pop(m.x, m.y + 10, "⏰", GREEN)
            else:
                x = (CX + 166 + 32 + 12 + 52) if big else CX + half + 12 + 52
                b.set(x, 24, 104, 32)
                if t["end"] <= now:
                    t["merge"] = now
                    if self.on_timer_done:
                        threading.Thread(target=self.on_timer_done, daemon=True).start()
        if self.music:
            mu, b = self.music, self.music["b"]
            if mu["merge"]:
                b.k = 90
                b.set(m.x, m.y, 24, 22)
                if now - mu["merge"] > .65:
                    self.music = None
                    m.squish(1)
            elif mu["big"] and not expanded:
                b.set(CX - 34, 38, 300, 60)
            else:
                mu["big"] = False
                b.set(CX - half - 12 - 32, 24, 64, 32)
        # notification drips
        if not self.drip and self.drip_q and self.state != "hidden":
            text, color = self.drip_q.pop(0)
            b = Blob("drip", m.x, m.y + 6, 26, 24, k=30, d=8, color=color)
            b.set(m.x, m.y + m.h / 2 + 16, 24, 26)
            self.drip = {"b": b, "text": text, "phase": "stretch", "t": now}
            m.squish(-.5)
            m.mood, self._mood_until = "wide", now + .8
        if self.drip:
            d, b = self.drip, self.drip["b"]
            age = now - d["t"]
            if d["phase"] == "stretch" and age > .9:
                d["phase"], d["t"], b.k, b.d = "drop", now, 140, 11
            if d["phase"] == "drop":
                tw = min(620, self.f_drip.getlength(d["text"]) / self.s + 74)
                b.set(m.x, 8 + m.th + 34, tw, 40)
                if age > 7:
                    d["phase"], d["t"] = "up", now
            if d["phase"] == "up":
                b.k, b.d = 80, 11
                b.set(m.x, m.y + m.h / 2 + 10, 30, 30)
                if age > .35:
                    d["phase"], d["t"] = "merge", now
            if d["phase"] == "merge":
                b.k = 90
                b.set(m.x, m.y, 24, 22)
                if age > .65:
                    self.drip = None
                    m.squish(1)
                    m.mood, self._mood_until = "happy", now + 1
                    self._pop(m.x, m.y + m.h / 2, "♥", PINK)
        if m.mood and now > getattr(self, "_mood_until", 0) and self.state not in ("card", "sleep"):
            m.mood = ""

    def blobs(self):
        out = [self.main]
        for part in (self.timer, self.music, self.drip):
            if part:
                out.append(part["b"])
        return out

    # ---------- drawing ----------
    def _setup_fonts(self):
        s = self.s
        self.f_txt = _font(["segoeui.ttf"], int(13.5 * s))
        self.f_body = _font(["segoeui.ttf"], int(15.5 * s))
        self.f_title = _font(["consolab.ttf", "consola.ttf"], int(11 * s))
        self.f_mono = _font(["consolab.ttf", "consola.ttf"], int(13 * s))
        self.f_drip = _font(["segoeui.ttf"], int(12.5 * s))
        self.f_sym = _font(["seguisym.ttf"], int(13 * s))
        self.f_symbig = _font(["seguisym.ttf"], int(16 * s))
        self.f_song = _font(["seguisb.ttf", "segoeui.ttf"], int(13 * s))
        self.f_small = _font(["segoeui.ttf"], int(11 * s))
        self.f_z = {n: _font(["seguisb.ttf", "segoeui.ttf"], int(n * s)) for n in range(9, 17)}
        lut = [0 if v < 96 else 255 if v > 124 else int((v - 96) * 255 / 28) for v in range(256)]
        self.lut = lut
        self.shadow_lut = [int(v * .38) for v in range(256)]
        self.glow_lut = [int(v * .9) for v in range(256)]
        self.rim_r = [7 + v * 26 // 255 for v in range(256)]          # body colour + faint rim light
        self.rim_b = [10 + v * 26 // 255 for v in range(256)]
        art = Image.new("RGB", (2, 2))
        art.putdata([(255, 95, 210), (160, 100, 255), (200, 80, 230), (122, 92, 255)])
        self.art = art.resize((int(38 * s), int(38 * s)), Image.BILINEAR)
        am = Image.new("L", self.art.size, 0)
        ImageDraw.Draw(am).rounded_rectangle([0, 0, am.size[0] - 1, am.size[1] - 1], radius=int(8 * s), fill=255)
        self.art_mask = am

    def _wrap(self, text, font, width):
        words, lines, cur = text.split(), [], ""
        for w in words:
            t = (cur + " " + w).strip()
            if font.getlength(t) / self.s <= width:
                cur = t
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        return lines

    def _eye(self, d, g, x, y, small, mood, color, blink, alpha):
        s = self.s
        w, h = (6, 9) if small else (8, 12)
        c = color + (int(255 * alpha),)
        if mood in ("love", "star", "dizzy"):
            ch, col = {"love": ("♥", (255, 95, 162)), "star": ("★", GOLD), "dizzy": ("✕", color)}[mood]
            for dd in (d, g):
                dd.text((x * s, y * s), ch, font=self.f_sym, fill=col + (int(255 * alpha),), anchor="mm")
            return
        if mood == "happy":
            for dd in (d, g):
                dd.arc([(x - 5) * s, (y - 3) * s, (x + 5) * s, (y + 7) * s], 195, 345, fill=c, width=max(2, int(2.5 * s)))
            return
        if mood == "sleep":                              # closed eyes: a soft downward curve
            for dd in (d, g):
                dd.arc([(x - 5) * s, (y - 6) * s, (x + 5) * s, (y + 3) * s], 15, 165, fill=c, width=max(2, int(2.2 * s)))
            return
        if mood == "wide":
            w, h = w + 2, h + 3
        h = max(1.2, h * blink)
        box = [(x - w / 2) * s, (y - h / 2) * s, (x + w / 2) * s, (y + h / 2) * s]
        for dd in (d, g):
            dd.rounded_rectangle(box, radius=min(w, h) / 2 * s, fill=c)

    def _eyes(self, d, g, b, cx, cy, small, now, color=None, alpha=1.0, hop=False):
        b.nb -= self.dt
        if b.nb < 0:
            b.blink, b.nb = .13, random.uniform(2, 6)
        b.blink = max(0.0, b.blink - self.dt)
        if b.ex is None:
            b.ex, b.ey = cx, cy
        k = 1 - math.exp(-self.dt * 14)
        b.ex += (cx - b.ex) * k
        b.ey += (cy - b.ey) * k
        mx, my = self.mouse
        lx = max(-1, min(1, (mx - b.ex) / 220)) * 2.6
        ly = max(-1, min(1, (my - b.ey) / 200)) * 2
        if b.mood == "sleep":                            # asleep: eyes don't follow the mouse
            lx = ly = 0
        gap = 6 if small else 9
        bl = .12 if b.blink > 0 and not b.mood else 1
        for i, sd in enumerate((-1, 1)):
            off = -abs(math.sin(now * 7 + i * 1.6)) * 4 if hop else 0
            self._eye(d, g, b.ex + sd * gap + lx, b.ey + ly + off, small, b.mood, color or b.color, bl, alpha)

    def _render(self, now):
        """Draw one frame. Only the area around the blobs is drawn (the rest of the window stays empty and
        click-through), and the blurry goo is worked out at half resolution: ~10x faster than drawing it all."""
        s, W, H = self.s, self.Wp, self.Hp
        bl = [b for b in self.blobs() if b.w > 1 and b.h > 1]
        if not bl and not self.pops:
            return None
        pad = 26
        boxes = [b.box() for b in bl] + [(p[0] - 14, p[1] - 50, p[0] + 14, p[1] + 14) for p in self.pops]
        zzz = self.state == "sleep" and self.main.w > 40
        if zzz:                                    # room for the z's drifting off to the right
            m = self.main
            boxes.append((m.x + m.w / 2, max(0, m.y - 20), m.x + m.w / 2 + 48, m.y + 16))
        X0 = max(0, int((min(b[0] for b in boxes) - pad) * s) // 4 * 4)
        X1 = min(W, int((max(b[2] for b in boxes) + pad) * s) + 1)
        Y1 = min(H, int((max(b[3] for b in boxes) + pad) * s) + 1)
        Y0 = 0
        w, h = X1 - X0, Y1 - Y0
        if w < 8 or h < 8:
            return None
        f = .5                                     # goo resolution
        sw, sh_ = max(1, int(w * f + 1)), max(1, int(h * f + 1))
        goo = Image.new("L", (sw, sh_), 0)
        gd = ImageDraw.Draw(goo)
        for b in bl:
            l, t, r, bt = b.box()
            gd.rounded_rectangle([(l * s - X0) * f, (t * s - Y0) * f, (r * s - X0) * f, (bt * s - Y0) * f],
                                 radius=min(b.h, b.w) / 2 * s * f, fill=255)
        small = goo.filter(ImageFilter.GaussianBlur(6 * s * f))
        full = (int(sw / f), int(sh_ / f))         # >= (w, h)
        mask = small.resize(full, Image.BILINEAR).crop((0, 0, w, h)).point(self.lut)
        hard = small.point(self.lut)
        shadow_s = hard.filter(ImageFilter.GaussianBlur(5 * s * f)).point(self.shadow_lut)
        shadow = Image.new("L", (w, h), 0)
        shadow.paste(shadow_s.resize(full, Image.BILINEAR), (0, max(1, int(3 * s))))
        rim = ImageChops.subtract(hard, hard.filter(ImageFilter.MinFilter(3))).resize(full, Image.BILINEAR).crop((0, 0, w, h))
        red = rim.point(self.rim_r)
        frame = Image.merge("RGBA", (red, red, rim.point(self.rim_b), ImageChops.lighter(mask, shadow)))

        content = self._content = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d, g = ImageDraw.Draw(content), ImageDraw.Draw(glow)
        self._draw_main(d, g, now)
        if self.timer:
            b = self.timer["b"]
            self._eyes(d, g, b, b.x - b.w / 2 + 24 if b.w > 72 else b.x, b.y, True, now, GREEN)
            if b.w > 72:
                left = max(0, self.timer["end"] - now)
                d.text(((b.x + b.w / 2 - 12) * s, b.y * s), f"{int(left // 60)}:{int(left % 60):02d}", font=self.f_mono,
                       fill=GREEN + (255,), anchor="rm")
        if self.music:
            self._draw_music(d, g, now)
        if self.drip:
            b, dr = self.drip["b"], self.drip
            self._eyes(d, g, b, b.x - b.w / 2 + 22 if b.w > 60 else b.x, b.y, True, now, dr["b"].color)
            if b.w > 90 and dr["phase"] == "drop":
                a = int(255 * ease((b.w - 90) / 120))
                text = dr["text"]
                maxw = (b.w - 52) * s
                while text and self.f_drip.getlength(text) > maxw:
                    text = text[:-2] + "…"
                d.text(((b.x - b.w / 2 + 40) * s, b.y * s), text, font=self.f_drip, fill=(255, 255, 255, a), anchor="lm")

        # compositing in C (Pillow), only inside the crop box
        box = (X0, Y0, X1, Y1)
        gb = glow.getbbox()
        if gb:                                     # blur only the small area around the eyes
            gp = int(10 * s)
            gb = (max(X0, gb[0] - gp), max(Y0, gb[1] - gp), min(X1, gb[2] + gp), min(Y1, gb[3] + gp))
            if gb[2] > gb[0] and gb[3] > gb[1]:
                gl = glow.crop(gb).filter(ImageFilter.GaussianBlur(3.5 * s))
                gx, gy = gb[0] - X0, gb[1] - Y0
                gl.putalpha(ImageChops.multiply(gl.getchannel("A"),
                                                mask.crop((gx, gy, gx + gl.width, gy + gl.height)).point(self.glow_lut)))
                frame.alpha_composite(gl, (gx, gy))
        ct = content.crop(box)
        ct.putalpha(ImageChops.multiply(ct.getchannel("A"), mask))
        frame = Image.alpha_composite(frame, ct)
        if self.pops:
            pl = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            pd = ImageDraw.Draw(pl)
            keep = []
            for p in self.pops:
                age = now - p[2]
                if age < 1.1:
                    keep.append(p)
                    pd.text((p[0] * s - X0, (p[1] - age * 30) * s - Y0), p[3], font=self.f_symbig,
                            fill=p[4] + (int(255 * (1 - age / 1.1)),), anchor="mm")
            self.pops = keep
            frame = Image.alpha_composite(frame, pl)
        if zzz:                                    # three z's drifting up and away, growing and fading
            zl = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            zd = ImageDraw.Draw(zl)
            m = self.main
            for i in range(3):
                ph = (now / 2.6 + i / 3) % 1
                x = m.x + m.w / 2 + 2 + ph * 34
                y = m.y + 2 - ph * 12
                a = int(235 * math.sin(math.pi * ph))
                zd.text((x * s - X0, y * s - Y0), "z", font=self.f_z[9 + int(ph * 7)], fill=LAVENDER + (a,), anchor="mm")
            frame = Image.alpha_composite(frame, zl)
        r, g_, b_, a = frame.convert("RGBa").split()          # premultiplied, as UpdateLayeredWindow wants
        return X0, Y0, w, h, Image.merge("RGBA", (b_, g_, r, a)).tobytes()

    def _draw_main(self, d, g, now):
        s, m = self.s, self.main
        if m.w < 2:
            return
        l, t = m.x - m.w / 2, m.y - m.h / 2
        e = ease((m.w - 118) / (420 - 118))
        ex = m.x + (l + 34 - m.x) * e
        ey = m.y + (t + 24 - m.y) * e
        eye = self.color if self.state == "card" else LAVENDER if self.state == "sleep" else AMBER
        self._eyes(d, g, m, ex, ey, False, now, eye, hop=self.state == "think")
        if e < .3:
            return
        ta = int(255 * ease((e - .3) / .5))
        right = m.x + m.w / 2
        listening = self.state == "listen"
        maxw = (right - 20 - (130 if listening else 0) - (l + 62)) * s
        shown = self.txt[: int((now - self.txt_t) / .028) + 1] if self.txt else ""
        if shown:
            text, col = shown, (255, 255, 255, ta) if self.state != "card" else (138, 147, 166, ta)
            while text and self.f_txt.getlength(text) > maxw:
                text = "…" + text[2:]
        else:
            text, col = self.placeholder, (138, 147, 166, ta)
        d.text(((l + 62) * s, (t + 24) * s), text, font=self.f_txt, fill=col, anchor="lm")
        if listening:
            lv = self.level
            for i in range(16):
                hh = 3 + lv * 29 * abs(math.sin(now * 9 + i * .7) * math.cos(now * 4.1 + i * 1.3)) + 2 * abs(math.sin(now * 2 + i))
                x = right - 122 + i * 6.6
                d.rounded_rectangle([x * s, (t + 24 - hh / 2) * s, (x + 3.2) * s, (t + 24 + hh / 2) * s], radius=1.6 * s,
                                    fill=AMBER + (int(ta * (.45 + .55 * min(1, lv + .15))),))
        if self.state == "card" and m.h > 80:
            # fade in as the card opens (relative to this card's height, so one-line answers end up fully bright)
            ca = int(255 * ease((now - self.state_t - .15) / .3) * ease((m.h - 80) / max(10.0, min(40.0, self.card_h - 82))))
            x = (l + 20) * s
            for ch in self.title:            # letter-spaced title
                d.text((x, (t + 58) * s), ch, font=self.f_title, fill=self.color + (ca,), anchor="lm")
                x += self.f_title.getlength(ch) + 2.2 * s
            shown = self.body[: int((now - self.body_t) / .015) + 1]
            for i, line in enumerate(self._wrap(shown, self.f_body, 378)[:4]):
                d.text(((l + 20) * s, (t + 82 + i * 21) * s), line, font=self.f_body, fill=(255, 255, 255, ca), anchor="lm")

    def _draw_music(self, d, g, now):
        s, mu = self.s, self.music
        b = mu["b"]
        if b.w < 4:
            return
        l = b.x - b.w / 2
        if b.w < 120:                                          # small: dancing equalizer
            for i in range(4):
                hh = 3 + 11 * abs(math.sin(now * 6.5 + i * 1.7))
                x = b.x - 9 + i * 5
                d.rounded_rectangle([x * s, (b.y + 7 - hh) * s, (x + 3) * s, (b.y + 7) * s], radius=1.2 * s, fill=PINK + (255,))
            return
        a = int(255 * ease((b.w - 160) / 120))
        if a <= 0:
            return
        art = self.art.copy().convert("RGBA")
        art.putalpha(self.art_mask.point(lambda v: v * a // 255))
        self._content.alpha_composite(art, (int((l + 14) * s), int((b.y - 19) * s)))
        title = mu["title"]
        while title and self.f_song.getlength(title) > 130 * s:
            title = title[:-2] + "…"
        d.text(((l + 62) * s, (b.y - 8) * s), title, font=self.f_song, fill=(255, 255, 255, a), anchor="lm")
        d.text(((l + 62) * s, (b.y + 10) * s), "Now playing", font=self.f_small, fill=(138, 147, 166, a), anchor="lm")
        for i, ch in enumerate("⏮⏯⏭"):
            d.text(((b.x + b.w / 2 - 82 + i * 32) * s, b.y * s), ch, font=self.f_symbig, fill=(255, 143, 224, a), anchor="mm")

    # ---------- window + loop ----------
    def run(self):
        try:
            user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            pass
        hinst = kernel32.GetModuleHandleW(None)
        self._proc = WNDPROC(self._wndproc)
        wc = WNDCLASSEXW(cbSize=ctypes.sizeof(WNDCLASSEXW), lpfnWndProc=self._proc, hInstance=hinst,
                         hCursor=user32.LoadCursorW(None, ctypes.c_void_p(32649)), lpszClassName="JulyIsland")
        user32.RegisterClassExW(ctypes.byref(wc))
        ex = 0x80000 | 0x8 | 0x80 | 0x8000000        # LAYERED | TOPMOST | TOOLWINDOW | NOACTIVATE
        self.hwnd = user32.CreateWindowExW(ex, "JulyIsland", "July Island", 0x80000000, 0, 0, 10, 10, None, None, hinst, None)
        try:
            dpi = user32.GetDpiForWindow(self.hwnd) or 96
        except Exception:
            dpi = 96
        self.s = dpi / 96
        self.Wp, self.Hp = int(LW * self.s), int(LH * self.s)
        sw = user32.GetSystemMetrics(0)
        self.pos = wt.POINT(int((sw - self.Wp) / 2), 0)
        self._setup_fonts()
        screen = user32.GetDC(None)
        self.mdc = gdi32.CreateCompatibleDC(screen)
        bmi = BITMAPINFOHEADER(biSize=40, biWidth=self.Wp, biHeight=-self.Hp, biPlanes=1, biBitCount=32, biCompression=0)
        self.bits = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(self.mdc, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
        gdi32.SelectObject(self.mdc, hbmp)
        self.dib = np.ctypeslib.as_array((ctypes.c_uint8 * (self.Wp * self.Hp * 4)).from_address(self.bits.value)) \
            .reshape(self.Hp, self.Wp, 4)
        self.off = (0, 0)
        self.screen = screen
        self.ready.set()
        msg = wt.MSG()
        last = time.time()
        top_t = 0
        while True:
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            while not self.q.empty():
                fn, a = self.q.get_nowait()
                try:
                    fn(*a)
                except Exception as e:
                    print("island:", e, flush=True)
            now = time.time()
            self.dt = min(.05, now - last)
            last = now
            try:
                self._tick(now)
            except Exception as e:
                print("island draw:", e, flush=True)
                time.sleep(.5)
            if self.shown and now - top_t > 2:      # stay above other always-on-top windows
                top_t = now
                user32.SetWindowPos(self.hwnd, wt.HWND(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10)
            busy = self.shown and (self.state in ("listen", "think") or any(b.moving() for b in self.blobs())
                                   or self.pops or self.music or self.mouse != self.last_mouse
                                   or (self.state == "card" and now - self.body_t < 4))
            if self.state == "sleep":                # asleep: a calm 15 fps is plenty for drifting z's
                busy = self.shown and any(b.moving() for b in self.blobs())
            self.last_mouse = self.mouse
            frame = 1 / 60 if busy else 1 / 15 if self.shown else .05
            time.sleep(max(.002, frame - (time.time() - now)))      # steady frame rate, whatever the draw took

    def _tick(self, now):
        self._layout(now)
        for b in self.blobs():
            b.step(self.dt)
        need = not self.dash and (self.state != "hidden" or self.main.y > -14 or len(self.blobs()) > 1)
        if need and not self.shown:
            user32.ShowWindow(self.hwnd, 4)          # SW_SHOWNOACTIVATE
            self.shown = True
        elif not need and self.shown:
            user32.ShowWindow(self.hwnd, 0)
            self.shown = False
        if not self.shown:
            return
        pt = wt.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        self.mouse = ((pt.x - self.pos.x) / self.s, (pt.y - self.pos.y) / self.s)
        frame = self._render(now)
        if frame is None:
            return
        x0, y0, w, h, data = frame
        self.dib[:h, :w] = np.frombuffer(data, np.uint8).reshape(h, w, 4)
        # the window shrinks to just the drawn area, so the rest of the screen stays clickable
        pos, size, src = wt.POINT(self.pos.x + x0, self.pos.y + y0), wt.SIZE(w, h), wt.POINT(0, 0)
        blend = BLENDFUNCTION(0, 0, 255, 1)
        user32.UpdateLayeredWindow(self.hwnd, self.screen, ctypes.byref(pos), ctypes.byref(size), self.mdc,
                                   ctypes.byref(src), 0, ctypes.byref(blend), 2)
        self.off = (x0, y0)

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == 0x21:                              # WM_MOUSEACTIVATE -> don't steal focus
            return 3
        if msg == 0x201:                             # WM_LBUTTONDOWN
            x, y = ctypes.c_short(lparam & 0xFFFF).value, ctypes.c_short((lparam >> 16) & 0xFFFF).value
            try:
                self._click(x + self.off[0], y + self.off[1])
            except Exception as e:
                print("island click:", e, flush=True)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


# ============================================================== voice: Emma
class _WFX(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("tag", wt.WORD), ("ch", wt.WORD), ("rate", wt.DWORD), ("bps", wt.DWORD), ("align", wt.WORD),
                ("bits", wt.WORD), ("cb", wt.WORD)]


class _MP3WFX(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("wfx", _WFX), ("id", wt.WORD), ("flags", wt.DWORD), ("block", wt.WORD), ("fpb", wt.WORD), ("delay", wt.WORD)]


class _ACMHDR(ctypes.Structure):
    _fields_ = [("cbStruct", wt.DWORD), ("fdwStatus", wt.DWORD), ("dwUser", ctypes.c_size_t), ("pbSrc", ctypes.c_void_p),
                ("cbSrcLength", wt.DWORD), ("cbSrcLengthUsed", wt.DWORD), ("dwSrcUser", ctypes.c_size_t),
                ("pbDst", ctypes.c_void_p), ("cbDstLength", wt.DWORD), ("cbDstLengthUsed", wt.DWORD),
                ("dwDstUser", ctypes.c_size_t), ("res", wt.DWORD * (15 if ctypes.sizeof(ctypes.c_void_p) == 8 else 10))]


class Mp3Decoder:
    """Turns Emma's MP3 stream (24 kHz mono) into sound samples as it arrives, using the MP3 decoder built into
    Windows (no extra downloads). That lets her start talking ~0.5 s after we ask instead of ~2 s."""
    SRC, DST = 8192, 8192 * 24

    def __init__(self):
        self.acm = ctypes.WinDLL("msacm32")
        src = _MP3WFX(_WFX(0x55, 1, 24000, 6000, 1, 0, 12), 1, 2, 144, 1, 0x571)
        dst = _WFX(1, 1, 24000, 48000, 2, 16, 0)
        self.h = ctypes.c_void_p()
        if self.acm.acmStreamOpen(ctypes.byref(self.h), None, ctypes.byref(src), ctypes.byref(dst), None, None, None, 0):
            raise OSError("no MP3 decoder")
        self.sbuf, self.dbuf = ctypes.create_string_buffer(self.SRC), ctypes.create_string_buffer(self.DST)
        self.hdr = _ACMHDR(cbStruct=ctypes.sizeof(_ACMHDR), pbSrc=ctypes.cast(self.sbuf, ctypes.c_void_p), cbSrcLength=self.SRC,
                           pbDst=ctypes.cast(self.dbuf, ctypes.c_void_p), cbDstLength=self.DST)
        if self.acm.acmStreamPrepareHeader(self.h, ctypes.byref(self.hdr), 0):
            self.acm.acmStreamClose(self.h, 0)
            raise OSError("MP3 decoder setup failed")
        self.pending = b""

    def feed(self, data, final=False):
        self.pending += data
        out = []
        while self.pending and (len(self.pending) >= 1024 or final):
            n = min(len(self.pending), self.SRC)
            ctypes.memmove(self.sbuf, self.pending, n)
            self.hdr.cbSrcLength = n
            self.acm.acmStreamConvert(self.h, ctypes.byref(self.hdr), 0x4 | (0x20 if final else 0))
            used = self.hdr.cbSrcLengthUsed
            if self.hdr.cbDstLengthUsed:
                out.append(self.dbuf.raw[:self.hdr.cbDstLengthUsed])
            self.pending = self.pending[used:]
            if used == 0:
                break
        return b"".join(out)

    def close(self):
        self.hdr.cbSrcLength = self.SRC
        self.acm.acmStreamUnprepareHeader(self.h, ctypes.byref(self.hdr), 0)
        self.acm.acmStreamClose(self.h, 0)


class Speaker:
    VOICE = "en-US-EmmaMultilingualNeural"

    def __init__(self):
        self.lock = threading.Lock()
        self.dir = Path(tempfile.gettempdir()) / "july-voice"
        self.dir.mkdir(exist_ok=True)
        self.streaming = True

    def _stream(self, text):
        """Play Emma while her audio is still downloading."""
        import asyncio

        import edge_tts
        import sounddevice as sd
        chunks, done, err = queue.Queue(), object(), []

        def fetch():
            dec = Mp3Decoder()
            try:
                async def go():
                    async for c in edge_tts.Communicate(text, self.VOICE, rate="+4%").stream():
                        if c["type"] == "audio":
                            pcm = dec.feed(c["data"])
                            if pcm:
                                chunks.put(pcm)
                    chunks.put(dec.feed(b"", final=True))
                asyncio.run(go())
            except Exception as e:
                err.append(e)
            finally:
                dec.close()
                chunks.put(done)

        threading.Thread(target=fetch, daemon=True, name="emma").start()
        buf, started, stream = b"", False, None
        try:
            while True:
                try:
                    item = chunks.get(timeout=8)
                except queue.Empty:
                    raise TimeoutError("voice timed out")
                if item is done:
                    break
                buf += item
                if not started and len(buf) >= 24000 * 2 * .25:      # ~0.25 s cushion, then start playing
                    stream = sd.RawOutputStream(samplerate=24000, channels=1, dtype="int16")
                    stream.start()
                    started = True
                if started and buf:
                    stream.write(buf)
                    buf = b""
            if err and not started:
                raise err[0]
            if buf or started:
                if stream is None:
                    stream = sd.RawOutputStream(samplerate=24000, channels=1, dtype="int16")
                    stream.start()
                stream.write(buf + b"\0" * 4800)                       # + 0.1 s so the last word isn't clipped
        finally:
            if stream is not None:
                stream.stop()                                      # waits until everything has been heard
                stream.close()
        return started or bool(buf)

    def say(self, text):
        text = text.strip()
        if not text:
            return
        with self.lock:
            if self.streaming:
                try:
                    if self._stream(text):
                        return
                except Exception as e:
                    print("Streaming voice failed, using the slower way:", e, flush=True)
                    if isinstance(e, OSError) and "decoder" in str(e):
                        self.streaming = False             # this PC has no MP3 decoder: don't try again
            path = self.dir / f"say{int(time.time() * 1000)}.mp3"
            try:
                import asyncio

                import edge_tts
                asyncio.run(edge_tts.Communicate(text, self.VOICE, rate="+4%").save(str(path)))
                winmm.mciSendStringW(f'open "{path}" type mpegvideo alias julyvoice', None, 0, None)
                winmm.mciSendStringW("play julyvoice wait", None, 0, None)
                winmm.mciSendStringW("close julyvoice", None, 0, None)
            except Exception as e:                   # offline: Windows' built-in voice
                print("Emma voice unavailable, using Windows voice:", e, flush=True)
                import subprocess
                safe = text.replace("'", "''")
                subprocess.run(["powershell", "-NoProfile", "-Command",
                                f"Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
                                f"$s.SelectVoiceByHints('Female'); $s.Speak('{safe}')"],
                               creationflags=0x08000000, timeout=60)
            finally:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass


# ============================================================== the companion (voice <-> brain <-> island)
WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
         "nine": 9, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45, "sixty": 60}
VOICE_HINT = ("\n(voice mode via the desktop Island: answer in 1-2 short spoken sentences, no markdown, no lists. "
              "If they asked for something long like code or an email, do it with your tools or say it's ready in the dashboard.)")


def spoken(reply):
    text = re.sub(r"```.*?```", " ", reply, flags=re.S)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*_#`>|]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    parts = re.split(r"(?<=[.!?])\s+", text)
    out = ""
    for p in parts:
        if len(out) + len(p) > 230 and out:
            break
        out = (out + " " + p).strip()
    return out or text[:230]


def trim(audio, thr, rate=16000, block=320):
    """Cut silence before and after the words (keeps 0.25 s either side): faster upload, cleaner transcript."""
    n = len(audio) // block
    if n < 3:
        return audio
    rms = np.sqrt((audio[: n * block].reshape(n, block) ** 2).mean(axis=1))
    loud = np.nonzero(rms > thr)[0]
    if not len(loud):
        return audio
    keep = int(.25 * rate / block)
    a, b = max(0, loud[0] - keep), min(n, loud[-1] + 1 + keep)
    return audio[a * block: b * block]


# "scan this", "what is this", "x-ray mode"... -> open the dashboard straight into the X-Ray scanner
SCAN = (r"^(july )?(scan|x ?ray) (this|it|that)( (object|thing|product|device|gadget))?( please)?$"
        r"|^(july )?what (is|s) (this|that)( (thing|object|device|gadget|product))?$|\bx ?ray (mode|scan|vision)\b"
        r"|\bscan (this|the|my) (object|product|thing|device|gadget|phone|controller)\b|\bshow me (what s )?inside (this|it)\b")


def is_scan(text):
    return bool(re.search(SCAN, re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", (text or "").lower())).strip()))


# "scan my food", "how many calories is this"... -> the dashboard's food scanner (it shares July's camera;
# the Windows Camera app can't get the camera while the dashboard has it)
FOOD = (r"\b(scan|check|look at|count)\b.*\b(food|meal|plate|snack|breakfast|lunch|dinner|drink|coffee|tea|juice|"
        r"soda|fruit|calories)\b|\bhow many calories\b.*\b(this|these|that|it)\b")


def is_food_scan(text):
    t = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", (text or "").lower())).strip()
    return len(t.split()) <= 12 and bool(re.search(FOOD, t))


LOCAL = [r"\b(open|show|launch|bring up|start)\b.*\bdashboard\b",
         r"timer for (\d+|[a-z-]+)\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?)",
         r"^(pause|stop|resume|unpause)( the)?( music| song| it)?$|^(play|resume) (the )?music$|\b(pause|stop) (the )?(music|song)\b",
         r"\b(next|skip)( the)? (song|track)\b|^(next|skip)$",
         r"\bprevious (song|track)\b|^(previous|go back)$"]


def is_local(text):
    """True for the simple commands the Island handles itself without asking Gemini."""
    t = re.sub(r"^(hey |ok |okay )?(july|julie)[,.!]?\s*", "", (text or "").lower().strip(" .!?"))
    return bool(t) and (any(re.search(p, t) for p in LOCAL) or is_scan(t) or is_food_scan(t))


def is_quit(t):
    """Close July for real (the process ends; start her again from the July icon)."""
    return bool(re.fullmatch(r"(please )?(shut ?down|quit|exit|close|turn off|power off) (yourself )?"
                             r"(completely|fully|for real|all the way)( now)?( please)?", t))


def is_sleep(t):
    """Sleeping mode: everything off except an offline ear for "July, wake up"."""
    return bool(re.fullmatch(r"(please )?(shut ?down|quit|exit|close (yourself|the island)|turn (yourself )?off|"
                             r"go to sleep|sleep|power (down|off))( now)?( please)?", t))


def is_wake(t):
    return bool(re.fullmatch(r"(please )?(wake up|wake|wakey wakey|get up|i'?m back|turn (back )?on|power on|"
                             r"start( up)?|come back)( now)?( please)?", t))


def topic(text, tools):
    t = text.lower() + " " + " ".join(tools)
    if re.search(r"weather|rain|snow|temperature|forecast", t):
        return "WEATHER", BLUE
    if re.search(r"play_music|music|song|playlist", t):
        return "MUSIC", PINK
    if re.search(r"email|mail|inbox", t):
        return "MAIL", BLUE
    if re.search(r"remind", t):
        return "REMINDER", AMBER
    if re.search(r"calendar|class|due|assignment|homework|schedule", t):
        return "TODAY", AMBER
    return "JULY", AMBER


class Companion:
    def __init__(self, url, brain):
        from . import clap
        self.url, self.B = url, brain
        self.island = Island(on_main_click=lambda: self.sleeping or self.on_wake(None), on_timer_done=self.timer_done,
                             on_sleep_click=self.wake_up)
        self.voice = Speaker()
        self.busy = False
        self.dash = False
        self.sleeping = False   # "July, shut down": everything off except an ear for "July, wake up"
        self.missed = []        # reminders that came in while she was asleep, shown when she wakes
        on_word = self.on_wake
        on_word.__func__.wants_audio = True
        claps = Config.CLAP_TO_OPEN
        self.listener = clap.ClapListener(lambda: self.sleeping or self.on_wake(None), claps=max(claps, 1),
                                          on_word=on_word if Config.VOICE_TO_OPEN else None)
        if claps <= 0:
            self.listener.clap = lambda t: None
        self.listener.on_level = self.island.set_level
        self.listener.on_mic = self.on_mic
        if Config.VOICE_TO_OPEN:
            self.listener.on_hint = self.on_hint
            self.listener.on_unhint = self.on_unhint
        self.peek_t = 0
        self.study = None       # {"mins", "round", "phase": "focus"|"break"} while study mode is on

    # ---------- "Jul…" -> pop up straight away, confirm when the sentence ends ----------
    def on_hint(self):
        if self.busy or self.dash or self.sleeping:
            return
        self.peek_t = t = time.time()
        self.island.peek()
        threading.Timer(15, lambda: self.peek_t == t and not self.busy and self.on_unhint()).start()

    def on_unhint(self):
        if self.peek_t and not self.busy:
            self.peek_t = 0
            self.island.unpeek()

    def start(self):
        threading.Thread(target=self.island.run, daemon=True, name="island").start()
        self.island.ready.wait(5)
        self.listener.start()
        threading.Thread(target=self._watch_dashboard, daemon=True, name="island-dash").start()
        threading.Thread(target=self._greet, daemon=True).start()

    def _greet(self):
        time.sleep(2.5)
        hour = time.localtime().tm_hour
        part = "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"
        name = Config.USER_NAME if Config.USER_NAME and Config.USER_NAME != "friend" else ""
        line = f"Good {part}{', ' + name if name else ''}! Just say July when you need me."
        self.busy = True
        self.island.answer("JULY", line, AMBER, "happy")
        self._say(line)
        time.sleep(1.2)
        self.island.idle()
        self.busy = False

    def _watch_dashboard(self):
        from .tools.pc_tools import _july_window
        while True:
            try:
                is_open = bool(_july_window())
            except Exception:
                is_open = False
            if is_open != self.dash:
                self.dash = is_open
                self.island.set_dashboard(is_open)
                if is_open and self.sleeping:         # opened from the July icon while asleep: wake up
                    threading.Thread(target=self.wake_up, args=(True,), daemon=True).start()
                if is_open and not self.busy:
                    self.listener.cancel_capture()
            # July's own listener keeps working while the dashboard is open and hands it what you said
            # (the browser's online speech service is unreliable, e.g. blocked on some networks)
            self.listener.paused = False
            time.sleep(1)

    # ---------- talking ----------
    def _say(self, text):
        self.listener.mute = True
        self.island.talking = True
        try:
            self.voice.say(text)
        finally:
            self.island.talking = False
            time.sleep(.25)
            self.listener.ring.clear()
            self.listener.mute = False

    def on_wake(self, after=None):
        if self.sleeping:
            return self.sleep_wake(after)
        if self.dash:
            return self.dash_wake(after)
        if self.busy:
            return
        self.busy = True
        self.peek_t = 0
        self.wake_t = time.time()
        self.listener.heard_voice = None
        self.island.wake()
        if after is not None and self.listener.voiced(after) > .35:
            threading.Thread(target=self.process, args=(after,), daemon=True).start()
        else:
            self.listener.start_capture(lambda a: self.process(a, offline=self.listener.heard_text))

    def on_mic(self, ok):
        """The microphone went completely silent (muted with a key/switch) or came back."""
        msg = "🎤 I can hear you again." if ok else "🎤 I can't hear anything. Is your mic muted? (check the mic key light, often F8)"
        self.island.add_drip(msg, BLUE if ok else AMBER)
        self._tell_dash("mic", ok=ok, text=msg)

    # ---------- dashboard open: same ears, the dashboard answers ----------
    def _tell_dash(self, kind, **kw):
        from .interfaces import web
        web.request_action(dict(t=kind, **kw))

    def dash_wake(self, after=None):
        if self.busy:
            print("[dashboard] heard July, but I'm still busy with the last thing", flush=True)
            return
        print("[dashboard] July -> listening", flush=True)
        self.busy = True
        self.wake_t = time.time()
        self.listener.heard_voice = None
        self._tell_dash("listening")
        if after is not None and self.listener.voiced(after) > .35:
            threading.Thread(target=self.dash_process, args=(after,), daemon=True).start()
        else:
            self.listener.start_capture(lambda a: self.dash_process(a, offline=self.listener.heard_text))

    def dash_listen(self, follow=True, wait=4.5):
        """The dashboard asks for the next thing said (follow-up after an answer, or the mic button)."""
        for _ in range(15):                          # the last step may be finishing up: wait a moment, don't drop it
            if not self.busy:
                break
            time.sleep(.1)
        if self.busy or not self.dash:
            print(f"[dashboard] can't listen now (busy={self.busy}, dashboard open={self.dash})", flush=True)
            return False
        self.busy = True
        self.wake_t = time.time()
        self.listener.heard_voice = None
        print(f"[dashboard] listening for {'a follow-up' if follow else 'your command'}", flush=True)
        self._tell_dash("listening", follow=follow)
        self.listener.start_capture(lambda a: self.dash_process(a, follow=follow, offline=self.listener.heard_text), wait=wait)
        return True

    def dash_process(self, audio, follow=False, offline=None):
        try:
            if audio is None:
                print("[dashboard] heard nothing after that", flush=True)
                self._tell_dash("idle")
                return
            self._tell_dash("thinking")
            owner = {}
            def _check():
                try:
                    owner["ok"] = self._owner(follow)
                except Exception as e:
                    print("[voice lock] check failed:", e, flush=True)
            check = threading.Thread(target=_check, daemon=True)
            check.start()
            text = self.stt(audio, offline)
            check.join(3)
            from . import voiceprint
            if voiceprint.active() and owner.get("ok") is not True:
                print(f"[voice lock] dashboard: ignoring command (check result: {owner.get('ok')})", flush=True)
                self._tell_dash("locked")
                return
            text = re.sub(r"^(hey |ok |okay )?(july|julie)[,.!]?\s*", "", text.strip(), flags=re.I)
            text = re.sub(r",?\s*(july|julie)([.!?]?)$", lambda m: m.group(2), text, flags=re.I)
            if len(re.sub(r"[^a-z0-9]", "", text.lower())) < 2:
                print(f"[dashboard] {'just July -> Yes?' if not follow else 'no words in the follow-up'}", flush=True)
                self._tell_dash("yes" if not follow else "idle")      # just "July": she says "Yes?" and listens
                return
            print(f"[dashboard] heard: {text}", flush=True)
            if is_sleep(text.lower().strip(" .!?")):
                self._tell_dash("idle")
                threading.Thread(target=self.go_to_sleep, daemon=True).start()
                return
            if is_quit(text.lower().strip(" .!?")):
                self._tell_dash("idle")
                threading.Thread(target=self.shutdown, daemon=True).start()
                return
            self._tell_dash("heard", text=text, follow=follow)
        except Exception as e:
            print("dashboard voice:", e, flush=True)
            self._tell_dash("idle")
        finally:
            self.busy = False

    def process(self, audio, follow=False, offline=None):
        try:
            if audio is None:
                self.island.idle()
                return
            self.island.think()
            owner = {}
            def _check():
                try:
                    owner["ok"] = self._owner(follow)
                except Exception as e:
                    print("[voice lock] check failed:", e, flush=True)
            check = threading.Thread(target=_check, daemon=True)
            check.start()                            # voice lock check runs while the words are being worked out
            text = self.stt(audio, offline)
            check.join(3)
            from . import voiceprint
            if voiceprint.active() and owner.get("ok") is not True:     # not you, or couldn't confirm it was you
                print(f"[voice lock] island: ignoring command (check result: {owner.get('ok')})", flush=True)
                self.island.answer("VOICE LOCK", "That didn't sound like you, so I'm ignoring it.", AMBER)
                time.sleep(1.6)
                self.island.idle()
                return
            text = re.sub(r"^(hey |ok |okay )?(july|julie)[,.!]?\s*", "", text.strip(), flags=re.I)
            text = re.sub(r",?\s*(july|julie)([.!?]?)$", lambda m: m.group(2), text, flags=re.I)   # "..., July?" -> "...?"
            if len(re.sub(r"[^a-z0-9]", "", text.lower())) < 2:
                self.island.idle()
                return
            self.island.heard(text)                  # shows what was heard while she works on the answer
            if self.local(text):
                return
            self.island.think()
            tools = []
            from . import safety
            since = safety.last_pending_id()
            try:
                reply = self.B.ask(text + VOICE_HINT, "web", on_tool=lambda n, a: self._tool(n, a, tools))
            except Exception as e:
                reply = f"Sorry, something went wrong: {e}"
            line = spoken(reply)
            title, color = topic(text, tools)
            mood = "love" if re.search(r"\bthank", text, re.I) else "star" if re.search(r"\b(finished|done|submitted)\b", text, re.I) else ""
            self.island.answer(title, line, color, mood)
            if safety.pending("web", since):
                self.island.add_drip("I need your OK for that — say “open dashboard” to approve.", AMBER)
            if len(reply) > 400 or "```" in reply:
                self.island.add_drip("The full answer is in your dashboard.", BLUE)
            self._say(line)
            time.sleep(.3)
            # follow-up without saying "July" again
            self.island.wake("Anything else?")
            self.listener.start_capture(lambda a: self.process(a, follow=True, offline=self.listener.heard_text), wait=4.5)
            return "follow"
        finally:
            if not getattr(self.listener, "capture", None):
                self.busy = False

    # ---------- voice lock ----------
    def _owner(self, follow):
        """True if it's your voice (or no voice has been learned), False if it's someone else."""
        from . import voiceprint
        if not voiceprint.active():
            return True
        li, parts = self.listener, []
        if li.heard_voice:                           # the command they just recorded
            parts.append(li.heard_voice)
        if not follow:                               # plus "July, ..." itself, when it was said in one breath
            w = li.voice_since(getattr(self, "wake_t", time.time()) - 4, wait=0.8)
            if w:
                parts.append(w)
        voice = li._mix([(v, secs * 100) for v, secs in parts]) if parts else None
        if voice is None:
            # nothing clean enough to judge (very short, or the mic only caught part of it): same as a too-short
            # command, let it through rather than ignore you
            print("[voice lock] couldn't measure the voice (no clear speech captured) -> allowed", flush=True)
            return True
        ok, _ = voiceprint.judge(voice)
        return ok is not False                       # too short to judge -> allowed; someone else -> ignored

    def learn_voice(self):
        from . import voiceprint
        if not voiceprint.available() or self.listener.model is None:
            self.island.answer("VOICE LOCK", "I can't learn voices yet: my offline voice models aren't installed.", AMBER)
            self._say("I can't learn voices yet, my offline voice models aren't installed.")
            return
        self.island.answer("VOICE LOCK", "Let's learn your voice. Read each sentence out loud.", BLUE)
        self._say("Let's learn your voice. Read each sentence on my card out loud, in your normal voice.")
        prints, n = [], len(voiceprint.SENTENCES)
        for i, s in enumerate(voiceprint.SENTENCES):
            for _ in range(3):
                self.island.answer(f"VOICE {i + 1} OF {n}", f"Say: “{s}”", BLUE)
                audio = self.listener.record_once(wait=8.0, longest=12.0)
                if audio is not None and self.listener.heard_voice and self.listener.voiced(audio) >= 0.8:
                    prints.append(self.listener.heard_voice)
                    break
                self.island.answer(f"VOICE {i + 1} OF {n}", "I didn't catch that. One more time, please.", AMBER)
                time.sleep(1.4)
        r = voiceprint.learn(prints)
        line = ("Got it. I know your voice now, so from now on I'll only answer you." if r["ok"] else r["why"])
        self.island.answer("VOICE LOCK", line, BLUE if r["ok"] else AMBER, "happy" if r["ok"] else "")
        self._say(line)
        time.sleep(1)
        self.island.idle()

    def _tool(self, name, args, tools):
        tools.append(name)
        if name == "play_music":
            q = (args or {}).get("query", "Music") if isinstance(args, dict) else "Music"
            self.island.start_music(str(q).title()[:40])

    def stt(self, audio, offline=None):
        """Speech to text. Gemini (accurate) and the offline model (instant) run at the same time; simple
        commands the Island handles itself ("open dashboard", timers, music) go with the offline result."""
        audio = trim(audio, self.listener._speech_thr())
        result, ready = {}, threading.Event()
        gemini = hasattr(self.B, "_generate") and hasattr(self.B, "client")

        def online():
            try:
                result["g"] = self._gemini_stt(audio)
            except Exception as e:
                print("Gemini transcription failed, using offline:", e, flush=True)
            ready.set()

        if gemini:
            threading.Thread(target=online, daemon=True).start()
        try:
            if offline is None:                      # (already transcribed live while recording)
                offline = self.listener.transcribe(audio)
        except Exception as e:
            print("offline transcription:", e, flush=True)
        offline = offline or ""
        if not gemini or is_local(offline):
            return offline
        ready.wait(10)
        return result.get("g") if result.get("g") is not None else offline

    def _gemini_stt(self, audio):
        from google.genai import types
        wav = io.BytesIO()
        gain = 0.9 / max(float(np.max(np.abs(audio))), 1e-4)
        with wave.open(wav, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(np.clip(audio * gain * 32767, -32768, 32767).astype("<i2").tobytes())
        contents = [types.Content(role="user", parts=[
            types.Part.from_bytes(data=wav.getvalue(), mime_type="audio/wav"),
            types.Part(text="Transcribe this short spoken request to a voice assistant exactly as said, in "
                            "English, with normal punctuation. Typical requests: weather, timers, reminders, music, "
                            "emails, calendar, homework, opening apps or the dashboard. Reply with only the words. "
                            "If there is no clear speech, reply with nothing.")])]
        # the brain picks the fastest thinking setting each model allows (no thinking where possible)
        r = self.B._generate(contents, types.GenerateContentConfig(max_output_tokens=120, temperature=0))
        return (r.text or "").strip().strip('"')

    # ---------- things the Island does itself ----------
    def local(self, text):
        t = text.lower().strip(" .!?")
        if re.search(r"\b(open|show|launch|bring up|start)\b.*\bdashboard\b", t) or t in ("dashboard",):
            self.island.answer("DASHBOARD", "Opening your dashboard.", AMBER)
            self._say("Opening your dashboard.")
            from .clap import show_july
            show_july(self.url)
            self.island.hide()
            return True
        if re.search(r"\b(learn|remember|save|record|train|recogni[sz]e)\b.*\bvoice\b", t) and len(t.split()) <= 10:
            self.learn_voice()
            return True
        if re.search(r"\b(forget|delete|remove|reset)\b.*\bmy voice\b|\b(turn off|disable|stop) (the )?voice (lock|id)\b", t):
            from . import voiceprint
            voiceprint.forget()
            line = "Done. I've forgotten your voice, so I'll answer anyone again."
            self.island.answer("VOICE LOCK", line, BLUE)
            self._say(line)
            self.island.idle()
            return True
        if re.search(r"\b(connect|pair|link|set ?up|hook up)\b.*\b(my )?(phone|telegram)\b", t) and len(t.split()) <= 8:
            self.pair_phone()
            return True
        if re.fullmatch(r"(good )?morning( july)?|(give me |what'?s )?(my )?(morning )?briefing|brief me|"
                        r"what'?s (on )?my (day|plan)( (look|looking) like)?( today)?|how does my day look", t):
            self.briefing()
            return True
        m = re.fullmatch(r"(?:start |turn on |begin )?(?:study|focus|pomodoro)(?: mode)?(?: on)?(?: for)?"
                         r"(?: (\d{1,3}|[a-z-]+) min(?:ute)?s?)?|(?:let'?s|i (?:want|need) to|help me) (?:study|focus)", t)
        if m and not re.search(r"\b(off|stop|end)\b", t):
            n = m.group(1)
            n = (int(n) if n.isdigit() else WORDS.get(n, 25)) if n else 25
            self.study_start(max(1, min(180, n)))
            return True
        if re.fullmatch(r"(stop|end|quit|exit|cancel|turn off) (the )?(study(ing)?|focus|pomodoro)( mode)?|"
                        r"(study|focus) mode off|i'?m done studying", t):
            self.study_stop()
            return True
        if is_scan(t):
            self.island.answer("X-RAY", "Opening the scanner. Hold it up to the camera.", BLUE)
            from .clap import show_july
            from .interfaces import web
            if show_july(self.url + ("&" if "?" in self.url else "?") + "noboot=1&scan=1") == "focused":
                web.request_action("scan")      # dashboard already open: it picks this up and starts the scanner
            time.sleep(1.5)
            self.island.hide()
            return True
        if is_food_scan(t):
            self.island.answer("FOOD", "Opening the food scanner. Hold your food up to the camera.", AMBER)
            from .clap import show_july
            from .interfaces import web
            if show_july(self.url + ("&" if "?" in self.url else "?") + "noboot=1&food=1") == "focused":
                web.request_action("food")      # dashboard already open: it starts the food scan
            time.sleep(1.5)
            self.island.hide()
            return True
        m = re.search(r"timer for (\d+|[a-z-]+)\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?)", t)
        if m:
            n = int(m.group(1)) if m.group(1).isdigit() else WORDS.get(m.group(1), 0)
            if n:
                unit = m.group(2)
                sec = n * (3600 if unit.startswith("h") else 60 if unit.startswith("m") else 1)
                self.island.start_timer(sec)
                nice = f"{n} {'hour' if unit.startswith('h') else 'minute' if unit.startswith('m') else 'second'}{'s' if n != 1 else ''}"
                self.island.answer("TIMER", f"{nice} — starting now.", GREEN)
                self._say(f"Timer set for {nice}.")
                time.sleep(.6)
                self.island.idle()
                return True
        if re.fullmatch(r"(pause|stop|resume|unpause)( the)?( music| song| it)?|(play|resume) (the )?music", t) or \
                re.search(r"\b(pause|stop) (the )?(music|song)\b", t):
            media_key("play")
            if t.startswith("stop"):
                self.island.stop_music()
            self.island.idle()
            return True
        if re.search(r"\b(next|skip)( the)? (song|track)\b|^(next|skip)$", t):
            media_key("next")
            self.island.idle()
            return True
        if re.search(r"\bprevious (song|track)\b|^(previous|go back)$", t):
            media_key("prev")
            self.island.idle()
            return True
        if is_quit(t):
            self.shutdown()
            return True
        if is_sleep(t):
            self.go_to_sleep()
            return True
        if t in ("never mind", "nevermind", "cancel", "nothing", "no", "no thanks", "that's all", "thats all", "go away", "hide"):
            self.island.idle() if t not in ("go away", "hide") else self.island.hide()
            return True
        return False

    # ---------- sleeping mode: "July, shut down" ... "July, wake up" ----------
    def go_to_sleep(self):
        """Dashboard, timers and music off; the Island shrinks to the Sleepy Blob (closed eyes, drifting z's).
        Only the offline ear stays on, listening for "July, wake up" (nothing is sent online while she sleeps)."""
        if self.study:
            self.study = None
        self.island.stop_timer()
        if self.island.music:
            media_key("play")                                   # pause what was playing
            self.island.stop_music()
        line = "Going to sleep. Say July, wake up, when you need me."
        self.island.answer("SLEEP", "Going to sleep. Say “July, wake up” when you need me.", BLUE)
        self._say(line)
        self.sleeping = True
        self.missed = []
        try:
            from .tools.pc_tools import _july_window
            hwnd = _july_window()
            if hwnd:
                ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)   # WM_CLOSE the dashboard window
        except Exception as e:
            print("[sleep] couldn't close the dashboard:", e, flush=True)
        time.sleep(.3)
        self.island.sleep()                                     # the Sleepy Blob stays at the top of the screen
        print("[sleep] asleep: listening only for 'July, wake up' (or click the Sleepy Blob)", flush=True)

    def sleep_wake(self, after=None):
        """Heard "July" while asleep: quietly check (offline) whether the rest was "wake up"."""
        if self.busy:
            return
        self.busy = True
        self.wake_t = time.time()
        self.listener.heard_voice = None
        if after is not None and self.listener.voiced(after) > .35:
            threading.Thread(target=self._sleep_check, args=(after,), daemon=True).start()
        else:
            self.listener.start_capture(lambda a: self._sleep_check(a, self.listener.heard_text), wait=4)

    def _sleep_check(self, audio, offline=None):
        try:
            if audio is None:
                return
            text = offline or self.listener.transcribe(trim(audio, self.listener._speech_thr())) or ""
            text = re.sub(r"^(hey |ok |okay )?(july|julie)[,.!]?\s*", "", text.lower().strip()).strip(" .!?")
            print(f"[sleep] heard: {text!r}", flush=True)
            if not is_wake(text):
                return
            if not self._owner(False):
                print("[sleep] wake-up ignored: not your voice", flush=True)
                return
            self.busy = False
            self.wake_up()
        except Exception as e:
            print("[sleep] wake check failed:", e, flush=True)
        finally:
            if self.sleeping:
                self.busy = False

    def wake_up(self, quiet=False):
        if not self.sleeping:
            return
        self.sleeping = False
        self.busy = True
        try:
            missed, self.missed = self.missed, []
            line = "I'm awake." + (f" You missed {len(missed)} reminder{'s' if len(missed) != 1 else ''}." if missed else
                                    " What do you need?")
            self.island.answer("JULY", line, AMBER, "happy")
            for m in missed[-5:]:
                self.island.add_drip(m.replace("\n", " ")[:120], AMBER)
            if not quiet and not self.dash:
                self._say(line)
            time.sleep(.6)
            self.island.idle()
        finally:
            self.busy = False
        print("[sleep] awake", flush=True)

    def shutdown(self):
        """Close July completely (Island, voice and dashboard server). Start her again from the July icon."""
        line = "Shutting down. Bye!"
        self.island.answer("SHUT DOWN", line, AMBER)
        try:
            self._say(line)
        finally:
            time.sleep(.4)
            print("[island] shut down by voice command", flush=True)
            os._exit(0)          # the Island, listener and web server all live in this one process

    def timer_done(self):
        if self.sleeping:
            return
        if self.study:
            return self._study_next()
        self.island.add_drip("⏰  Your timer is done!", GREEN)
        if not self.busy and not self.dash:
            self._say("Your timer is done!")

    def notify(self, text):
        """Reminders and other notifications from the scheduler."""
        if self.sleeping:                                       # kept quiet; shown when she wakes up
            self.missed.append(text)
            return
        if text.startswith("☀️ Morning briefing"):
            # made at BRIEFING_TIME: don't read it out loud (you might still be asleep), just leave a note
            self.island.add_drip("☀️  Your morning briefing is ready. Say “Good morning, July”.", GOLD)
            return
        self.island.add_drip(text.replace("\n", " ")[:120], AMBER)
        quiet = self.study and self.study["phase"] == "focus" and not text.startswith("⏰")   # don't break your focus
        if not self.busy and not self.dash and not quiet:
            threading.Thread(target=self._say, args=(spoken(text),), daemon=True).start()

    # ---------- morning briefing: "Good morning, July" ----------
    def briefing(self):
        from .brain import BRIEFING_PROMPT
        self.island.answer("GOOD MORNING", "Getting your day together…", GOLD, "happy")
        self.island.think()
        try:
            reply = self.B.ask(BRIEFING_PROMPT + " Then add one last line that starts with SAY: and is a warm, natural "
                               "2-3 sentence spoken version for the voice (no lists).", "briefing", save=False)
        except Exception as e:
            reply = f"SAY: Sorry, I couldn't get your briefing right now: {e}"
        say = re.search(r"SAY:\s*(.+)", reply, re.S)
        line = re.sub(r"\s+", " ", say.group(1)).strip() if say else spoken(reply)
        body = reply[:say.start()] if say else reply
        bullets = [re.sub(r"^[\s*•\-–]+|[*_#`]", "", b).strip() for b in body.splitlines()]
        bullets = [b for b in bullets if len(b) > 3 and not b.lower().rstrip(":").endswith("briefing")]
        self.island.answer("GOOD MORNING", line, GOLD, "happy")
        for b in bullets[:6]:
            self.island.add_drip(b[:120], GOLD)
        from . import db
        db.kv_set("briefing_heard", time.strftime("%Y-%m-%d"))
        self._say(line)
        time.sleep(.6)
        self.island.idle()

    # ---------- "July, connect my phone": pair Telegram with a one-time code ----------
    def pair_phone(self):
        if not Config.TELEGRAM_BOT_TOKEN:
            line = "Your phone bot isn't set up yet. Follow the Telegram steps in the README, then restart me."
            self.island.answer("PHONE", line, BLUE)
            self._say(line)
            time.sleep(.5)
            self.island.idle()
            return
        from .scheduler import telegram_pair_code
        code = telegram_pair_code()
        self.island.answer("PHONE", f"Send this code to your July bot on Telegram:  {code}", BLUE, "happy")
        self.island.add_drip(f"📱  Telegram code: {code}  (10 minutes)", BLUE)
        self._say("Send the code on screen to your July bot on Telegram. It works for ten minutes.")
        time.sleep(8)
        self.island.idle()

    # ---------- study mode: focus rounds with lofi, a quiz question in each break ----------
    def study_start(self, mins=25):
        from .tools import run_now
        self.study = {"mins": mins, "round": 1, "phase": "focus"}
        self.island.start_timer(mins * 60)
        line = f"Study mode on. {mins} minutes of focus. I'll stay quiet till the break."
        self.island.answer("STUDY MODE", line, GREEN, "star")
        threading.Thread(target=run_now, args=("play_music", {"query": "lofi study music"}, "web"), daemon=True).start()
        self.island.start_music("Lofi Study")
        self._say(line)
        time.sleep(.4)
        self.island.idle()

    def study_stop(self):
        if not self.study:
            line = "Study mode isn't on."
        else:
            n = self.study["round"]
            self.study = None
            self.island.stop_timer()
            line = f"Study mode off. You did {n} round{'s' if n != 1 else ''}. Nice work."
        self.island.answer("STUDY MODE", line, GREEN, "star")
        self._say(line)
        time.sleep(.4)
        self.island.idle()

    def _study_next(self):
        st = self.study
        if st["phase"] == "focus":
            brk = 15 if st["round"] % 4 == 0 else 5
            st["phase"] = "break"
            self.island.start_timer(brk * 60)
            media_key("play")                                   # pause the lofi
            self.island.add_drip(f"☕  Break time: {brk} minutes", GREEN)
            if self.busy or self.dash:
                return
            self.busy = True
            line = f"Time's up, great work! Take a {brk} minute break. Quick question first."
            self.island.answer("BREAK", line, GREEN, "star")
            self._say(line)
            self._quiz()
        else:
            st["phase"], st["round"] = "focus", st["round"] + 1
            self.island.start_timer(st["mins"] * 60)
            media_key("play")                                   # lofi back on
            line = f"Break's over. Round {st['round']}, let's go."
            self.island.answer("STUDY MODE", line, GREEN)
            if not self.dash:
                self._say(line)
            time.sleep(.4)
            self.island.idle()

    def _quiz(self):
        """Ask one question from your notes, then listen for the answer (it goes through the normal conversation)."""
        try:
            self.island.think()
            q = spoken(self.B.ask("quiz me on my notes" + VOICE_HINT, "web"))
            self.island.answer("QUIZ", q, GREEN)
            self._say(q)
            time.sleep(.3)
            self.island.wake("Your answer?")
            self.listener.start_capture(lambda a: self.process(a, follow=True, offline=self.listener.heard_text), wait=8)
        except Exception as e:
            print("[study] quiz failed:", e, flush=True)
            self.island.idle()
        finally:
            if not getattr(self.listener, "capture", None):
                self.busy = False


def start(url, brain):
    global current
    current = Companion(url, brain)
    current.start()
    return current
