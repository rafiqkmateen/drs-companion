"""A small helper program that can act while all of Companion is stuck.

When a DRS scripting call hangs, the whole Companion process stalls, so no
button run by Companion itself can work. This helper is a separate process
(stdlib only, no Companion code) started with Companion. It can end DRS or
close Companion, but only while Companion has stopped sending its
heartbeat, and only for Companion's own page on this computer.

Companion side: ``Rescue`` starts it and sends a config line, then a
heartbeat line every second, on the helper's stdin. Helper side:
``helper_main`` (run as ``python -I rescue.py``) answers the page on
127.0.0.1 and exits when its stdin ends (Companion is gone).
"""

from __future__ import annotations

import hmac
import json
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SILENT_SECONDS = 25.0  # no heartbeat for this long: Companion is stuck
BEAT_SECONDS = 1.0
MAX_BODY = 1024
HANDLER_TIMEOUT = 5.0
TASKKILL_NOT_FOUND = 128  # taskkill's exit code when no such process runs
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

ANSWERING = {"end_drs": "Companion is answering again, so nothing was "
                        "ended.",
             "close_companion": "Companion is answering again, so it was "
                                "not closed."}
ENDED = ("DRS was ended. Companion comes back by itself; then press Launch "
         "DRS.")
NOT_RUNNING = "DRS was not running, so nothing was ended."
NOT_ENDED = "DRS could not be ended."
CLOSED = "Companion was closed. DRS was left as it was."
NOT_CLOSED = "Companion could not be closed."


# ----- the actions ---------------------------------------------------------

def taskkill_command(env=None):
    """Return the command that force-ends DRS (never its child tree)."""
    env = os.environ if env is None else env
    root = env.get("SystemRoot") or "C:\\Windows"
    return [os.path.join(root, "System32", "taskkill.exe"), "/F", "/IM",
            "Resolve.exe"]


def report_taskkill(code):
    """Turn taskkill's exit code into (ok, plain words)."""
    if code == 0:
        return True, ENDED
    if code == TASKKILL_NOT_FOUND:
        return False, NOT_RUNNING
    return False, NOT_ENDED


def end_drs(env=None):
    """End DRS with taskkill, hidden; return (ok, plain words)."""
    try:
        done = subprocess.run(taskkill_command(env), stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL,
                              creationflags=NO_WINDOW, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False, NOT_ENDED
    return report_taskkill(done.returncode)


class ProcessHandle:
    """A handle on Companion's process, opened when the helper starts.

    Holding it from the start means a later process given the same id can
    never be the one closed.
    """

    def __init__(self, pid):
        """Open the handle (None when it cannot be opened)."""
        self.handle = None
        try:
            import ctypes
            from ctypes import wintypes
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL,
                                           wintypes.DWORD]
            kernel.OpenProcess.restype = wintypes.HANDLE
            kernel.TerminateProcess.argtypes = [wintypes.HANDLE,
                                                wintypes.UINT]
            kernel.TerminateProcess.restype = wintypes.BOOL
            self._kernel = kernel
            self.handle = kernel.OpenProcess(0x0001, False, int(pid))
        except (OSError, AttributeError, ValueError, TypeError):
            self.handle = None

    def terminate(self):
        """End that one process (not its children); True when done."""
        if not self.handle:
            return False
        try:
            return bool(self._kernel.TerminateProcess(self.handle, 1))
        except OSError:
            return False


# ----- is DRS's window answering? (read only)

