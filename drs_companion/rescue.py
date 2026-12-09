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

0.4.12: a real start's helper also writes a small record (its port, its
token, Companion's port and process id) in the user's temp folder, and
removes it when it exits. A new start that finds the one-copy lock held
reads it (``take_over``): only when the helper says Companion has gone
silent is the person asked, and on yes the helper closes that copy.
"""

from __future__ import annotations

import hmac
import http.client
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
# The record a real start's helper writes for a later start (temp folder).
RECORD_NAME = "DRSCompanionHelper_B0C9BE18.json"
TAKE_OVER_WAIT = 10.0  # seconds the new start waits for the lock to free
ASK_TAKE_OVER = ("DRS Companion is already open, but it has not answered for "
                 "%d seconds, so DRS is probably stuck. Close that copy of "
                 "Companion and start a new one? DRS is left as it is."
                 % SILENT_SECONDS)
# 0.4.17: said instead when DRS's window still answers. A copy that is
# really stuck while DRS's window answers is then not offered the close.
BUSY_TAKE_OVER = ("DRS Companion is already open and is waiting for DRS, "
                  "which is busy: it may be playing a timeline, or showing "
                  "an error box. Pause DRS or answer its box; Companion then "
                  "answers again. If this comes back once DRS is idle, close "
                  "DRS, wait a few seconds, then start Companion again.")


# ----- the actions ---------------------------------------------------------

def taskkill_command(env=None, pids=None):
    """Return the command that force-ends DRS (never its child tree).

    ``pids``: end only these copies; None ends every Resolve.exe.
    """
    env = os.environ if env is None else env
    root = env.get("SystemRoot") or "C:\\Windows"
    command = [os.path.join(root, "System32", "taskkill.exe"), "/F"]
    if pids is None:
        return command + ["/IM", "Resolve.exe"]
    for pid in pids:
        command += ["/PID", str(pid)]
    return command


def report_taskkill(code):
    """Turn taskkill's exit code into (ok, plain words)."""
    if code == 0:
        return True, ENDED
    if code == TASKKILL_NOT_FOUND:
        return False, NOT_RUNNING
    return False, NOT_ENDED


def _taskkill(command):
    """Run one taskkill, hidden; return its exit code (None: did not run)."""
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL,
                              creationflags=NO_WINDOW, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.returncode


def end_drs(env=None, copies=None):
    """End DRS with taskkill, hidden; return (ok, plain words).

    DRS's crash report window is left open: the person sends or ignores it.
    0.4.17: only the copies in the list just read are ended, each by its
    own taskkill, so a report window that opens meanwhile is spared, and
    "ended" is said when any copy was (one that exits by itself meanwhile
    does not hide the others). A list that cannot be read ends every
    Resolve.exe, as before.
    """
    try:
        found = list((copies or resolve_copies)())
    except Exception:  # noqa: BLE001 - not known: as before, all of them
        found = None
    if found is None:
        return report_taskkill(_taskkill(taskkill_command(env)))
    pids = [pid for pid, report in found if not report]
    if not pids:
        return False, NOT_RUNNING
    codes = [_taskkill(taskkill_command(env, [pid])) for pid in pids]
    if 0 in codes:
        return True, ENDED
    if all(code == TASKKILL_NOT_FOUND for code in codes):
        return False, NOT_RUNNING
    return False, NOT_ENDED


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


# ----- which Resolve.exe is which (read only)

