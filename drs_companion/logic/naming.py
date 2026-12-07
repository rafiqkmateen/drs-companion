"""New, unique names, so nothing existing is ever overwritten."""

from __future__ import annotations

import os
import re

TIMELINE_LABELS = {
    "drone": "Drone Edit",
    "photo": "Photo Copy",
}
_BAD_PROJECT_CHARS = '\\/:*?"<>|'
# The name DRS gives a project that was never saved; DRS 21.2.1.7 refused
# to create a project called "Untitled Project" (a test PC, 2026-12-04).
_DRS_UNTITLED = re.compile(r"untitled project( \d+)?", re.IGNORECASE)


def unique_name(base, existing):
    """Return ``base``, or ``base (2)``, ``base (3)``... not yet taken."""
    taken = {str(name).casefold() for name in existing}
    if base.casefold() not in taken:
        return base
    number = 2
    while ("%s (%d)" % (base, number)).casefold() in taken:
        number += 1
    return "%s (%d)" % (base, number)


def timeline_name(kind, when):
    """Return the base name for a new timeline.

    For example ``DRS Drone Edit 2026-11-27 0914``.
    """
    return "DRS %s %s" % (TIMELINE_LABELS[kind],
                          when.strftime("%Y-%m-%d %H%M"))


def check_project_name(text):
    """Return (clean name, None) or (None, plain problem) for a new project."""
    name = (text or "").strip()
    if not name:
        return None, "Type a name for the new project."
    if any(ch in _BAD_PROJECT_CHARS for ch in name):
        return None, "A project name cannot contain any of %s" % \
            " ".join(_BAD_PROJECT_CHARS)
    if len(name) > 200:
        return None, "That project name is too long."
    if _DRS_UNTITLED.fullmatch(name):
        return None, ("%s is the name DRS gives a project that was never "
                      "saved, so DRS will not make a project with it. Type "
                      "another name. Nothing was changed." % name)
    return name, None


def unique_render_name(folder, base, extensions=None, also_taken=()):
    """Return a render name (Resolve's CustomName) not used in ``folder``.

    A name is taken, ignoring case, when a file in the folder (only files
    with one of ``extensions`` when given) carries it as a whole name:
    the file's name without its extension is the name, or the name joined
    to Resolve's own parts by "_" (Resolve writes ``<name>_V1-0001.mp4``,
    ``<name>_00000000.png`` or ``V1-0001_<name>_00000000.tif``, and
    replaces a file of the same name). A name merely found inside another
    one ("Film" in "Film (2)_V1-0001.mp4") is not taken. Names in
    ``also_taken`` (already tried) are taken too.
    """
    try:
        existing = os.listdir(folder)
    except OSError:
        existing = []
    wanted = {e.casefold() for e in extensions} if extensions else None
    stems = [os.path.splitext(n)[0].casefold() for n in existing
             if wanted is None or os.path.splitext(n)[1].casefold() in wanted]
    tried = {str(n).casefold() for n in also_taken}

    def carries(stem, folded):
        # A still render can end in its 8-digit frame number with no "_".
        return bool(re.fullmatch(
            r"(?:.*_)?%s(?:\d{8}|_.*)?" % re.escape(folded), stem, re.DOTALL))

    def taken(name):
        folded = name.casefold()
        return folded in tried or any(carries(s, folded) for s in stems)

    if not taken(base):
        return base
    number = 2
    while taken("%s (%d)" % (base, number)):
        number += 1
    return "%s (%d)" % (base, number)
