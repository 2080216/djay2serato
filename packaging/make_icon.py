"""Draw packaging/djay2serato.ico (stdlib only): a waveform with three hot cue markers."""
import math
import os
import struct
import zlib

BG = (30, 30, 40)
WAVE = (200, 205, 215)
CUES = [((0.30), (229, 57, 53)), ((0.55), (251, 140, 0)), ((0.78), (30, 136, 229))]


def render(size: int, ss: int = 4) -> bytes:
    n = size * ss
    acc = [[0, 0, 0, 0] for _ in range(size * size)]
    r = 0.18 * n                                   # corner radius
    for y in range(n):
        for x in range(n):
            # rounded square mask
            cx = min(max(x, r), n - 1 - r)
            cy = min(max(y, r), n - 1 - r)
            if (x - cx) ** 2 + (y - cy) ** 2 > r * r:
                continue
            u, v = x / n, y / n
            col = BG
            amp = 0.06 + 0.24 * abs(math.sin(u * 23.0) * math.sin(u * 5.3 + 0.7))
            if 0.12 < u < 0.88 and abs(v - 0.55) < amp:
                col = WAVE
            for pos, c in CUES:
                if abs(u - pos) < 0.022 and 0.18 < v < 0.9:
                    col = c
                if abs(u - pos - 0.035) < 0.06 and abs(v - 0.2) < 0.055 and u > pos - 0.022:
                    col = c                          # flag at the top of the marker
            a = acc[(y // ss) * size + x // ss]
            a[0] += col[0]; a[1] += col[1]; a[2] += col[2]; a[3] += 255
    k = ss * ss
    rows = b""
    for y in range(size):
        row = b"\x00"
        for x in range(size):
            a = acc[y * size + x]
            alpha = a[3] // k
            if a[3]:
                row += bytes((a[0] * 255 // a[3], a[1] * 255 // a[3], a[2] * 255 // a[3], alpha))
            else:
                row += b"\x00\x00\x00\x00"
        rows += row

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))


def main():
    sizes = [256, 64, 48, 32, 16]
    pngs = [render(s, 2 if s == 256 else 4) for s in sizes]
    out = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    for s, png in zip(sizes, pngs):
        out += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(png), offset)
        offset += len(png)
    out += b"".join(pngs)
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "djay2serato.ico")
    with open(path, "wb") as f:
        f.write(out)
    print(path, len(out), "bytes")


if __name__ == "__main__":
    main()