def command_line(handle):
    """Read a process's command line from a query-limited handle."""
    import ctypes
    from ctypes import wintypes

    class Text(ctypes.Structure):
        _fields_ = [("Length", wintypes.USHORT),
                    ("MaximumLength", wintypes.USHORT),
                    ("Buffer", ctypes.c_void_p)]

    ntdll = ctypes.WinDLL("ntdll")
    query = ntdll.NtQueryInformationProcess
    query.argtypes = [wintypes.HANDLE, wintypes.ULONG, ctypes.c_void_p,
                      wintypes.ULONG, ctypes.POINTER(wintypes.ULONG)]
    query.restype = ctypes.c_long
    size = wintypes.ULONG(0)
    query(handle, 60, None, 0, ctypes.byref(size))  # 60: command line
    if not 0 < size.value <= 1 << 20:
        return None
    buffer = ctypes.create_string_buffer(size.value)
    if query(handle, 60, buffer, size.value, ctypes.byref(size)) != 0:
        return None
    text = Text.from_buffer(buffer)
    if not text.Buffer:
        return ""
    return ctypes.wstring_at(text.Buffer, text.Length // 2)


def first_argument(line):
    """The first argument of a command line, in small letters ("" if none)."""
    text = (line or "").strip()
    if text.startswith('"'):
        end = text.find('"', 1)
        rest = text[end + 1:] if end > 0 else ""
    else:
        parts = text.split(None, 1)
        rest = parts[1] if len(parts) > 1 else ""
    words = rest.split()
    return words[0].lower() if words else ""


def is_crash_report(line):
    """True for DRS's crash report window: Resolve.exe -reportCrash ...

    Seen on 21.2.1 on 2026-12-07 after DRS crashed while closing. It is not
    DRS, and Companion never ends it: the person chooses Send or Ignore.
    """
    return first_argument(line) == "-reportcrash"


def _drs_windows():
    """(window, is crash report) for each visible titled Resolve.exe one."""
    if sys.platform != "win32":
        return []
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
    seen = []

    def kind(pid):
        """None: not Resolve.exe; else whether it is the crash report."""
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return None
        try:
            size = wintypes.DWORD(520)
            buffer = ctypes.create_unicode_buffer(520)
            if not kernel32.QueryFullProcessImageNameW(
                    handle, 0, buffer, ctypes.byref(size)):
                return None
            if os.path.basename(buffer.value).lower() != "resolve.exe":
                return None
            try:
                return is_crash_report(command_line(handle))
            except Exception:  # noqa: BLE001 - unreadable: it is DRS
                return False
        finally:
            kernel32.CloseHandle(handle)

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        if user32.IsWindowVisible(hwnd) and \
                user32.GetWindowTextLengthW(hwnd) > 0:
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            report = kind(pid.value)
            if report is not None:
                seen.append((hwnd, report))
        return True
    user32.EnumWindows(each, 0)
    return seen


def resolve_copies():
    """(pid, is crash report) for every running Resolve.exe."""
    if sys.platform != "win32":
        return []
    import ctypes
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
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL,
                                   wintypes.DWORD]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    kernel.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    snapshot = kernel.CreateToolhelp32Snapshot(0x2, 0)  # processes
    if not snapshot or snapshot == wintypes.HANDLE(-1).value:
        raise OSError("no process snapshot")
    pids = []
    try:
        entry = Entry()
        entry.dwSize = ctypes.sizeof(Entry)
        more = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            if entry.szExeFile.lower() == "resolve.exe":
                pids.append(entry.th32ProcessID)
            more = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)
    found = []
    for pid in pids:
        report = False
        handle = kernel.OpenProcess(0x1000, False, pid)  # query limited
        if handle:
            try:
                report = is_crash_report(command_line(handle))
            except Exception:  # noqa: BLE001 - unreadable: it is DRS
                report = False
            finally:
                kernel.CloseHandle(handle)
        found.append((pid, report))
    return found


def drs_crash_report_open():
    """True when DRS's only window is its crash report (never raises)."""
    try:
        seen = _drs_windows()
    except Exception:  # noqa: BLE001 - not known
        return False
    return bool(seen) and all(report for _, report in seen)


# ----- is DRS's window answering? (read only)

def drs_window_responsive(timeout_ms=500):
    """Return whether DRS's own window answers Windows: True, False or None.

    Looks at the visible top-level windows of Resolve.exe (not its crash
    report) and asks each one a do-nothing message that gives up after
    ``timeout_ms`` (and at once for a window Windows already counts as
    hung). True when one answers; False when DRS has windows and none
    answers; None when it cannot be told (not Windows, no DRS window, any
    trouble). Reads only.
    """
    try:
        seen = [hwnd for hwnd, report in _drs_windows() if not report]
        if not seen:
            return None
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SendMessageTimeoutW.argtypes = [
            wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
            wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
        user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t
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
                 handler_timeout=HANDLER_TIMEOUT, window_probe=None,
                 crash_probe=None):
        """Bind 127.0.0.1 on a free port."""
        super().__init__(("127.0.0.1", 0), RescueHandler)
        self.token = token
        self.origins = {"http://127.0.0.1:%d" % companion_port,
                        "http://localhost:%d" % companion_port}
        self.end_drs = end_drs
        self.close_companion = close_companion
        self.window_probe = window_probe or drs_window_responsive
        self.crash_probe = crash_probe or drs_crash_report_open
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

    def _drain(self):
        """Read a refused request's body first (up to 16 x MAX_BODY).

        Closing with the body still unread can reset the connection before
        the reply is read (Windows error 10053, 0.4.15). A body that does
        not come in time still gets its reply.
        """
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except (TypeError, ValueError):
            return
        if 0 < length <= 16 * MAX_BODY:
            try:
                self.rfile.read(length)
            except OSError:  # a time-out or a closed connection
                pass

    def _refuse(self, code, text):
        self._drain()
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
            self._drain()  # so the reply is not reset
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
            try:
                crashed = server.crash_probe() is True
            except Exception:  # noqa: BLE001 - not known: not crashed
                crashed = False
            self._send(200, {"ok": True, "busy": busy and not crashed,
                             "crashed": crashed, "text": "ok"}, origin)
            return
        if do == "silent":  # a question only (a new start asks it)
            self._send(200, {"ok": True, "silent": server.is_silent(),
                             "text": "ok"}, origin)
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
        record = config.get("record")
        if len(token) < 16 or not 0 < port < 65536 or silent <= 0 or \
                not (record is None or isinstance(record, str)):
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
        if record:
            _write_record(record, {"helper_port": server.port,
                                   "token": token, "companion_port": port,
                                   "companion_pid": pid})
        while stdin.readline():
            server.beat()
    except (OSError, ValueError):
        pass
    server.stop()
    if record:
        _remove_record(record, token)
    return 0


