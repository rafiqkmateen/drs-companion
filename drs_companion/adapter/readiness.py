"""Is DRS ready to be asked? Decided from DRS's own log, never by asking DRS.

Proven on real DRS (2026-12-04): any outside scriptapp call for "Resolve"
made while DRS is still starting makes DRS's own script link fail until DRS is
restarted. So nothing calls DRS until this says READY.

DRS writes ``davinci_resolve.log`` (it rolls to ``.log.1`` at about 2 MB,
sometimes just after a start's first line). Each start logs "Running
DaVinci Resolve"; DRS's script link is up when a later line says "Started
script server:" (11 to 40 seconds after on good starts). A start counts as
this run's only when it is no older than the DRS program's start time (read
from Windows; if that cannot be read, the moment DRS was first seen
running). READY comes SETTLE_SECONDS after the server line (a bare line
with no time counts when it follows this run's Running line). Otherwise
Companion asks anyway once DRS has run NO_SERVER_SECONDS (this run's
Running line is there but no server line), or GIVE_UP_SECONDS when the log
is unreadable or holds no line for this run (a run of hours, its lines
rolled out). A run found ready stays ready while its program runs, even
if a second copy of DRS is started.
"""

from __future__ import annotations

import ctypes
import os
import re
import sys
from datetime import datetime, timedelta

READY, STARTING, NOT_RUNNING = "ready", "starting", "not running"
STARTING_TEXT = ("DaVinci Resolve is starting. Companion connects by itself "
                 "once DRS is ready.")
SETTLE_SECONDS = 5
GIVE_UP_SECONDS = 120  # no line for this run, or no readable log
NO_SERVER_SECONDS = 600  # this run's Running line, no server line yet
START_SLACK_SECONDS = 2  # a Running line this much before the start counts
TAIL_BYTES = 256 * 1024
LOG_NAME = "davinci_resolve.log"
RUNNING_MARK = "Running DaVinci Resolve"
SERVER_MARK = "Started script server:"
_STAMP = re.compile(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)")
_PAGE = re.compile(r"Main view page is changed to (\d+)")
PROJECT_LIST_PAGE = 12


def log_folder(env):
    """Return DRS's log folder under %APPDATA%, or None."""
    base = (env or {}).get("APPDATA")
    if not base:
        return None
    return os.path.join(base, "Blackmagic Design", "DaVinci Resolve",
                        "Support", "logs")


def _tail(path, size):
    with open(path, "rb") as handle:
        handle.seek(0, os.SEEK_END)
        length = handle.tell()
        handle.seek(max(0, length - size))
        data = handle.read(size)
    text = data.decode("utf-8", errors="replace")
    if length > size:  # the first line is cut: drop it
        text = text.split("\n", 1)[1] if "\n" in text else ""
    return text


def read_log_tail(folder, tail_bytes=TAIL_BYTES):
    """Return the last ``tail_bytes`` of DRS's log, or None if unreadable.

    When the current log is shorter than that, the end of the rolled one
    (``.log.1``) comes first, so a start split by a roll is seen whole.
    """
    if not folder:
        return None
    current = os.path.join(folder, LOG_NAME)
    texts = []
    try:
        now = _tail(current, tail_bytes)
    except OSError:
        now = None
    if now is None or len(now.encode("utf-8")) < tail_bytes:
        try:
            older = _tail(current + ".1", tail_bytes -
                          len((now or "").encode("utf-8")))
            texts.append(older)
        except (OSError, ValueError):
            pass
    if now is not None:
        texts.append(now)
    if not texts:
        return None
    return "".join(t if t.endswith("\n") or not t else t + "\n"
                   for t in texts)


