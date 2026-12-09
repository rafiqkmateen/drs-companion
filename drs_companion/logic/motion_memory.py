"""What Plan cuts has read from each video, kept between runs.

Kept in motion_memory.json beside Companion's settings, so a practice run
keeps its own copy in its sandbox. A video is looked up by its full path,
its size and its modified time: a changed file is read again. The file
trims itself, so it never grows without end:

* a video that is gone or changed is dropped, but only while its drive is
  plugged in (a drive that is not there may come back);
* network paths are never looked at (an offline share can hang for many
  seconds); they are only aged out;
* anything not used for MAX_AGE_DAYS is dropped;
* past MAX_VIDEOS, the least recently used are dropped.

An unreadable file, or one written for another way of reading, starts
empty and is written over (no copies are kept aside). Nothing here talks
to DRS.
"""

from __future__ import annotations

import datetime
import json
import os
import sys

from drs_companion.logic.motion import build_command

FILE_NAME = "motion_memory.json"
TEMP_NAME = FILE_NAME + ".tmp"
FORMAT = 1
MAX_VIDEOS = 300
MAX_AGE_DAYS = 90
# Drive states (see drive_state).
PRESENT = "present"
ABSENT = "absent"
NETWORK = "network"
# The way videos are read (ffmpeg's command without the file): a reading
# made another way is not used.
METHOD = " ".join(build_command("ffmpeg", "<video>")[1:])
_DRIVE_REMOTE = 4       # GetDriveTypeW: a network drive
_DRIVE_NO_ROOT_DIR = 1  # GetDriveTypeW: no such drive


def key(path):
    """Return the form a video's path is kept under."""
    return os.path.normcase(os.path.normpath(str(path)))


def file_facts(path):
    """Return (size, modified time in ns) of ``path``, or None."""
    try:
        info = os.stat(path)
    except (OSError, ValueError):
        return None
    return (info.st_size, info.st_mtime_ns)


def drive_state(path):
    """Return PRESENT, ABSENT or NETWORK for the drive of ``path``.

    Decided without opening the drive: a network path or mapped network
    letter is NETWORK (never looked at), a letter with no drive is ABSENT.
    """
    text = str(path)
    if text.startswith(("\\\\", "//")):
        return NETWORK
    drive = os.path.splitdrive(text)[0]
    if not drive:
        return PRESENT
    root = drive + "\\"
    if sys.platform == "win32":
        try:
            import ctypes
            kind = ctypes.windll.kernel32.GetDriveTypeW(root)
        except Exception:  # noqa: BLE001 - unknown: treat as network
            return NETWORK
        if kind == _DRIVE_REMOTE:
            return NETWORK
        if kind == _DRIVE_NO_ROOT_DIR:
            return ABSENT
        return PRESENT if os.path.exists(root) else ABSENT
    return PRESENT if os.path.exists(root) else ABSENT


def _day(text):
    try:
        return datetime.date.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def _entry(raw):
    """Return a checked entry, or None for a bad one."""
    if not isinstance(raw, dict):
        return None
    size, mtime, used = raw.get("size"), raw.get("mtime_ns"), raw.get("used")
    samples, path = raw.get("samples"), raw.get("path")
    if not (isinstance(path, str) and path and
            isinstance(size, int) and isinstance(mtime, int) and
            not isinstance(size, bool) and _day(used) and
            isinstance(samples, list) and samples):
        return None
    clean = []
    for pair in samples:
        if not (isinstance(pair, list) and len(pair) == 2 and
                all(isinstance(n, (int, float)) and
                    not isinstance(n, bool) for n in pair)):
            return None
        clean.append([float(pair[0]), float(pair[1])])
    return {"path": path, "size": size, "mtime_ns": mtime, "used": used,
            "samples": clean}


class MotionMemory:
    """The readings kept in one motion_memory.json file."""

    def __init__(self, path, stat=None, drive_state=None, today=None):
        """Read ``path`` (None: keep nothing on disk).

        ``stat(path)`` gives (size, mtime_ns) or None, ``drive_state(path)``
        gives PRESENT, ABSENT or NETWORK, and ``today()`` the date; all can
        be replaced for tests and the practice run.
        """
        self.path = path
        self._stat = stat or file_facts
        self._drive_state = drive_state or globals()["drive_state"]
        self._today = today or datetime.date.today
        self.videos = self._load()

    def _load(self):
        if not self.path:
            return {}
        try:
            with open(self.path, encoding="utf-8-sig") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict) or data.get("format") != FORMAT or \
                data.get("method") != METHOD or \
                not isinstance(data.get("videos"), dict):
            return {}
        videos = {}
        for name, raw in data["videos"].items():
            entry = _entry(raw)
            if isinstance(name, str) and entry is not None:
                videos[name] = entry
        return videos

    def lookup(self, path):
        """Return the kept samples of ``path`` if it is unchanged, else None.

        A reading that is used is marked as used today.
        """
        entry = self.videos.get(key(path))
        if entry is None:
            return None
        facts = self._stat(entry["path"])
        if facts is None or tuple(facts) != (entry["size"],
                                             entry["mtime_ns"]):
            return None
        entry["used"] = self._today().isoformat()
        return [(s, score) for s, score in entry["samples"]]

    def facts(self, path):
        """Return (size, modified time) of ``path`` now, or None."""
        facts = self._stat(path)
        return None if facts is None else tuple(facts)

    def add(self, path, samples, before=None):
        """Keep the samples read from ``path``; True if kept.

        ``before`` is facts() taken before the reading began: when given,
        the reading is kept only if the file's size and time are still
        the same (a file still being copied is read again next time).
        Nothing is kept for a file that cannot be looked at.
        """
        facts = self.facts(path)
        if facts is None or not samples:
            return False
        if before is not None and tuple(before) != facts:
            return False
        self.videos[key(path)] = {
            "path": str(path), "size": int(facts[0]),
            "mtime_ns": int(facts[1]),
            "used": self._today().isoformat(),
            "samples": [[round(float(s), 3), round(float(score), 6)]
                        for s, score in samples]}
        self._cap()
        return True

    def prune(self):
        """Drop old, gone and changed readings, then keep the newest."""
        oldest = self._today() - datetime.timedelta(days=MAX_AGE_DAYS)
        states = {}
        for name in list(self.videos):
            entry = self.videos[name]
            used = _day(entry["used"])
            if used is None or used < oldest:
                del self.videos[name]
                continue
            path = entry["path"]
            drive = os.path.splitdrive(path)[0].upper() or path[:2]
            if drive not in states:
                states[drive] = NETWORK if path.startswith(("\\\\", "//")) \
                    else self._drive_state(path)
            if states[drive] != PRESENT:
                continue  # a network or missing drive: aged out only
            facts = self._stat(path)
            if facts is None or tuple(facts) != (entry["size"],
                                                 entry["mtime_ns"]):
                del self.videos[name]
        self._cap()

    def _cap(self):
        if len(self.videos) <= MAX_VIDEOS:
            return
        order = sorted(self.videos, key=lambda n: self.videos[n]["used"])
        for name in order[:len(self.videos) - MAX_VIDEOS]:
            del self.videos[name]

    def save(self):
        """Write the file safely; return a problem text or ''.

        A new file is written first, then it replaces the old one.
        """
        if not self.path:
            return ""
        temp = self.path + ".tmp"  # TEMP_NAME beside Companion
        data = {"format": FORMAT, "method": METHOD, "videos": self.videos}
        try:
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(data, handle, separators=(",", ":"))
            os.replace(temp, self.path)
        except OSError as error:
            return str(error)
        return ""
