"""Photo decisions: allowed files, album names and the export folder.

No Resolve calls here.
"""

from __future__ import annotations

import os
import struct

PHOTO_EXTENSIONS = (".dng", ".jpg", ".jpeg", ".png", ".tif", ".tiff",
                    ".heic", ".cr2", ".cr3", ".nef", ".arw", ".raf")
ALBUM_STEM = "DRS Companion photos"
EXPORT_ALBUM_STEM = "DRS Companion export"
# "Album only" albums get their own name, so the photo list is never
# restored from one (only from ALBUM_STEM albums).
ALBUM_ONLY_STEM = "DRS Companion album"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# Waiting for an album render (a trial, 21.2.0.6): 4 photos took 7 to
# 17 s, a first render 24 s of which up to 22 s read "Ready for background
# render" and percent stayed 0. The app stops a render only after
# STALL_SECONDS without any change of state or percent, or after
# photo_time_limit(n) seconds in all. Before the percent first moves (one
# very large photo reads 0% until done) both limits are FIRST_MOVE_SECONDS,
# the same 10 minutes the app waits for any photo step; the overall limit
# then counts from the first move.
STALL_SECONDS = 90
FIRST_MOVE_SECONDS = 600
LIMIT_BASE_SECONDS = 120
LIMIT_PER_PHOTO_SECONDS = 30
# One read is counted as at most this long, so a call that blocked for
# minutes (seen once) is not taken for a stalled render.
READ_GAP_SECONDS = 10
FILE_TIME_SLACK = 2.0  # seconds a file may seem older than the job start


def export_stamp(now):
    """Return the per-run stamp put in the album and file names."""
    return now.strftime("%Y-%m-%d %H%M%S")


def export_album_name(stamp, taken):
    """Return the new export album's name, not in ``taken``."""
    return _unique("%s %s" % (EXPORT_ALBUM_STEM, stamp), set(taken))


def _group_suffix(group):
    return "" if not group else " (%d)" % (group + 1)


def custom_name(stamp, group=0):
    """Return Resolve's CustomName: the photo's own name, then the stamp.

    Album job ``group`` past the first (see stem_groups) ends " (2)",
    " (3)" and so on.
    """
    return "%%{Source Name} DRS %s%s" % (stamp, _group_suffix(group))


def output_name(photo_name, stamp, group=0):
    """Return the file Resolve writes for ``photo_name`` (21.2.0.6)."""
    return "%s DRS %s%s.png" % (os.path.splitext(str(photo_name))[0], stamp,
                                _group_suffix(group))


def stem_groups(names):
    """Return each photo's album job number (0 first) for ``names``.

    Seen on DRS 21.2.1.7 (2026-12-07): in one album job, photos with the
    same name but another file type (a.jpg, a.tif) are written to the same
    file, so the last replaces the others. Each photo goes into the first
    job that has no photo of its name yet (case ignored).
    """
    groups, taken = [], []
    for name in names:
        stem = os.path.splitext(str(name))[0].casefold()
        for index, stems in enumerate(taken):
            if stem not in stems:
                break
        else:
            index = len(taken)
            taken.append(set())
        taken[index].add(stem)
        groups.append(index)
    return groups


def album_limits(moved, limit):
    """Return (stall seconds, overall seconds) for an album render."""
    if moved:
        return STALL_SECONDS, limit
    return FIRST_MOVE_SECONDS, max(limit, FIRST_MOVE_SECONDS)


def photo_time_limit(count):
    """Return the overall seconds an album render of ``count`` may take."""
    return LIMIT_BASE_SECONDS + LIMIT_PER_PHOTO_SECONDS * max(1, count)


def png_facts(path):
    """Return what the app can cheaply learn of a file, or None if absent.

    Keys: size, mtime, png (signature), width, height, depth, complete
    (the file ends with the IEND chunk, so it was not cut off).
    """
    try:
        size = os.path.getsize(path)
        mtime = os.path.getmtime(path)
        with open(path, "rb") as handle:
            head = handle.read(26)
            handle.seek(max(0, size - 12))
            tail = handle.read(12)
    except OSError:
        return None
    facts = {"size": size, "mtime": mtime, "png": False, "width": None,
             "height": None, "depth": None, "complete": False}
    if len(head) >= 26 and head[:8] == PNG_SIGNATURE and \
            head[12:16] == b"IHDR":
        width, height, depth = struct.unpack(">IIB", head[16:25])
        facts.update(png=True, width=width, height=height, depth=depth,
                     complete=len(tail) == 12 and tail[4:8] == b"IEND")
    return facts


def png_problem(facts, size=None, since=None):
    """Return why a written photo is not good, or None when it is.

    ``size`` is the (width, height) Resolve gave the photo, ``since`` the
    wall time the render job started.
    """
    if facts is None:
        return "is missing"
    if not facts["size"]:
        return "is empty"
    if not facts["png"]:
        return "is not a PNG file"
    if not facts["complete"]:
        return "is cut off (no end marker)"
    if facts["depth"] != 16:
        return "is %s bit, not 16 bit" % facts["depth"]
    if size and (facts["width"], facts["height"]) != tuple(size):
        return "is %sx%s, not %dx%d" % (facts["width"], facts["height"],
                                        size[0], size[1])
    if since is not None and facts["mtime"] < since - FILE_TIME_SLACK:
        return "was written before the export began"
    return None


class PhotoInputError(ValueError):
    """A value or choice the app will not send to Resolve."""


def is_photo_file(path):
    """Return True for a still photo file name."""
    return os.path.splitext(str(path))[1].lower() in PHOTO_EXTENSIONS


def album_name(now, taken):
    """Return a new album name not in ``taken``."""
    stem = "%s %s" % (ALBUM_STEM, now.strftime("%Y-%m-%d %H%M"))
    return _unique(stem, set(taken))


def album_only_name(now, taken):
    """Return a new "album only" album name not in ``taken``."""
    stem = "%s %s" % (ALBUM_ONLY_STEM, now.strftime("%Y-%m-%d %H%M"))
    return _unique(stem, set(taken))


def is_import_album(name):
    """True for an album the app made for imported photos (ALBUM_STEM)."""
    name = str(name or "")
    return name == ALBUM_STEM or name.startswith(ALBUM_STEM + " ")


def import_album_order(name):
    """Sort key of an import album's name: its date and time, then number.

    DRS does not list albums oldest first, so the name says which is newest.
    """
    rest = str(name or "")[len(ALBUM_STEM):].strip()
    number = 1
    if rest.endswith(")") and " (" in rest:
        rest, tail = rest.rsplit(" (", 1)
        number = int(tail[:-1]) if tail[:-1].isdigit() else 1
    return rest, number


def export_prefix(now, existing_files):
    """Return a file name prefix no file in the folder starts with."""
    stem = "DRS photo %s" % now.strftime("%Y-%m-%d %H%M%S")
    names = [str(n).lower() for n in existing_files]
    candidate, number = stem, 1
    while any(n.startswith(candidate.lower()) for n in names):
        number += 1
        candidate = "%s (%d)" % (stem, number)
    return candidate


def _unique(stem, taken):
    candidate, number = stem, 1
    while candidate in taken:
        number += 1
        candidate = "%s (%d)" % (stem, number)
    return candidate


def check_folder(folder):
    """Return the folder if it exists, else raise PhotoInputError."""
    if not folder or not os.path.isdir(folder):
        raise PhotoInputError("Choose an existing folder to export to.")
    return os.path.abspath(folder)
