"""Loading Resolve's scripting library and starting Resolve.

The real library is only loaded by ``load_script_module``; tests and picture
runs hand the adapter a fake module instead, so they never touch it.
Starting Resolve is likewise done through an injectable starter.
"""

from __future__ import annotations

import importlib
import os
import subprocess
import sys
import threading
import time
from collections import namedtuple

from drs_companion import rescue
from drs_companion.adapter import readiness
from drs_companion.adapter.process_handle import CopyHandle
from drs_companion.logic import paths


def load_script_module(env=None):
    """Import Resolve's ``DaVinciResolveScript`` module and return it.

    Uses the locations Resolve's README gives for external Python, built
    from environment variables. Raises ImportError or OSError on failure.
    """
    env = os.environ if env is None else env
    modules = paths.resolve_script_modules(env)
    library = paths.resolve_script_lib(env)
    if not modules or not library:
        raise ImportError("Resolve's scripting folders could not be worked "
                          "out on this computer.")
    os.environ.setdefault("RESOLVE_SCRIPT_API", os.path.dirname(modules))
    os.environ.setdefault("RESOLVE_SCRIPT_LIB", library)
    if modules not in sys.path:
        sys.path.append(modules)
    return importlib.import_module("DaVinciResolveScript")


def parse_tasklist(text):
    """Return True when ``tasklist`` output lists Resolve.exe."""
    return "resolve.exe" in (text or "").lower()


def resolve_running(runner=subprocess.run, copies=None):
    """Return True/False for "Resolve is running", or None if unknown.

    DRS's left-over render helper alone does not count: DRS is closed.
    """
    if sys.platform != "win32":
        return None
    try:
        done = runner(["tasklist", "/FI", "IMAGENAME eq Resolve.exe", "/NH"],
                      capture_output=True, text=True, timeout=20,
                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW",
                                            0))
    except (OSError, subprocess.SubprocessError):
        return None
    if getattr(done, "returncode", 0) != 0:
        return None  # tasklist itself failed: unknown, not "gone"
    listed = parse_tasklist(done.stdout)
    if listed:
        try:
            read = (copies or readiness.resolve_start_times)()
            if readiness.only_helpers(read):
                return False
        except Exception:  # noqa: BLE001 - doubt: it counts
            pass
    return listed


# ----- 0.4.17: is a left-over render copy still writing? (item 22) -----
#
# This replaces end_helpers and end_stale_helpers (0.4.13, 0.4.14), which
# ended every such copy by its id without looking. Before a render copy
# (Resolve.exe -bgr) is ended on Companion's own, its bytes-written count
# (Windows) is read at each look, at least IDLE_GAP_SECONDS apart. Nothing
# sleeps for that: each copy's last reading is kept, by its id and start
# time, and compared at the next look (the DRS watch, the start-up check
# and the Close DRS watch all look). A copy is ended only through the
# handle held since its first reading, so a reused id is never ended.

IDLE_GAP_SECONDS = 3.0
# Two readings further apart than this are too old to compare: start again.
MAX_GAP_SECONDS = 30.0
# THE IDLE RULE (audit finding 2): a copy counts as idle only after
# IDLE_GAPS gaps in a row in which it wrote no more than IDLE_GROWTH bytes.
# Measured on real DRS Studio 21.2.1 (2026-12-09, six renders, 3 s gaps):
# while writing, about 255 to 277 MB a gap and never 0; at a render's start
# 6 to 12 s of 0 to 48 KB gaps, with one exact-zero gap right before
# writing began (never two in a row); an idle copy wrote exactly 0 every
# gap. So: three gaps (about 9 s) of no growth at all. Change these two
# numbers only; RenderCopies takes them as ``gaps`` and ``growth``.
IDLE_GAPS = 3
IDLE_GROWTH = 0
IDLE, WRITING, UNSURE, UNREADABLE, GONE = (
    "idle", "writing", "unsure", "unreadable", "gone")
# ended: copies ended now; held: writing, unreadable or would not end;
# unsure: one reading only so far.
Outcome = namedtuple("Outcome", "ended held unsure")
NOTHING = Outcome(0, 0, 0)
Copy = namedtuple("Copy", "pid made state")
Look = namedtuple("Look", "copies starts complete")


