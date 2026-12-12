#!/usr/bin/env python3
"""Draw a 1024x1024 app icon PNG using only the stdlib."""

import struct
import sys
import zlib

S = 1024


def px(buf, x, y, rgba):
    if 0 <= x < S and 0 <= y < S:
        buf[y * S + x] = rgba


def rounded_rect(buf, x0, y0, x1, y1, r, rgba):
    for y in range(max(0, y0), min(S, y1)):
        for x in range(max(0, x0), min(S, x1)):
            cx = min(max(x, x0 + r), x1 - r - 1)
            cy = min(max(y, y0 + r), y1 - r - 1)
            if (x - cx) ** 2 + (y - cy) ** 2 <= r * r:
                px(buf, x, y, rgba)


def main(out):
    buf = [(0, 0, 0, 0)] * (S * S)

    # background: deep indigo with a soft vertical gradient
    rounded_rect(buf, 40, 40, S - 40, S - 40, 220, (37, 47, 92, 255))
    for y in range(40, S - 40):
        t = (y - 40) / (S - 80)
        shade = int(18 * t)
        for x in range(40, S - 40):
            i = y * S + x
            if buf[i][3]:
                r, g, b, a = buf[i]
                buf[i] = (max(0, r - shade), max(0, g - shade), b + shade // 2, a)

    # card
    rounded_rect(buf, 176, 240, S - 176, S - 208, 54, (250, 250, 252, 255))
    # header bar
    rounded_rect(buf, 176, 240, S - 176, 392, 54, (214, 62, 78, 255))
    rounded_rect(buf, 176, 350, S - 176, 392, 0, (214, 62, 78, 255))

    # rings
    for cx in (300, 512, 724):
        for y in range(150, 250):
            for x in range(cx - 50, cx + 50):
                if (x - cx) ** 2 + (y - 196) ** 2 <= 26 * 26:
                    px(buf, x, y, (250, 250, 252, 255))

    # grid of shift blocks
    cell, gap = 132, 40
    x0, y0 = 232, 460
    lit = {(0, 0), (1, 0), (2, 0), (0, 1), (1, 2), (2, 1), (1, 1)}
    for row in range(3):
        for col in range(3):
            x = x0 + col * (cell + gap)
            y = y0 + row * (cell + gap)
            color = (214, 62, 78, 255) if (col, row) in lit else (206, 210, 222, 255)
            rounded_rect(buf, x, y, x + cell, y + cell, 22, color)

    raw = bytearray()
    for y in range(S):
        raw.append(0)
        for x in range(S):
            raw.extend(buf[y * S + x])

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", S, S, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
           + chunk(b"IEND", b""))
    with open(out, "wb") as fh:
        fh.write(png)


if __name__ == "__main__":
    main(sys.argv[1])
