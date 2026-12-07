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


def resolve_running(runner=subprocess.run):
    """Return True/False for "Resolve is running", or None if unknown."""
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
    return parse_tasklist(done.stdout)


def start_program(path):
    """Start ``path`` on its own, not tied to this app's window."""
    flags = 0
    if sys.platform == "win32":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | \
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([path], close_fds=True, creationflags=flags)
