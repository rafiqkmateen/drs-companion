"""Did DRS crash while Companion closed it? Read from DRS's log folder only.

Seen on real DRS (0.4.6 tests): a DRS that crashes as it quits writes
"CRASH DUMP" into ResolveDebug.txt, then a .dmp file there about a second
later (sometimes none), and hangs. Only what is written after the baseline
(taken before Close DRS asks DRS to quit) counts. Any doubt gives None, and
Companion then waits as long as it always has.
"""

from __future__ import annotations

import os

DEBUG_NAME = "ResolveDebug.txt"
MARKER = b"CRASH DUMP"
READ_LIMIT = 4 * 1024 * 1024  # new bytes read at most


class CrashRecord:
    """Reads DRS's crash record in ``folder`` (readiness.log_folder)."""

    def __init__(self, folder):
        """Set up; nothing is read yet."""
        self._folder = folder

    def _dumps(self):
        return {name for name in os.listdir(self._folder)
                if name.lower().endswith(".dmp")}

    def baseline(self):
        """Return (ResolveDebug.txt size, .dmp names) now, or None."""
        try:
            size = os.path.getsize(os.path.join(self._folder, DEBUG_NAME))
            return size, frozenset(self._dumps())
        except (OSError, TypeError):
            return None

    def look(self, base):
        """Return (marker written since ``base``, {new .dmp: size}) or None.

        None when in doubt: no baseline, the file missing, unreadable or
        smaller than at the baseline.
        """
        if base is None:
            return None
        size, old = base
        try:
            with open(os.path.join(self._folder, DEBUG_NAME), "rb") as handle:
                handle.seek(0, os.SEEK_END)
                if handle.tell() < size:
                    return None
                handle.seek(size)
                marker = MARKER in handle.read(READ_LIMIT)
            dumps = {name: os.path.getsize(os.path.join(self._folder, name))
                     for name in self._dumps() - old}
        except (OSError, TypeError):
            return None
        return marker, dumps
