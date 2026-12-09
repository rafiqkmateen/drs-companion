"""Read the small picture stored inside a raw photo, without asking DRS.

Works on DNG and other TIFF-based raw files.

Reading only: the file is opened for reading, a bounded part of it is
looked at, and nothing is written. ``embedded_preview`` never raises; a
file with no usable picture gives None.

A raw photo holds several JPEGs: a tiny thumbnail, a screen-size preview
and, as the raw data itself, a lossless JPEG that no browser can show. Only
a baseline or progressive JPEG is taken, the biggest one that fits
``MAX_BYTES``.
"""

from __future__ import annotations

import struct

MAX_BYTES = 2 * 1024 * 1024  # the largest picture taken
MAX_DIRECTORIES = 32  # picture directories looked at in one file
MAX_ENTRIES = 500  # entries read from one directory
MAX_VALUE_BYTES = 65536  # the biggest tag value read (SubIFD list excepted)
FRAME_SEARCH_BYTES = 65536  # where the JPEG's frame header must be found
_TYPE_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 6: 1, 7: 1, 8: 2, 9: 4, 16: 8}
_TYPE_FORMATS = {1: "B", 2: "B", 3: "H", 4: "I", 6: "b", 7: "B", 8: "h",
                 9: "i", 16: "Q"}
_SHOWABLE_FRAMES = (0xC0, 0xC1, 0xC2)  # baseline, extended, progressive
PNG_START = b"\x89PNG\r\n\x1a\n"


def embedded_preview(path, max_bytes=MAX_BYTES):
    """Return the JPEG (or small plain JPG/PNG) bytes of ``path``, or None."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(8)
            if head[:2] == b"\xff\xd8" or head[:8] == PNG_START:
                return _whole_file(handle, max_bytes)
            return _from_tiff(handle, head, max_bytes)
    except Exception:  # noqa: BLE001 - any trouble means "no picture"
        return None


def _whole_file(handle, max_bytes):
    """A small plain JPG or PNG is its own picture."""
    handle.seek(0)
    data = handle.read(max_bytes + 1)
    return data if 0 < len(data) <= max_bytes else None


def _from_tiff(handle, head, max_bytes):
    if len(head) < 8 or head[:2] not in (b"II", b"MM"):
        return None
    order = "<" if head[:2] == b"II" else ">"
    if struct.unpack(order + "H", head[2:4])[0] != 42:
        return None
    seen, queue, found = set(), [struct.unpack(order + "I", head[4:8])[0]], []
    while queue and len(seen) < MAX_DIRECTORIES:
        at = queue.pop(0)
        if at in seen or at < 8:
            continue
        seen.add(at)
        directory = _directory(handle, order, at)
        if directory is None:
            continue
        tags, following = directory
        queue += list(tags.get(330, ()))  # SubIFDs hold the previews
        if following:
            queue.append(following)
        found += _candidates(tags)
    best = None
    for start, length in found:
        if 0 < length <= max_bytes and (best is None or length > best[1]):
            data = _trimmed(_read_at(handle, start, length))
            if data is not None and _showable(data):
                best = (start, len(data), data)
    return best[2] if best else None


def _directory(handle, order, at):
    """Return ({tag: values}, next directory) or None."""
    handle.seek(at)
    raw = handle.read(2)
    if len(raw) < 2:
        return None
    count = struct.unpack(order + "H", raw)[0]
    if count > MAX_ENTRIES:
        return None
    body = handle.read(12 * count + 4)
    if len(body) < 12 * count + 4:
        return None
    tags = {}
    for index in range(count):
        entry = body[12 * index:12 * index + 12]
        tag, kind, items = struct.unpack(order + "HHI", entry[:8])
        size = _TYPE_SIZES.get(kind)
        if size is None or items > 65536 or items < 1:
            continue
        total = size * items
        if total > MAX_VALUE_BYTES and tag != 330:
            continue  # not a tag we need: never read a big value
        if total <= 4:
            data = entry[8:8 + total]
        else:
            offset = struct.unpack(order + "I", entry[8:12])[0]
            data = _read_at(handle, offset, total)
            if data is None:
                continue
        tags[tag] = struct.unpack(order + str(items) + _TYPE_FORMATS[kind],
                                  data)
    return tags, struct.unpack(order + "I", body[12 * count:])[0]


def _candidates(tags):
    """Return [(start, length)] of the JPEG pictures a directory points at."""
    found = []
    start, length = tags.get(513), tags.get(514)  # JPEGInterchangeFormat
    if start and length:
        found.append((start[0], length[0]))
    starts, counts = tags.get(273), tags.get(279)  # strips
    if starts and counts and len(starts) == 1 and len(counts) == 1:
        found.append((starts[0], counts[0]))
    return found


def _read_at(handle, offset, length):
    handle.seek(offset)
    data = handle.read(length)
    return data if len(data) == length else None


def _trimmed(data):
    """Cut padding after the JPEG's last end marker (real previews have it)."""
    if data is None:
        return None
    end = data.rfind(b"\xff\xd9")
    return data[:end + 2] if end > 0 else data


def _showable(data):
    """True for a whole baseline/progressive JPEG (not a lossless raw)."""
    if data[:2] != b"\xff\xd8" or data[-2:] != b"\xff\xd9":
        return False
    at, end = 2, min(len(data), FRAME_SEARCH_BYTES)
    while at + 4 <= end:
        if data[at] != 0xFF:
            return False
        marker = data[at + 1]
        if marker == 0xFF:  # fill byte
            at += 1
            continue
        if marker in _SHOWABLE_FRAMES:
            return True
        if 0xC3 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            return False  # lossless, arithmetic, hierarchical: not shown
        if marker == 0xDA:  # the picture data began before any frame header
            return False
        at += 2 + struct.unpack(">H", data[at + 2:at + 4])[0]
    return False
