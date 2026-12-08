"""Loading Resolve's scripting library and starting Resolve.

The real library is only loaded by ``load_script_module``; tests and picture
runs hand the adapter a fake module instead, so they never touch it.
Starting Resolve is likewise done through an injectable starter.
"""

from __future__ import annotations

import importlib
import os
import signal
import subprocess
import sys

from drs_companion import rescue
from drs_companion.adapter import readiness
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


def end_helpers(processes=None, kill=None):
    """End DRS's left-over render helpers, each by its own pid.

    Only a copy read as a helper is ended. Returns how many; never raises.
    """
    ended = 0
    try:
        found = (processes or readiness._processes_win)("resolve.exe")
    except Exception:  # noqa: BLE001 - unknown: nothing is ended
        return ended
    for pid, _, kind in found:
        if kind is True:
            try:
                (kill or os.kill)(pid, signal.SIGTERM)
                ended += 1
            except OSError:
                pass  # already gone, or not allowed
    return ended


def end_stale_helpers(processes=None, kill=None):
    """End render helpers older than every running DRS, by their own pid.

    Such a helper is left from an earlier run and stops the new DRS's
    script link. Ends nothing unless every copy was read in full and DRS
    itself runs. Returns how many; never raises.
    """
    try:
        found = (processes or readiness._processes_win)("resolve.exe")
    except Exception:  # noqa: BLE001 - unknown: nothing is ended
        return 0
    if any(made is None or kind is None for _, made, kind in found):
        return 0
    starts = [made for _, made, kind in found if kind is False]
    if not starts:
        return 0
    stale = [one for one in found
             if one[2] is True and one[1] < min(starts)]
    return end_helpers(processes=lambda name: stale, kill=kill)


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