# ----- the record a later start reads ---------------------------------------

def record_path(folder=None):
    """Return where a real start's helper writes its record."""
    return os.path.join(folder or tempfile.gettempdir(), RECORD_NAME)


def _write_record(path, data):
    """Write the record whole (a new file, then replace); never raises."""
    temp = "%s.%d.tmp" % (path, os.getpid())
    try:
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        os.replace(temp, path)
    except OSError:
        try:
            os.remove(temp)
        except OSError:
            pass


def _remove_record(path, token):
    """Remove the record only while it is still this helper's own.

    0.4.17: the record is first moved aside in one step and checked there,
    so a later helper's record written meanwhile can never be the one
    removed. One that is not this helper's goes back with a rename, which
    on Windows never replaces a record written in between (the moved one is
    then the older and goes). While it is aside there is no record: a start
    at that moment says Companion is already running.
    """
    aside = "%s.%d.gone" % (path, os.getpid())
    try:
        os.rename(path, aside)
    except OSError:
        return  # no record, or not ours to move
    try:
        with open(aside, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        data = None
    if isinstance(data, dict) and data.get("token") == token:
        try:
            os.remove(aside)
        except OSError:
            pass
        return
    try:
        os.rename(aside, path)
    except OSError:
        try:
            os.remove(aside)
        except OSError:
            pass


def _read_record(path):
    """Return (helper port, token, Companion port) from a record, or None."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    port, token = data.get("helper_port"), data.get("token")
    companion = data.get("companion_port")
    if type(port) is not int or type(companion) is not int or \
            not 0 < port < 65536 or not 0 < companion < 65536 or \
            not isinstance(token, str) or len(token) < 16:
        return None
    return port, token, companion


def ask_helper(port, token, companion_port, do, timeout=5.0):
    """Send one request to a helper as Companion's page does.

    Returns the reply (a dict) for status 200, else None (never raises).
    """
    body = json.dumps({"token": token, "do": do}).encode("utf-8")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.putrequest("POST", "/", skip_host=True,
                        skip_accept_encoding=True)
        conn.putheader("Host", "127.0.0.1:%d" % port)
        conn.putheader("Origin", "http://127.0.0.1:%d" % companion_port)
        conn.putheader("Content-Type", "text/plain;charset=UTF-8")
        conn.putheader("Content-Length", str(len(body)))
        conn.endheaders()
        conn.send(body)
        reply = conn.getresponse()
        data = reply.read(4 * MAX_BODY)
        if reply.status != 200:
            return None
        answer = json.loads(data.decode("utf-8"))
    except (OSError, ValueError, http.client.HTTPException):
        return None
    finally:
        conn.close()
    return answer if isinstance(answer, dict) else None


def take_over(record, ask, lock, wait=TAKE_OVER_WAIT, clock=time.monotonic,
              sleep=time.sleep):
    """Let a new start replace a running copy that has gone silent.

    Called only when the one-copy lock is held. The running copy's helper
    (found by ``record``) is asked whether Companion is silent; only then
    is the person asked (``ask(text)`` -> True for yes). On yes the helper
    closes that copy (it checks the silence again first), and ``lock`` is
    tried until it is taken or ``wait`` seconds pass. Returns "started"
    (the lock is now held), "declined" (the person said no), "busy" (DRS's
    window still answers, so nothing is asked: BUSY_TAKE_OVER) or None (no
    helper, unreadable record, a copy that answers, or any doubt): then
    the start says Companion is already running, as before.
    """
    found = _read_record(record)
    if found is None:
        return None
    port, token, companion = found
    answer = ask_helper(port, token, companion, "silent")
    if not answer or answer.get("silent") is not True:
        return None
    # 0.4.17: DRS's window still answers (playing, say, or an error box):
    # no question. Only a clear "busy" counts; no reply asks as before.
    window = ask_helper(port, token, companion, "drs_window")
    if isinstance(window, dict) and window.get("busy") is True:
        return "busy"
    if not ask(ASK_TAKE_OVER):
        return "declined"
    closed = ask_helper(port, token, companion, "close_companion",
                        timeout=15.0)
    if not closed or closed.get("ok") is not True:
        return None
    end = clock() + wait
    while True:
        if lock():
            return "started"
        if clock() >= end:
            return None
        sleep(0.2)


# ----- Companion side --------------------------------------------------------

class Rescue:
    """Starts the helper and keeps it fed; never stops or stalls Companion."""

    def __init__(self, companion_port, pid=None, python=None, script=None,
                 popen=None, silent=None, beat=BEAT_SECONDS, record=None):
        """Set up; ``start`` launches it.

        ``silent`` and ``beat`` are for tests: ``beat`` None sends the
        config line and no heartbeat. ``record`` is where the helper
        writes its record (None: no record; the real start names one).
        """
        self.record = record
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
        if self.record is not None:
            config["record"] = self.record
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
    """Start the real helper for Companion's server on ``companion_port``.

    Only this real start names the record a later start reads.
    """
    return Rescue(companion_port, record=record_path()).start()


if __name__ == "__main__":
    sys.exit(helper_main())
