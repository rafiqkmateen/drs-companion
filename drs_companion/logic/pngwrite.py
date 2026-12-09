"""Small PNG and ICO writers using only the standard library.

Used for the app icon, the fake Resolve's cut pictures and the window
pictures, so no imaging package is needed.
"""

from __future__ import annotations

import math
import struct
import zlib

BLUE = (37, 99, 235)


def _chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + \
        struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)


def png_bytes(pixels):
    """Return PNG bytes for ``pixels``: rows of (r, g, b, a) tuples."""
    height = len(pixels)
    width = len(pixels[0]) if height else 0
    raw = bytearray()
    for row in pixels:
        raw.append(0)
        for r, g, b, a in row:
            raw += bytes((r, g, b, a))
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) + \
        _chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + _chunk(b"IEND", b"")


def png_from_bgra(data, width, height, bottom_up=False):
    """Return PNG bytes from Windows-style BGRA pixel data."""
    rows = []
    for y in range(height):
        start = y * width * 4
        line = data[start:start + width * 4]
        rows.append([(line[i + 2], line[i + 1], line[i], 255)
                     for i in range(0, width * 4, 4)])
    if bottom_up:
        rows.reverse()
    return png_bytes(rows)


def ico_bytes(images):
    """Return an .ico holding ``images`` ({size: PNG bytes})."""
    sizes = sorted(images)
    header = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    entries, blobs = b"", b""
    for size in sizes:
        blob = images[size]
        side = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32,
                               len(blob), offset)
        blobs += blob
        offset += len(blob)
    return header + entries + blobs


def _segment_distance(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) /
                     (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def logo_pixels(size):
    """Draw the app logo (from the mock-up) at ``size`` x ``size`` pixels."""
    radius = 9 / 34 * size
    art = 22 / 34 * size
    unit = art / 24
    offset = (size - art) / 2
    circles = [(5, 6), (19, 6), (5, 18), (19, 18)]
    lines = [(7, 8, 17, 16), (17, 8, 7, 16)]
    samples = 4
    rows = []
    for y in range(size):
        row = []
        for x in range(size):
            inside = white = 0
            for sy in range(samples):
                for sx in range(samples):
                    px = x + (sx + 0.5) / samples
                    py = y + (sy + 0.5) / samples
                    cx = min(max(px, radius), size - radius)
                    cy = min(max(py, radius), size - radius)
                    if math.hypot(px - cx, py - cy) > radius:
                        continue
                    inside += 1
                    ux, uy = (px - offset) / unit, (py - offset) / unit
                    near = any(abs(math.hypot(ux - a, uy - b) - 3) <= 1
                               for a, b in circles) or \
                        any(_segment_distance(ux, uy, *seg) <= 1
                            for seg in lines)
                    white += 1 if near else 0
            total = samples * samples
            if not inside:
                row.append((0, 0, 0, 0))
                continue
            mix = white / inside
            colour = tuple(int(round(c + (255 - c) * mix)) for c in BLUE)
            row.append(colour + (int(round(255 * inside / total)),))
        rows.append(row)
    return rows


def gradient_pixels(width, height, top, bottom, split=0.5):
    """Return a simple sky-and-ground picture for fake cut thumbnails."""
    rows = []
    for y in range(height):
        colour = top if y < height * split else bottom
        shade = 1 - 0.35 * (y / max(1, height - 1))
        rows.append([tuple(int(c * shade) for c in colour) + (255,)] * width)
    return rows