def _when(line):
    found = _STAMP.search(line)
    if not found:
        return None
    try:
        return datetime.strptime(found.group(1), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def last_main_page(text):
    """Return N of the last "Main view page is changed to N" line, or None.

    12 is DRS's project list (seen on 21.2, 2026-12-04).
    """
    found = None
    for line in (text or "").splitlines():
        hit = _PAGE.search(line)
        if hit:
            found = int(hit.group(1))
    return found


def decide(text, now, since):
    """READY or STARTING from the log ``text`` (None: unreadable).

    ``since`` is when this DRS run began (its start time, or when it was
    first seen running); None counts as now. With this run's "Running" line
    and no server line after it, DRS gets NO_SERVER_SECONDS; with no line
    for this run (or no readable log), GIVE_UP_SECONDS.
    """
    since = now if since is None else since
    age = now - since
    runs, servers, last = [], [], None
    for line in (text or "").splitlines():
        when = _when(line)
        if when is not None:
            last = when
        if RUNNING_MARK in line:
            if when is not None:
                runs.append(when)
        elif SERVER_MARK in line and (when or last) is not None:
            # A bare line takes the time of the line before it.
            servers.append(when or last)
    floor = since - timedelta(seconds=START_SLACK_SECONDS)
    runs = [r for r in runs if r >= floor]
    if not runs:  # no line for this run yet, or the log is unreadable
        return READY if age >= timedelta(seconds=GIVE_UP_SECONDS) \
            else STARTING
    began = max(runs)
    later = [s for s in servers if s >= began]
    if later:
        return READY if now >= min(later) + \
            timedelta(seconds=SETTLE_SECONDS) else STARTING
    return READY if age >= timedelta(seconds=NO_SERVER_SECONDS) \
        else STARTING


class DrsReadiness:
    """The check the adapter runs before any call to DRS.

    Every part can be replaced for tests: ``process_check`` (True, False or
    None for unknown), ``started_at`` (the DRS program's start time or
    None), ``read_log`` (the log's tail or None) and ``now``.
    """

    def __init__(self, process_check, started_at=None, read_log=None,
                 now=None, env=None):
        """Set up; ``started_at`` gives one start time or a list of them.

        By default the start times of every running Resolve.exe are read,
        and the log is read from %APPDATA% in ``env``.
        """
        self._process_check = process_check
        self._started_at = started_at or resolve_start_times
        folder = log_folder(os.environ if env is None else env)
        self._read_log = read_log or (lambda: read_log_tail(folder))
        self._now = now or datetime.now
        self._seen = None  # when DRS was first seen running this time
        self._ready_run = None  # the run already found ready (its start)

    def __call__(self):
        """Return READY, STARTING or NOT_RUNNING; never raises."""
        try:
            running = self._process_check()
        except Exception:  # noqa: BLE001 - unknown
            running = None
        now = self._now()
        if running is False:
            self._seen = self._ready_run = None
            return NOT_RUNNING
        if self._seen is None:
            self._seen = now
        try:
            started = self._started_at()
        except Exception:  # noqa: BLE001 - unknown start time
            started = None
        if isinstance(started, datetime):
            started = [started]
        times = [t for t in (started or ()) if isinstance(t, datetime)]
        if self._ready_run is not None and (
                self._ready_run in times or
                (not times and self._ready_run == self._seen)):
            # The run found ready still runs (a second copy started since
            # does not count): no log read.
            return READY
        run = max(times) if times else self._seen
        try:
            text = self._read_log()
        except Exception:  # noqa: BLE001 - unreadable log
            text = None
        answer = decide(text, now, run)
        self._ready_run = run if answer == READY else None
        return answer


# ----- the DRS program's start time (Windows; read only, starts nothing) --

_EPOCH_AS_FILETIME = 116444736000000000


def resolve_start_times(name="resolve.exe"):
    """Return when each running ``name`` started (local); [] if unknown.

    The check judges the newest unless a run already found ready still
    runs, so a left-over hung copy cannot make a fresh start look old (and
    so ready), and a second copy cannot end a working link.
    """
    if sys.platform != "win32":
        return []
    try:
        return _start_times_win(name.lower())
    except Exception:  # noqa: BLE001 - unknown
        return []


def _start_times_win(name):
    from ctypes import wintypes

    class Entry(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD),
                    ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t),
                    ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", wintypes.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.OpenProcess.restype = wintypes.HANDLE
    snapshot = kernel.CreateToolhelp32Snapshot(0x2, 0)  # processes
    if not snapshot or snapshot == wintypes.HANDLE(-1).value:
        return []
    pids = []
    try:
        entry = Entry()
        entry.dwSize = ctypes.sizeof(Entry)
        more = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            if entry.szExeFile.lower() == name:
                pids.append(entry.th32ProcessID)
            more = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)
    times = []
    for pid in pids:
        handle = kernel.OpenProcess(0x1000, False, pid)  # query limited
        if not handle:
            continue
        try:
            made, gone, k, u = (wintypes.FILETIME() for _ in range(4))
            if kernel.GetProcessTimes(handle, ctypes.byref(made),
                                      ctypes.byref(gone), ctypes.byref(k),
                                      ctypes.byref(u)):
                ticks = (made.dwHighDateTime << 32) | made.dwLowDateTime
                times.append(datetime.fromtimestamp(
                    (ticks - _EPOCH_AS_FILETIME) / 1e7))
        finally:
            kernel.CloseHandle(handle)
    return sorted(times)
