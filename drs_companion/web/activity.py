"""The activity file: each activity line, with date and time, on disk.

Lines are handed to one background writer thread, so the app never waits
for the disk. The file sits in the folder that holds config.json; over
LIMIT_BYTES it becomes the one rolled-over copy, replacing the older one.
A write that fails is dropped without a word: it never stops the app.
"""

from __future__ import annotations

import os
import queue
import threading

FILE_NAME = "DRS_Companion.activity.log"
PREVIOUS_NAME = "DRS_Companion.activity.previous.log"
LIMIT_BYTES = 1024 * 1024
_FLUSH = object()


class ActivityFile:
    """Appends activity lines to FILE_NAME in ``folder``."""

    def __init__(self, folder):
        """Write into ``folder`` (never created here)."""
        self.path = os.path.join(folder, FILE_NAME)
        self.previous = os.path.join(folder, PREVIOUS_NAME)
        self._queue = queue.Queue()
        self._thread = None
        self._start = threading.Lock()

    def add(self, when, text):
        """Queue one line; never raises, never waits for the disk."""
        try:
            line = "%s  %s\n" % (when.strftime("%Y-%m-%d %H:%M:%S"), text)
            self._queue.put(line)
            self._ensure_thread()
        except Exception:  # noqa: BLE001 - the file is never worth a stop
            pass

    def flush(self, timeout=3.0):
        """Wait up to ``timeout`` seconds until queued lines are written."""
        done = threading.Event()
        self._queue.put((_FLUSH, done))
        self._ensure_thread()
        return done.wait(timeout)

    def _ensure_thread(self):
        with self._start:
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, daemon=True,
                                                name="activity-file")
                self._thread.start()

    def _run(self):
        while True:
            item = self._queue.get()
            if isinstance(item, tuple) and item and item[0] is _FLUSH:
                item[1].set()
                continue
            try:
                self.write_line(item)
            except Exception:  # noqa: BLE001 - dropped, the app goes on
                pass

    def write_line(self, line):
        """Append ``line``, rolling the file over past LIMIT_BYTES first."""
        try:
            if os.path.getsize(self.path) > LIMIT_BYTES:
                os.replace(self.path, self.previous)
        except OSError:
            pass
        with open(self.path, "a", encoding="utf-8",
                  errors="replace") as handle:
            handle.write(line)
