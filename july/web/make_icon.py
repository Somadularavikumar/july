"""Draws July's app icon (glowing cyan/magenta orb) and writes july/web/july.ico. No extra libraries needed."""
import math
import struct
import zlib
from pathlib import Path


def png(size):
    px = bytearray()
    c = (size - 1) / 2
    for y in range(size):
        px.append(0)  # PNG filter byte
        for x in range(size):
            dx, dy = (x - c) / c, (y - c) / c
            r = math.hypot(dx, dy)
            ang = (math.atan2(dy, dx) + math.pi) / (2 * math.pi)
            mix = 0.5 + 0.5 * math.sin(ang * 2 * math.pi)             # cyan <-> magenta around the ring
            ring = math.exp(-((r - 0.78) / 0.07) ** 2)                 # bright outer ring
            ring2 = 0.55 * math.exp(-((r - 0.56) / 0.035) ** 2)        # thin inner ring
            core = math.exp(-(r / 0.30) ** 2)                          # glowing core
            glow = 0.25 * math.exp(-(r / 0.45) ** 2)
            edge = max(0.0, min(1.0, (0.97 - r) * size / 2))            # anti-aliased round edge
            light = ring + ring2
            R = 4 + 251 * min(1, core * 0.85 + light * mix + glow * 0.05)
            G = 12 + 243 * min(1, core * 0.95 + light * (0.9 - 0.75 * mix) + glow * 0.55)
            B = 28 + 227 * min(1, core + light * (1.0 - 0.15 * mix) + glow * 0.9)
            px += bytes((int(min(255, R)), int(min(255, G)), int(min(255, B)), int(255 * edge)))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(bytes(px), 9)) + chunk(b"IEND", b""))


def ico(path, sizes=(16, 32, 48, 64, 128, 256)):
    imgs = [png(s) for s in sizes]
    head = struct.pack("<HHH", 0, 1, len(sizes))
    off, dirs = 6 + 16 * len(sizes), b""
    for s, data in zip(sizes, imgs):
        dirs += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(data), off)
        off += len(data)
    Path(path).write_bytes(head + dirs + b"".join(imgs))


if __name__ == "__main__":
    out = Path(__file__).with_name("july.ico")
    ico(out)
    Path(__file__).with_name("july.png").write_bytes(png(256))
    print("wrote", out)
