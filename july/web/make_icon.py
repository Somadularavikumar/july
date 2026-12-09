"""Turns July's app icon (july/web/july.svg, the Island Blob) into july.png and july.ico.

Run:  python july/web/make_icon.py
Draws the SVG with Microsoft Edge (headless, already on Windows) and resizes it with Pillow.
"""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
SVG = HERE / "july.svg"
BIG = 1024
ICO_SIZES = [16, 24, 32, 48, 64, 128, 256]


def find_edge():
    for p in (os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", "")):
        exe = Path(p) / "Microsoft/Edge/Application/msedge.exe"
        if p and exe.exists():
            return str(exe)
    for name in ("msedge", "chrome", "chromium", "google-chrome"):
        if shutil.which(name):
            return shutil.which(name)
    raise SystemExit("Need Microsoft Edge or Chrome to draw the SVG.")


def render(size=BIG):
    """The SVG as a transparent size x size RGBA image."""
    with tempfile.TemporaryDirectory() as tmp:
        page, shot = Path(tmp) / "icon.html", Path(tmp) / "icon.png"
        page.write_text(f"<html><body style='margin:0;background:transparent'>"
                        f"<img src='{SVG.as_uri()}' width='{size}' height='{size}' style='display:block'>"
                        f"</body></html>", encoding="utf-8")
        subprocess.run([find_edge(), "--headless=new", "--disable-gpu", "--hide-scrollbars",
                        "--default-background-color=00000000", f"--window-size={size},{size}",
                        f"--user-data-dir={Path(tmp) / 'profile'}", f"--screenshot={shot}", page.as_uri()],
                       check=True, capture_output=True, timeout=60)
        return Image.open(shot).convert("RGBA").crop((0, 0, size, size))


if __name__ == "__main__":
    img = render()
    img.resize((256, 256), Image.LANCZOS).save(HERE / "july.png")
    img.save(HERE / "july.ico", sizes=[(s, s) for s in ICO_SIZES])
    print("wrote", HERE / "july.png", "and", HERE / "july.ico")
