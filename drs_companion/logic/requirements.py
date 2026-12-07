"""Which DRS Companion may use, and whether a release tag is newer.

Pure decisions: no Resolve, no network. Companion works only with
DaVinci Resolve Studio 21.2 or newer; anything else, or an answer that
cannot be read, is blocked (fail closed).
"""

from __future__ import annotations

import re

MIN_DRS_VERSION = (21, 2)  # the oldest DRS Companion is made for
NEEDED_TEXT = "DaVinci Resolve Studio 21.2 or newer"
# While DRS does not qualify, only these actions are taken: check again
# (Refresh and Try again) and Close Companion.
BLOCKED_ALLOWED = ("refresh", "quit")
BLOCKED_REFUSED_TEXT = ("Companion cannot be used with this DaVinci "
                        "Resolve: it needs %s. Only Try again and Close "
                        "Companion work. If DRS has crashed or is not "
                        "answering, close it, then press Launch DRS."
                        % NEEDED_TEXT)
# After such a DRS has closed (or while it starts again), until one that
# qualifies answers: these too, so a newer DRS can be opened.
UNPROVEN_ALLOWED = BLOCKED_ALLOWED + ("launch_resolve",)
UNPROVEN_REFUSED_TEXT = ("Companion cannot be used yet: the last DaVinci "
                         "Resolve it saw was not %s. Only Launch DRS, Try "
                         "again and Close Companion work until one that is "
                         "answers." % NEEDED_TEXT)
UNCLEAR_WHY = "it may have crashed or not be answering"
_NUMBER = re.compile(r"[0-9]{1,6}")
_TAG = re.compile(r"v([0-9]{1,6})\.([0-9]{1,6})\.([0-9]{1,6})")


def version_numbers(version):
    """Return the first two whole numbers of "21.2.1.7", or None."""
    if not isinstance(version, str):
        return None
    parts = version.strip().split(".")
    if len(parts) < 2 or not all(_NUMBER.fullmatch(p) for p in parts[:2]):
        return None
    return (int(parts[0]), int(parts[1]))


def drs_qualifies(version, studio):
    """True only for Studio (``studio`` exactly True), 21.2 or newer."""
    numbers = version_numbers(version)
    return studio is True and numbers is not None and \
        numbers >= MIN_DRS_VERSION


def have_text(product, version, studio):
    """Say in plain words which DRS answered (for the blocked screen)."""
    shown = version.strip() if version_numbers(version) else ""
    if shown and studio is True:
        return "DaVinci Resolve Studio %s" % shown
    if shown and studio is False:
        return "DaVinci Resolve %s (the free version, not Studio)" % shown
    # A DRS that has crashed but still runs answers like this too.
    if shown:
        return ("DaVinci Resolve %s, but DRS did not say whether it is "
                "Studio (%s)" % (shown, UNCLEAR_WHY))
    if studio is True:
        return ("DaVinci Resolve Studio, but DRS did not say which version "
                "it is (%s)" % UNCLEAR_WHY)
    if studio is False:
        return ("DaVinci Resolve, the free version (not Studio); DRS did "
                "not say which version it is")
    return ("DRS did not say which version it is, or whether it is "
            "Studio (%s)" % UNCLEAR_WHY)


def readable(version, studio):
    """True when both the version and the Studio answer could be read."""
    return version_numbers(version) is not None and \
        isinstance(studio, bool)


def newer_version(tag, current):
    """Return "X.Y.Z" when ``tag`` is exactly vX.Y.Z and newer, else None.

    ``current`` is this Companion's version ("0.4.11"). Any other tag
    shape (a suffix, a space, a missing part) counts as nothing newer.
    """
    if not isinstance(tag, str):
        return None
    found = _TAG.fullmatch(tag)
    mine = _TAG.fullmatch("v" + str(current))
    if not found or not mine:
        return None
    theirs = tuple(int(n) for n in found.groups())
    if theirs <= tuple(int(n) for n in mine.groups()):
        return None
    return "%d.%d.%d" % theirs
