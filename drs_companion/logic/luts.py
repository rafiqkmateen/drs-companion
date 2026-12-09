"""LUT scan and the colour and render-preset choices."""

from __future__ import annotations

import os
from dataclasses import dataclass

# The whole render preset list on the Deliver page while a photo album is
# in force (seen in 21.2.0.6); the person's video presets are not in it.
ALBUM_RENDER_PRESETS = ("JPEG - High-Res", "JPEG - Low-Res",
                        "PNG - High-Res", "PNG - Low-Res",
                        "HEIC - High-Res", "HEIC - Low-Res",
                        "TIFF - Master", "TIFF - Delivery")


@dataclass(frozen=True)
class LutEntry:
    """One LUT file: shown name, path relative to the LUT folder, full path."""

    name: str
    relative: str
    absolute: str


def scan_luts(root):
    """Return every ``.cube`` file under ``root``, sorted by name."""
    if not root or not os.path.isdir(root):
        return []
    found = []
    for folder, subdirs, names in os.walk(root):
        subdirs.sort()
        for name in names:
            if name.lower().endswith(".cube"):
                absolute = os.path.join(folder, name)
                found.append(LutEntry(os.path.splitext(name)[0],
                                      os.path.relpath(absolute, root),
                                      absolute))
    found.sort(key=lambda e: (e.name.casefold(), e.relative.casefold()))
    return found


def shown_names(entries):
    """Return {relative path: name shown on screen} for ``entries``.

    A name only one file has is shown as it is; files that share a name
    are shown with their folder (the relative path without ``.cube``), so
    each one can be told apart and picked.
    """
    counts = {}
    for entry in entries:
        key = entry.name.casefold()
        counts[key] = counts.get(key, 0) + 1
    return {entry.relative: entry.name if counts[entry.name.casefold()] == 1
            else os.path.splitext(entry.relative)[0] for entry in entries}


def _norm(path):
    return str(path).replace("/", "\\").strip().casefold()


def choose_lut(entries, saved):
    """Pick the saved LUT, else nothing."""
    if saved:
        for entry in entries:
            if _norm(entry.relative) == _norm(saved):
                return entry
    return None


def lut_readback_matches(entry, readback):
    """Return True when Resolve's read-back LUT path is ``entry``."""
    if not readback:
        return False
    value = _norm(readback)
    return value in (_norm(entry.relative), _norm(entry.absolute))


def album_presets_only(presets):
    """True when the list is only the photo album presets (album current)."""
    return bool(presets) and all(p in ALBUM_RENDER_PRESETS for p in presets)


def choose_preset(presets, saved):
    """Pick the saved preset, else nothing."""
    return saved if saved and saved in presets else None
