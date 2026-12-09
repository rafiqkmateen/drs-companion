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
running). DRS's render helper (a second Resolve.exe with -bgr, started at
the first render; it logs its own Running line, never a server line) is
not a start: when every copy was read, this run's line is its first
Running line, not the helper's later one, and with only helpers left DRS
is closed (NOT_RUNNING: nothing is asked, as that call hung on real DRS).
A copy not read in full keeps the old, waiting rule.
A helper older than DRS itself is left from an earlier run and stops the
new DRS's script link, so the real start ends it (tried on real DRS
21.2.1, 2026-12-07). Ended while DRS still starts, the server line follows
as usual; ended after DRS showed its first page, no line comes. With no
server line DRS is then never asked sooner than FREED_SECONDS after the
ending. 0.4.17: such a helper is ended only when its writes show it idle
(connection.RenderCopies); while one is held back (writing, unreadable or
not judged yet) DRS is not asked at all, however long it runs.
READY comes SETTLE_SECONDS after the server line (a bare line
with no time counts when it follows this run's Running line). Otherwise
Companion asks anyway once DRS has run NO_SERVER_SECONDS (this run's
Running line is there but no server line), or GIVE_UP_SECONDS when the log
is unreadable or holds no line for this run (a run of hours, its lines
rolled out). A run found ready stays ready while its program runs, even
if a second copy of DRS is started.
DRS's crash report window (Resolve.exe -reportCrash) is not DRS either: it
counts like a render helper, except that it is never ended. It holds the
old script server (fuscript.exe -s) alive; a new DRS then uses that one
and logs no server line (real DRS, 2026-12-08). So when every copy was
read, this run's Running line is there with no server line, its first
page is past and a script server older than this run runs, it is READY
(the real start wires that look; DRS is never asked to find out).
"""

from __future__ import annotations

import ctypes
import os
import re
import sys
from datetime import datetime, timedelta

from drs_companion import rescue

READY, STARTING, NOT_RUNNING = "ready", "starting", "not running"
STARTING_TEXT = ("DaVinci Resolve is starting. Companion connects by itself "
                 "once DRS is ready.")
SETTLE_SECONDS = 5
GIVE_UP_SECONDS = 120  # no line for this run, or no readable log
NO_SERVER_SECONDS = 600  # this run's Running line, no server line yet
START_SLACK_SECONDS = 2  # a Running line this much before the start counts
FREED_SECONDS = 60  # after ending a helper; real DRS answered at 45
PAGE_PAST_SECONDS = 10  # a first page this old: the server's turn is over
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


def decide(text, now, since, first=False):
    """READY or STARTING from the log ``text`` (None: unreadable).

    ``since`` is when this DRS run began (its start time, or when it was
    first seen running); None counts as now. With this run's "Running" line
    and no server line after it, DRS gets NO_SERVER_SECONDS; with no line
    for this run (or no readable log), GIVE_UP_SECONDS. This run's line is
    the last Running line since then, or with ``first`` (every Resolve.exe
    was read and ``since`` is a real start time) the first: a later one
    can then only be DRS's render helper's, or a copy already gone.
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
    began = min(runs) if first else max(runs)
    later = [s for s in servers if s >= began]
    if later:
        return READY if now >= min(later) + \
            timedelta(seconds=SETTLE_SECONDS) else STARTING
    return READY if age >= timedelta(seconds=NO_SERVER_SECONDS) \
        else STARTING


def server_state(text, since, now):
    """Return (has a server line, past its turn) for the run ``since``.

    Past its turn: DRS showed a page PAGE_PAST_SECONDS ago or more, and
    its server line, which follows the first page within seconds on a good
    start, is not there.
    """
    floor = since - timedelta(seconds=START_SLACK_SECONDS)
    server, paged, last = False, False, None
    for line in (text or "").splitlines():
        when = _when(line)
        if when is not None:
            last = when
        stamp = when or last
        if stamp is None or stamp < floor:
            continue
        if SERVER_MARK in line:
            server = True
        elif _PAGE.search(line) and \
                now - stamp >= timedelta(seconds=PAGE_PAST_SECONDS):
            paged = True
    return server, paged and not server


def has_running_line(text, since):
    """True when the log holds a Running line for the run ``since``."""
    floor = since - timedelta(seconds=START_SLACK_SECONDS)
    for line in (text or "").splitlines():
        when = _when(line)
        if RUNNING_MARK in line and when is not None and when >= floor:
            return True
    return False


def end_outcome(result):
    """(ended, held, unsure) from end_stale's answer: a count or a triple."""
    if isinstance(result, tuple):
        ended, held, unsure = (tuple(result) + (0, 0, 0))[:3]
        return int(ended or 0), int(held or 0), int(unsure or 0)
    return int(result or 0), 0, 0


def only_helpers(read):
    """True when every running copy was read and all are render helpers."""
    helpers = getattr(read, "helpers", 0)
    return getattr(read, "complete", False) is True and not read and \
        isinstance(helpers, int) and helpers > 0


def link_gone(runs, read):
    """True when the DRS a link was made with has surely gone.

    ``runs``: the start times of the copies running when it was made;
    ``read``: what runs now. Only helpers left, or every copy read in full
    and none of those still among them (closed, or opened again). A second
    copy never counts, and a copy not read in full keeps the link.
    """
    if only_helpers(read):
        return True
    if not runs or getattr(read, "complete", False) is not True:
        return False
    return not set(runs) & set(read)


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
        # The last look found only render helpers: DRS is surely closed.
        self.helpers_only = False
        # 0.4.17: the last look held back a helper older than DRS that may
        # still be writing a video (or could not be read): DRS is not asked
        # while it is there, and the page may offer "End it anyway?".
        self.copy_held = False
        # Ends helpers older than DRS; wired only by the real start. It
        # returns how many were ended, or (ended, held, unsure) (0.4.17).
        self.end_stale = None
        # run -> True when a script server older than it runs; wired
        # only by the real start.
        self.old_server = None
        self._freed = None  # (run, when) a stale helper was ended
        # The run a helper was last held back for (0.4.17, audit finding
        # 1): when that helper goes by itself, the wait after an ending
        # applies too.
        self._held_run = None

    def _read_times(self):
        try:
            return self._started_at()
        except Exception:  # noqa: BLE001 - unknown start time
            return None

    def _free(self, run, text, now):
        """End a helper left from an earlier run, unless DRS's link is up.

        Returns True when one was held back (it may still be writing, or
        is not judged yet): DRS is then not asked at all.
        """
        if server_state(text, run, now)[0]:
            return False
        try:
            ended, held, unsure = end_outcome(self.end_stale())
        except Exception:  # noqa: BLE001 - it stays
            ended, held, unsure = 0, 0, 0
        if ended:
            self._freed = (run, now)
        self.copy_held = held > 0
        return held > 0 or unsure > 0

    def _after_ending(self, run, text, now, first):
        """READY or STARTING once a stale helper was ended for ``run``."""
        server, past = server_state(text, run, now)
        if server:
            return decide(text, now, run, first=first)
        if now - self._freed[1] < timedelta(seconds=FREED_SECONDS):
            return STARTING
        return READY if past else decide(text, now, run, first=first)

    def _held_server(self, run, text, now, first):
        """True when a script server left from before ``run`` serves it.

        Only once this run's first page is past (never while DRS starts)
        and only with every copy read; a look that fails is no.
        """
        if self.old_server is None or not first or \
                server_state(text, run, now) != (False, True) or \
                not has_running_line(text, run):
            return False
        try:
            return self.old_server(run) is True
        except Exception:  # noqa: BLE001 - unknown: keep waiting
            return False

    def __call__(self):
        """Return READY, STARTING or NOT_RUNNING; never raises."""
        try:
            running = self._process_check()
        except Exception:  # noqa: BLE001 - unknown
            running = None
        now = self._now()
        self.helpers_only = self.copy_held = False
        if running is False:
            self.helpers_only = only_helpers(self._read_times())
            self._seen = self._ready_run = self._freed = None
            self._held_run = None
            return NOT_RUNNING
        if self._seen is None:
            self._seen = now
        started = self._read_times()
        complete = getattr(started, "complete", False) is True
        if only_helpers(started):
            # DRS itself is closed: never asked (the call hung on real DRS);
            # a fresh start is judged anew.
            self.helpers_only = True
            self._seen = self._ready_run = self._freed = None
            self._held_run = None
            return NOT_RUNNING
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
        if self.end_stale is not None and complete and times and \
                getattr(started, "helpers", 0) and \
                self._free(run, text, now):
            # 0.4.17: an older helper may still be writing. With it there
            # a call to DRS hung (0.4.14), so no fallback asks DRS either.
            self._ready_run = None
            self._held_run = run
            return STARTING
        if self._held_run is not None:
            if self._held_run == run and not complete:
                # Not read in full: the helper held back may still be
                # there, so it still counts as held.
                self.copy_held = True
                self._ready_run = None
                return STARTING
            if self._held_run == run and (
                    self._freed is None or self._freed[0] != run):
                # It went by itself (or no longer needs holding): DRS is
                # asked only after the wait as after an ending.
                self._freed = (run, now)
            self._held_run = None
        first = complete and bool(times)
        if self._freed is not None and self._freed[0] == run:
            answer = self._after_ending(run, text, now, first)
        else:
            answer = decide(text, now, run, first=first)
            if answer != READY and \
                    self._held_server(run, text, now, first):
                answer = READY
        self._ready_run = run if answer == READY else None
        return answer


# ----- the DRS program's start time (Windows; read only, starts nothing) --

_EPOCH_AS_FILETIME = 116444736000000000
CRASH_REPORT = "crash report"  # a copy's kind: not DRS, never ended


class StartTimes(list):
    """Start times, plus how they were read.

    ``complete``: every running copy was read in full (start time and
    command line). ``helpers``: how many were not DRS itself (render
    helpers, crash report windows; left out). A plain list, as tests give,
    is read as not complete.
    """

    def __init__(self, times=(), complete=False, helpers=0):
        """Keep ``times`` and how the processes were read."""
        super().__init__(times)
        self.complete = complete
        self.helpers = helpers


def resolve_start_times(name="resolve.exe"):
    """Return when each running ``name`` started (local); [] if unknown.

    The check judges the newest unless a run already found ready still
    runs, so a left-over hung copy cannot make a fresh start look old (and
    so ready), and a second copy cannot end a working link. DRS's render
    helper (a second Resolve.exe with the argument -bgr, started at the
    first render, seen on 21.2.1 on 2026-12-07) is not a DRS start and is
    left out; a copy whose command line cannot be read still counts.
    """
    if sys.platform != "win32":
        return []
    try:
        found = _processes_win(name.lower())
    except Exception:  # noqa: BLE001 - unknown
        return []
    other = (True, CRASH_REPORT)  # kinds that are not DRS itself
    helpers = sum(1 for _, _, kind in found if kind in other)
    times = sorted(made for _, made, kind in found
                   if kind not in other and made is not None)
    complete = all(kind in other or (kind is False and made is not None)
                   for _, made, kind in found)
    return StartTimes(times, complete=complete, helpers=helpers)


def _is_helper(command_line):
    """True when the first argument is -bgr, CRASH_REPORT for DRS's crash
    report window; False for DRS itself; None when unreadable."""
    if command_line is None:
        return None
    if rescue.is_crash_report(command_line):
        return CRASH_REPORT
    # Only as the first argument (as seen): a project path holding " -bgr "
    # must not make a real DRS look like a helper.
    return rescue.first_argument(command_line) == "-bgr"


def _processes_win(name, classify=None):
    """Return (pid, start time or None, helper True/False/None) each.

    ``classify`` reads the kind from a command line (None when it cannot
    be read); by default _is_helper.
    """
    classify = classify or _is_helper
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
        raise OSError("no process snapshot")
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
    found = []
    for pid in pids:
        handle = kernel.OpenProcess(0x1000, False, pid)  # query limited
        if not handle:
            found.append((pid, None, None))
            continue
        try:
            made, gone, k, u = (wintypes.FILETIME() for _ in range(4))
            when = None
            if kernel.GetProcessTimes(handle, ctypes.byref(made),
                                      ctypes.byref(gone), ctypes.byref(k),
                                      ctypes.byref(u)):
                ticks = (made.dwHighDateTime << 32) | made.dwLowDateTime
                when = datetime.fromtimestamp(
                    (ticks - _EPOCH_AS_FILETIME) / 1e7)
            try:
                kind = classify(rescue.command_line(handle))
            except Exception:  # noqa: BLE001 - unreadable: it counts
                kind = None
            found.append((pid, when, kind))
        finally:
            kernel.CloseHandle(handle)
    return found
