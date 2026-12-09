"""A held handle on one Resolve.exe, for the render copy check (Windows).

0.4.17 (item 22). Kept apart from connection.py because it asks Windows,
never Resolve: the adapter's own checks read connection.py for Resolve
calls. It reads a process's start time and bytes written, can tell when
it has exited, and ends that one process through the held handle.
"""

from __future__ import annotations

import sys
from datetime import datetime

from drs_companion.adapter import readiness


class CopyHandle:
    """A handle on one Resolve.exe, opened once and held (Windows).

    ``missing``: there is no such process, or the id now belongs to a
    process started at another time (the copy has gone).
    """

    # PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_TERMINATE | SYNCHRONIZE
    ACCESS = 0x1000 | 0x0001 | 0x00100000
    NO_SUCH_PROCESS = 87  # ERROR_INVALID_PARAMETER from OpenProcess

    def __init__(self, pid, made):
        """Open the handle and check the start time ``made`` through it."""
        self.handle, self.missing, self._kernel = None, False, None
        if sys.platform != "win32":
            return
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL,
                                       wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE,
                                               wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel.TerminateProcess.restype = wintypes.BOOL
        kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + \
            [ctypes.c_void_p] * 4
        kernel.GetProcessIoCounters.argtypes = [wintypes.HANDLE,
                                                ctypes.c_void_p]
        self._kernel = kernel
        try:
            handle = kernel.OpenProcess(self.ACCESS, False, int(pid))
        except (OSError, ValueError, TypeError):
            return
        if not handle:
            self.missing = ctypes.get_last_error() == self.NO_SUCH_PROCESS
            return
        if self._started(handle) != made:
            kernel.CloseHandle(handle)
            self.missing = True
            return
        self.handle = handle

    def _started(self, handle):
        import ctypes
        from ctypes import wintypes
        made, gone, k, u = (wintypes.FILETIME() for _ in range(4))
        if not self._kernel.GetProcessTimes(
                handle, ctypes.byref(made), ctypes.byref(gone),
                ctypes.byref(k), ctypes.byref(u)):
            return None
        ticks = (made.dwHighDateTime << 32) | made.dwLowDateTime
        return datetime.fromtimestamp(
            (ticks - readiness._EPOCH_AS_FILETIME) / 1e7)

    def gone(self):
        """True when the copy has exited (or was never there)."""
        if self.handle is None:
            return self.missing
        return self._kernel.WaitForSingleObject(self.handle, 0) == 0

    def written(self):
        """Bytes the copy has written so far, or None when unreadable."""
        if self.handle is None:
            return None
        import ctypes

        class Counters(ctypes.Structure):
            _fields_ = [(name, ctypes.c_ulonglong) for name in (
                "reads", "writes", "others", "read_bytes", "write_bytes",
                "other_bytes")]
        counters = Counters()
        if not self._kernel.GetProcessIoCounters(self.handle,
                                                 ctypes.byref(counters)):
            return None
        return int(counters.write_bytes)

    def terminate(self):
        """End that one copy through the held handle; True when done."""
        if self.handle is None:
            return False
        return bool(self._kernel.TerminateProcess(self.handle, 1))

    def close(self):
        """Let go of the handle."""
        if self.handle is not None:
            self._kernel.CloseHandle(self.handle)
            self.handle = None