def drs_window_responsive(timeout_ms=500):
    """Return whether DRS's own window answers Windows: True, False or None.

    Looks at the visible top-level windows of Resolve.exe and asks each one
    a do-nothing message that gives up after ``timeout_ms`` (and at once
    for a window Windows already counts as hung). True when one answers;
    False when DRS has windows and none answers; None when it cannot be
    told (not Windows, no DRS window, any trouble). Reads only.
    """
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL,
                                         wintypes.DWORD]
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD)]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        user32.SendMessageTimeoutW.argtypes = [
            wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
            wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
        user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t
        seen = []

        def is_resolve(pid):
            handle = kernel32.OpenProcess(0x1000, False, pid)
            if not handle:
                return False
            try:
                size = wintypes.DWORD(520)
                buffer = ctypes.create_unicode_buffer(520)
                if not kernel32.QueryFullProcessImageNameW(
                        handle, 0, buffer, ctypes.byref(size)):
                    return False
                return os.path.basename(buffer.value).lower() == "resolve.exe"
            finally:
                kernel32.CloseHandle(handle)

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def each(hwnd, _):
            if user32.IsWindowVisible(hwnd) and \
                    user32.GetWindowTextLengthW(hwnd) > 0:
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if is_resolve(pid.value):
                    seen.append(hwnd)
            return True
        user32.EnumWindows(each, 0)
        if not seen:
            return None
        answer = ctypes.c_size_t()
        for hwnd in seen:  # WM_NULL, SMTO_ABORTIFHUNG | SMTO_BLOCK
            if user32.SendMessageTimeoutW(hwnd, 0, 0, 0, 0x0002 | 0x0001,
                                          int(timeout_ms),
                                          ctypes.byref(answer)):
                return True
        return False
    except Exception:  # noqa: BLE001 - not known
        return None


# ----- the helper's web server ---------------------------------------------

class RescueServer(ThreadingHTTPServer):
    """Answers the page; acts only after Companion has gone silent."""

    daemon_threads = False  # stop() waits for a reply in flight
    block_on_close = True

    def __init__(self, token, companion_port, end_drs, close_companion,
                 silent=SILENT_SECONDS, clock=time.monotonic,
                 handler_timeout=HANDLER_TIMEOUT, window_probe=None):
        """Bind 127.0.0.1 on a free port."""
        super().__init__(("127.0.0.1", 0), RescueHandler)
        self.token = token
        self.origins = {"http://127.0.0.1:%d" % companion_port,
                        "http://localhost:%d" % companion_port}
        self.end_drs = end_drs
        self.close_companion = close_companion
        self.window_probe = window_probe or drs_window_responsive
        self.silent = silent
        self.clock = clock
        self.handler_timeout = handler_timeout
        self.last_beat = clock()  # counts as a beat: no action at start
        self.act_lock = threading.Lock()
        self._thread = None

    @property
    def port(self):
        """The port the helper listens on."""
        return self.server_address[1]

    def beat(self):
        """Note a heartbeat from Companion."""
        self.last_beat = self.clock()

    def is_silent(self):
        """True when Companion has not beaten for ``silent`` seconds."""
        return self.clock() - self.last_beat >= self.silent

    def start(self):
        """Serve on a background thread."""
        self._thread = threading.Thread(target=self.serve_forever,
                                        name="rescue-server", daemon=True)
        self._thread.start()

    def stop(self):
        """Stop serving after any reply in flight is finished."""
        if self._thread is not None:
            self.shutdown()
        self.server_close()


class RescueHandler(BaseHTTPRequestHandler):
    """One request from the page: POST, JSON text, checked strictly."""

    server_version = "DRSCompanionHelper"
    sys_version = ""

    def setup(self):
        """Give an idle connection a time limit."""
        self.timeout = self.server.handler_timeout
        super().setup()

    def log_message(self, format, *args):  # noqa: A002 - no console
        """Write nothing."""

    def _send(self, code, data, origin=None):
        body = json.dumps(data).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if origin is not None:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(body)

    def _refuse(self, code, text):
        self.close_connection = True
        self._send(code, {"ok": False, "text": text})

    def do_POST(self):  # noqa: N802
        """Check everything, then act at most once."""
        server = self.server
        if self.headers.get("Host", "") != "127.0.0.1:%d" % server.port:
            self._refuse(403, "Refused.")
            return
        origin = self.headers.get("Origin")
        if origin not in server.origins:
            self._refuse(403, "Refused.")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if not 0 < length <= MAX_BODY:
            if 0 < length <= 16 * MAX_BODY:
                self.rfile.read(length)  # drain so the reply is not reset
            self.close_connection = True
            self._send(413, {"ok": False, "text": "Refused."}, origin)
            return
        try:
            request = json.loads(self.rfile.read(length).decode("utf-8"))
            token, do = request.get("token"), request["do"]
        except (ValueError, KeyError, TypeError, AttributeError,
                UnicodeDecodeError):
            self._send(400, {"ok": False, "text": "Refused."}, origin)
            return
        if not isinstance(token, str) or not hmac.compare_digest(
                token.encode("utf-8"), server.token.encode("utf-8")):
            self._send(403, {"ok": False, "text": "Refused."}, origin)
            return
        if do == "drs_window":  # a question only: nothing is done to DRS
            try:
                busy = server.window_probe() is True
            except Exception:  # noqa: BLE001 - not known: not busy
                busy = False
            self._send(200, {"ok": True, "busy": busy, "text": "ok"}, origin)
            return
        if do not in ANSWERING:
            self._send(400, {"ok": False, "text": "Refused."}, origin)
            return
        with server.act_lock:
            if not server.is_silent():
                ok, text = False, ANSWERING[do]
            elif do == "end_drs":
                ok, text = server.end_drs()
            else:
                ok = bool(server.close_companion())
                text = CLOSED if ok else NOT_CLOSED
        self._send(200, {"ok": ok, "text": text}, origin)

    def _not_allowed(self):
        self._refuse(405, "Refused.")

    do_GET = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _not_allowed
    do_HEAD = _not_allowed


def helper_main(stdin=None, stdout=None):
    """Run the helper: read the config line, serve, exit when stdin ends."""
    stdin = stdin or (sys.stdin.buffer if sys.stdin else None)
    stdout = stdout or (sys.stdout.buffer if sys.stdout else None)
    if stdin is None or stdout is None:
        return 2
    try:
        config = json.loads(stdin.readline().decode("utf-8"))
        pid, port = int(config["pid"]), int(config["port"])
        token = str(config["token"])
        silent = float(config.get("silent", SILENT_SECONDS))
        if len(token) < 16 or not 0 < port < 65536 or silent <= 0:
            raise ValueError
    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
        return 2
    companion = ProcessHandle(pid)
    server = RescueServer(token, port, end_drs=end_drs,
                          close_companion=companion.terminate, silent=silent)
    server.start()
    try:
        stdout.write(b"%d\n" % server.port)
        stdout.flush()
        while stdin.readline():
            server.beat()
    except (OSError, ValueError):
        pass
    server.stop()
    return 0


# ----- Companion side --------------------------------------------------------

class Rescue:
    """Starts the helper and keeps it fed; never stops or stalls Companion."""

    def __init__(self, companion_port, pid=None, python=None, script=None,
                 popen=None, silent=None, beat=BEAT_SECONDS):
        """Set up; ``start`` launches it.

        ``silent`` and ``beat`` are for tests: ``beat`` None sends the
        config line and no heartbeat.
        """
        self.companion_port = companion_port
        self.pid = os.getpid() if pid is None else pid
        self.python = python or sys.executable
        self.script = script or os.path.abspath(__file__)
        self.popen = popen or subprocess.Popen
        self.silent = silent
        self.beat = beat
        self.token = secrets.token_urlsafe(24)
        self._proc = None
        self._port = None
        self._stop = threading.Event()

    def start(self):
        """Launch the helper and return self; a failed start gives no info."""
        try:
            self._proc = self.popen(
                [self.python, "-I", self.script], stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=NO_WINDOW, cwd=tempfile.gettempdir(),
                bufsize=0)
        except Exception:  # noqa: BLE001 - no helper; Companion carries on
            self._proc = None
            return self
        for target, name in ((self._read_port, "rescue-port"),
                             (self._feed, "rescue-beat")):
            threading.Thread(target=target, name=name, daemon=True).start()
        return self

    def _read_port(self):
        try:
            line = self._proc.stdout.readline()
            port = int(line.strip() or b"0")
            if 0 < port < 65536:
                self._port = port
            while self._proc.stdout.readline():
                pass
        except (OSError, ValueError, AttributeError):
            pass

    def _feed(self):
        config = {"pid": self.pid, "port": self.companion_port,
                  "token": self.token}
        if self.silent is not None:
            config["silent"] = self.silent
        try:
            self._write(json.dumps(config).encode("utf-8") + b"\n")
            while not self._stop.wait(self.beat or 3600):
                if self.beat:
                    self._write(b"\n")
        except (OSError, ValueError, AttributeError):
            pass

    def _write(self, data):
        if self._stop.is_set():
            raise ValueError("closed")
        self._proc.stdin.write(data)
        self._proc.stdin.flush()

    def info(self):
        """Return {"port", "token"} once the helper is up and alive."""
        try:
            if self._proc is None or self._port is None or \
                    self._proc.poll() is not None:
                return None
        except Exception:  # noqa: BLE001 - treat as no helper
            return None
        return {"port": self._port, "token": self.token}

    def close(self):
        """Stop the heartbeat and close the pipe; the helper then exits."""
        self._stop.set()
        if self._proc is None:
            return
        closer = threading.Thread(target=self._close_pipe, daemon=True,
                                  name="rescue-close")
        closer.start()
        closer.join(2)

    def _close_pipe(self):
        try:
            self._proc.stdin.close()
        except (OSError, ValueError, AttributeError):
            pass


def start_rescue(companion_port):
    """Start the real helper for Companion's server on ``companion_port``."""
    return Rescue(companion_port).start()


if __name__ == "__main__":
    sys.exit(helper_main())
