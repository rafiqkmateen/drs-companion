"""File choices: media to import and new file names."""

from __future__ import annotations

import os

VIDEO_EXTENSIONS = (".mp4", ".mov", ".mxf", ".avi", ".mkv", ".m4v", ".mts",
                    ".m2ts", ".braw", ".r3d", ".crm", ".webm")
PHOTO_EXTENSIONS = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".dng", ".heic",
                    ".heif", ".arw", ".cr2", ".cr3", ".nef", ".raf", ".bmp",
                    ".exr", ".dpx")
MEDIA_EXTENSIONS = VIDEO_EXTENSIONS + PHOTO_EXTENSIONS
# Import folder looks inside the folders of a folder with no media of its
# own: at most this many levels down and this many files (a drive or the
# user folder picked by mistake must not pour thousands into a project).
NESTED_MAX_DEPTH = 3
NESTED_MAX_FILES = 500
_HIDDEN = 0x2       # Windows file attributes: hidden,
_SYSTEM = 0x4       # system,
_REPARSE = 0x400    # and junction or link (never followed)


def media_files(folder, recursive=False):
    """Return the video and photo files in ``folder``, sorted by name.

    Low-resolution proxies (``.LRV``), subtitle files and audio are left out.
    """
    if not folder or not os.path.isdir(folder):
        return []
    found = []
    if recursive:
        for root, subdirs, names in os.walk(folder):
            subdirs.sort()
            found.extend(os.path.join(root, n) for n in names
                         if n.lower().endswith(MEDIA_EXTENSIONS))
    else:
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            if os.path.isfile(path) and \
                    name.lower().endswith(MEDIA_EXTENSIONS):
                found.append(path)
    found.sort(key=lambda p: (os.path.dirname(p).casefold(),
                              os.path.basename(p).casefold()))
    return found


def _enter(entry):
    """True for a plain folder that may be looked into (never raises)."""
    if entry.name.startswith((".", "$")):
        return False
    try:
        if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
            return False
        attributes = getattr(entry.stat(follow_symlinks=False),
                             "st_file_attributes", 0)
    except OSError:
        return False
    return not attributes & (_HIDDEN | _SYSTEM | _REPARSE)


def nested_media_files(folder, max_depth=None, max_files=None):
    """Return (media files in the folders inside ``folder``, over the cap).

    Looks at most ``max_depth`` levels down (NESTED_MAX_DEPTH) and stops
    once more than ``max_files`` (NESTED_MAX_FILES) are found, returning
    True for "over". Hidden and system folders, folders whose name starts
    with "." or "$", and junctions or links are never entered. Sorted as
    ``media_files`` sorts.
    """
    depth_cap = NESTED_MAX_DEPTH if max_depth is None else max_depth
    file_cap = NESTED_MAX_FILES if max_files is None else max_files
    found = []
    waiting = [(folder, 0)]
    while waiting:
        here, depth = waiting.pop(0)
        try:
            with os.scandir(here) as entries:
                entries = sorted(entries, key=lambda e: e.name.casefold())
        except OSError:
            continue
        for entry in entries:
            if entry.name.lower().endswith(MEDIA_EXTENSIONS):
                try:
                    plain_file = entry.is_file(follow_symlinks=False)
                except OSError:
                    plain_file = False
                if plain_file and depth > 0:
                    found.append(entry.path)
                    if len(found) > file_cap:
                        return found, True
            elif depth < depth_cap and _enter(entry):
                waiting.append((entry.path, depth + 1))
    found.sort(key=lambda p: (os.path.dirname(p).casefold(),
                              os.path.basename(p).casefold()))
    return found, False


def unique_file_path(folder, stem, extension, exists=os.path.exists):
    """Return a path in ``folder`` for ``stem`` + ``extension`` that is free.

    Adds `` (2)``, `` (3)``... to the name so nothing is overwritten.
    """
    candidate = os.path.join(folder, stem + extension)
    number = 2
    while exists(candidate):
        candidate = os.path.join(folder,
                                 "%s (%d)%s" % (stem, number, extension))
        number += 1
    return candidate
