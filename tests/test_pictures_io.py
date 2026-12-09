"""Tests for the PNG and ICO writers (used by the icon, fake and pictures)."""

import struct
import unittest
import zlib

from drs_companion.logic import pngwrite


def read_png(data):
    """Return (width, height, rows of RGBA tuples) from a PNG we wrote."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, size = 8, b"", None
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        crc = struct.unpack(">I", data[pos + 8 + length:pos + 12 + length])[0]
        assert crc == zlib.crc32(kind + body) & 0xFFFFFFFF
        if kind == b"IHDR":
            size = struct.unpack(">II", body[:8])
        elif kind == b"IDAT":
            idat += body
        pos += 12 + length
    raw = zlib.decompress(idat)
    width, height = size
    rows = []
    stride = width * 4 + 1
    for y in range(height):
        line = raw[y * stride + 1:(y + 1) * stride]
        rows.append([tuple(line[x * 4:x * 4 + 4]) for x in range(width)])
    return width, height, rows


class PngTests(unittest.TestCase):
    def test_round_trip_pixels(self):
        pixels = [[(255, 0, 0, 255), (0, 255, 0, 128)],
                  [(0, 0, 255, 255), (10, 20, 30, 0)]]
        width, height, rows = read_png(pngwrite.png_bytes(pixels))
        self.assertEqual((width, height), (2, 2))
        self.assertEqual(rows, pixels)

    def test_from_bgra_bottom_up(self):
        # Windows bitmaps are BGRA, bottom row first.
        bgra = bytes([255, 0, 0, 255, 0, 0, 255, 255])  # blue row, red row
        _, _, rows = read_png(pngwrite.png_from_bgra(bgra, 1, 2,
                                                     bottom_up=True))
        self.assertEqual(rows, [[(255, 0, 0, 255)], [(0, 0, 255, 255)]])

    def test_ico_holds_each_size(self):
        images = {16: pngwrite.png_bytes([[(1, 2, 3, 255)] * 16] * 16),
                  32: pngwrite.png_bytes([[(1, 2, 3, 255)] * 32] * 32)}
        data = pngwrite.ico_bytes(images)
        reserved, kind, count = struct.unpack("<HHH", data[:6])
        self.assertEqual((reserved, kind, count), (0, 1, 2))
        width = data[6]
        self.assertEqual(width, 16)

    def test_logo_is_drawn(self):
        pixels = pngwrite.logo_pixels(32)
        self.assertEqual(len(pixels), 32)
        self.assertEqual(pixels[0][0][3], 0)       # transparent corner
        self.assertEqual(pixels[16][2][:3], (37, 99, 235))  # blue square
        whites = sum(1 for row in pixels for p in row if p[0] > 200 and
                     p[1] > 200 and p[2] > 200 and p[3] > 200)
        self.assertGreater(whites, 20)  # white circles and lines


if __name__ == "__main__":
    unittest.main()