class RenderCopies:
    """Watches DRS's left-over render copies; never sleeps, never raises.

    ``processes`` lists (pid, start time, kind) as readiness._processes_win
    does; ``opener(pid, made)`` gives a CopyHandle; ``clock`` counts
    seconds. Shared by the worker, the DRS watch, the Close DRS watch and
    the screen: one lock, and each call is quick.
    """

    def __init__(self, processes=None, opener=None, clock=None,
                 gap=IDLE_GAP_SECONDS, max_gap=MAX_GAP_SECONDS,
                 gaps=IDLE_GAPS, growth=IDLE_GROWTH):
        """Set up; nothing is read until the first look."""
        self._processes = processes or (
            lambda: readiness._processes_win("resolve.exe"))
        self._open = opener or CopyHandle
        self._clock = clock or time.monotonic
        self._gap, self._max_gap = gap, max_gap
        self._gaps, self._growth = gaps, growth
        self._lock = threading.Lock()
        # (pid, made) -> [handle, (bytes, when), state, quiet gaps in a row]
        self._seen = {}
        self._allowed = set()  # held copies the person said Yes to

    def look(self):
        """Read every render copy once; a Look, or None when unreadable."""
        with self._lock:
            return self._look()

    def _look(self):
        try:
            found = list(self._processes())
        except Exception:  # noqa: BLE001 - not known
            return None
        now, keys, copies = self._clock(), set(), []
        for pid, made, kind in found:
            if kind is not True or made is None:
                continue
            key = (pid, made)
            keys.add(key)
            entry = self._seen.get(key)
            if entry is None:
                try:
                    handle = self._open(pid, made)
                except Exception:  # noqa: BLE001 - unreadable
                    handle = None
                entry = self._seen[key] = [handle, None, UNSURE, 0]
            self._read(entry, now)
            if entry[2] != GONE:
                copies.append(Copy(pid, made, entry[2]))
        for key in [k for k in self._seen if k not in keys]:
            self._drop(key)
        starts = [made for _, made, kind in found if kind is False]
        complete = not any(made is None or kind is None
                           for _, made, kind in found)
        return Look(copies, starts, complete)

    def _read(self, entry, now):
        handle = entry[0]
        try:
            if handle is None:
                entry[2] = UNREADABLE
                return
            if handle.gone():
                entry[2] = GONE
                return
            written = handle.written()
        except Exception:  # noqa: BLE001 - unreadable
            written = None
        if written is None:
            entry[1], entry[2], entry[3] = None, UNREADABLE, 0
            return
        last = entry[1]
        if last is None or now - last[1] > self._max_gap:
            entry[1], entry[2], entry[3] = (written, now), UNSURE, 0
            return
        if now - last[1] < self._gap:
            return  # too close to tell: the last answer stands
        entry[1] = (written, now)
        if written - last[0] > self._growth:
            entry[2], entry[3] = WRITING, 0
            return
        entry[3] += 1
        if entry[3] >= self._gaps:
            entry[2] = IDLE
        elif entry[2] != WRITING:
            entry[2] = UNSURE  # one quiet gap only: not known yet

    def _drop(self, key):
        entry = self._seen.pop(key, None)
        self._allowed.discard(key)
        if entry is not None and entry[0] is not None:
            try:
                entry[0].close()
            except Exception:  # noqa: BLE001 - nothing more to do
                pass

    def _end(self, copies, force=False):
        ended = held = unsure = 0
        for copy in copies:
            key = (copy.pid, copy.made)
            if force or key in self._allowed or copy.state == IDLE:
                handle = self._seen[key][0]
                try:
                    done = handle is not None and handle.terminate()
                except Exception:  # noqa: BLE001 - it stays
                    done = False
                if done:
                    ended += 1
                    self._allowed.discard(key)
                else:
                    held += 1
            elif copy.state == UNSURE:
                unsure += 1
            else:
                held += 1
        return Outcome(ended, held, unsure)

    def end_helpers(self, force=False):
        """End render copies once DRS itself has gone (Launch, Close DRS).

        Only an idle copy, unless ``force`` (the person said "End it
        anyway?"). Returns an Outcome.
        """
        with self._lock:
            look = self._look()
            if look is None:
                return NOTHING
            return self._end(look.copies, force)

    def end_stale(self):
        """End render copies older than every running DRS (start-up check).

        Only an idle one, or one the person said Yes to (allow_held).
        Nothing unless every copy was read in full and DRS itself runs.
        """
        with self._lock:
            look = self._look()
            if look is None or not look.complete or not look.starts:
                return NOTHING
            first = min(look.starts)
            return self._end([c for c in look.copies if c.made < first])

    def allow_held(self):
        """The person said Yes: the older copies held now may be ended.

        Only copies older than every running DRS (never DRS's own render
        copy), only those there at this moment, whatever their reading
        (writing, unreadable or not known yet), and only those with a held
        handle (one without can never be ended). Returns how many may now
        be ended; 0 when none can.
        """
        with self._lock:
            look = self._look()
            if look is None or not look.complete or not look.starts:
                self._allowed = set()
                return 0
            first = min(look.starts)
            self._allowed = {(c.pid, c.made) for c in look.copies
                             if c.made < first and
                             self._seen[(c.pid, c.made)][0] is not None}
            return len(self._allowed)

    def spare_pids(self):
        """Ids of render copies that are not surely idle (a fresh look)."""
        with self._lock:
            look = self._look()
            if look is None:
                return set()
            return {c.pid for c in look.copies if c.state != IDLE}


def end_drs_sparing(copies, end=None, listing=None):
    """Close DRS's force-end: rescue.end_drs, sparing a busy render copy.

    A render copy that is not surely idle (``copies``: RenderCopies) is
    left out of the list ended. If the list cannot be read while such a
    copy is there, nothing is ended; otherwise it is as end_drs.
    """
    spare = copies.spare_pids()
    listing = listing or rescue.resolve_copies

    def found():
        try:
            listed = list(listing())
        except Exception:  # noqa: BLE001 - see below
            if spare:
                return []
            raise
        return [(pid, report) for pid, report in listed if pid not in spare]
    return (end or rescue.end_drs)(copies=found)


def _is_script_server(command_line):
    """True when the first argument is -s (a script server); None when
    the command line cannot be read."""
    if command_line is None:
        return None
    return rescue.first_argument(command_line) == "-s"


def older_script_server(run, processes=None):
    """True when a script server (fuscript.exe -s) older than ``run`` runs.

    DRS's crash report window keeps the old one alive and a new DRS uses
    it (real DRS, 2026-12-08). A process or command line that cannot be
    read does not count. Never raises.
    """
    try:
        found = (processes or readiness._processes_win)(
            "fuscript.exe", _is_script_server)
        return any(kind is True and made is not None and made < run
                   for _, made, kind in found)
    except Exception:  # noqa: BLE001 - unknown: no
        return False


def start_program(path):
    """Start ``path`` on its own, not tied to this app's window."""
    flags = 0
    if sys.platform == "win32":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | \
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([path], close_fds=True, creationflags=flags)
