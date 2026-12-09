"""0.4.4: working buttons when a hung DRS stalls all of Companion.

A small helper program (drs_companion/rescue.py) acts for the page while
Companion is silent. No test runs a real taskkill or touches a real
Resolve.exe: end_drs is only sent to helpers inside the test process with a
faked action. The real helper process (real taskkill wired in) is only ever
sent close_companion, aimed at stand-ins these tests start. Keep it so.
"""

import ast
import http.client
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from drs_companion import __main__ as entry
from drs_companion import __version__, rescue, startup
from drs_companion.web import launch
from drs_companion.web.server import CompanionServer
from tests.helpers import PROJECT_DIR, TempDir
from tests.test_connect_notice import page_has, read_js

ORIGIN = "http://127.0.0.1:5555"
TOKEN = "t" * 32
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WINDOWS = sys.platform == "win32"


# ----- process helpers (stand-ins only) ----------------------------------

if WINDOWS:
    import ctypes
    from ctypes import wintypes
    _K = ctypes.WinDLL("kernel32", use_last_error=True)
    _K.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _K.OpenProcess.restype = wintypes.HANDLE
    _K.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _K.WaitForSingleObject.restype = wintypes.DWORD
    _K.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _K.TerminateProcess.restype = wintypes.BOOL
    _K.CloseHandle.argtypes = [wintypes.HANDLE]
    _K.CloseHandle.restype = wintypes.BOOL


class Watch:
    """A handle on one stand-in process, opened as soon as its pid is known.

    Holding the handle means a reused pid can never be mistaken for it.
    """

    def __init__(self, pid):
        assert pid and pid != os.getpid()
        self.pid = pid
        self.handle = _K.OpenProcess(0x00100000 | 0x0001, False, pid)
        assert self.handle, "could not open stand-in %d" % pid

    def alive(self):
        return _K.WaitForSingleObject(self.handle, 0) == 0x102

    def gone_within(self, seconds):
        return _K.WaitForSingleObject(self.handle, int(seconds * 1000)) == 0

    def kill(self):
        if self.alive():
            _K.TerminateProcess(self.handle, 1)

    def close(self):
        self.kill()
        _K.CloseHandle(self.handle)


def read_line(stream, seconds=20):
    """Read one line from a pipe, giving up after ``seconds``."""
    got = []
    reader = threading.Thread(target=lambda: got.append(stream.readline()),
                              daemon=True)
    reader.start()
    reader.join(seconds)
    if not got:
        raise AssertionError("no line within %s s" % seconds)
    return got[0]


STANDIN = """\
import os, subprocess, sys, time
cpid = "0"
if "--child" in sys.argv:
    child = subprocess.Popen(
        [sys.executable, "-I", "-c",
         "import os, time; print(os.getpid(), flush=True); time.sleep(60)"],
        stdout=subprocess.PIPE)
    cpid = child.stdout.readline().strip().decode()
print(os.getpid(), cpid, flush=True)
time.sleep(60)
"""

PARENT = """\
import importlib.util, json, os, sys, time
spec = importlib.util.spec_from_file_location("rescue_under_test",
                                              sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
beat = None if "--quiet" in sys.argv else mod.BEAT_SECONDS
r = mod.Rescue(1, silent=float(sys.argv[2]), beat=beat,
               script=sys.argv[1]).start()
end = time.time() + 20
while r.info() is None and time.time() < end:
    time.sleep(0.05)
info = r.info() or {}
print(json.dumps({"pid": os.getpid(),
                  "helper": r._proc.pid if r._proc else 0,
                  "port": info.get("port"), "token": info.get("token")}),
      flush=True)
time.sleep(60)
"""


class ProcessCase(unittest.TestCase):
    """Starts stand-ins in tests\\_work and always ends them."""

    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)

    def script(self, name, text):
        path = os.path.join(self.root, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def spawn(self, args, stdin=None):
        proc = subprocess.Popen(args, stdin=stdin, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL,
                                creationflags=NO_WINDOW)
        self.addCleanup(self._end, proc)
        return proc

    def _end(self, proc):
        for stream in (proc.stdin, proc.stdout):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass
        if proc.poll() is None:
            proc.kill()
        proc.wait(10)

    def watch(self, pid):
        watch = Watch(pid)
        self.addCleanup(watch.close)
        return watch

    def standin(self, child=False):
        """Start a sleeping stand-in; return (its Watch, its child's)."""
        path = self.script("standin.py", STANDIN)
        proc = self.spawn([sys.executable, "-I", path] +
                          (["--child"] if child else []))
        pid, cpid = read_line(proc.stdout).split()
        kid = self.watch(int(cpid)) if int(cpid) else None
        return self.watch(int(pid)), kid

    def helper(self, pid, silent, companion_port=1):
        """Start the real helper by hand; return (process, its port)."""
        proc = self.spawn([sys.executable, "-I", rescue.__file__],
                          stdin=subprocess.PIPE)
        proc.stdin.write(json.dumps({
            "pid": pid, "port": companion_port, "token": TOKEN,
            "silent": silent}).encode() + b"\n")
        proc.stdin.flush()
        return proc, int(read_line(proc.stdout))


def post(port, body, origin=ORIGIN, host=None, method="POST",
         length=None):
    """Send one request to a helper; return (status, allow-origin, reply)."""
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        conn.putrequest(method, "/", skip_host=True,
                        skip_accept_encoding=True)
        conn.putheader("Host", "127.0.0.1:%d" % port if host is None
                       else host)
        if origin is not None:
            conn.putheader("Origin", origin)
        conn.putheader("Content-Type", "text/plain;charset=UTF-8")
        conn.putheader("Content-Length",
                       str(len(data) if length is None else length))
        conn.endheaders()
        conn.send(data)
        reply = conn.getresponse()
        return (reply.status, reply.getheader("Access-Control-Allow-Origin"),
                reply.read())
    finally:
        conn.close()


# ----- the helper's rules, in this process with fake actions -------------

class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class RulesTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.ended, self.closed = [], []
        self.server = rescue.RescueServer(
            TOKEN, 5555, end_drs=self.fake_end,
            close_companion=self.fake_close,
            silent=25, clock=self.clock, handler_timeout=2)
        self.server.start()
        self.addCleanup(self.server.stop)
        self.port = self.server.port

    def fake_end(self):
        self.ended.append(1)
        return True, "DRS was ended (fake)."

    def fake_close(self):
        self.closed.append(1)
        return True

    def ask(self, do, **kw):
        status, allow, body = post(self.port, {"token": TOKEN, "do": do},
                                   **kw)
        try:
            reply = json.loads(body)
        except ValueError:
            reply = None
        return status, allow, reply

    def quiet(self, seconds=26):
        self.clock.now += seconds

    def nothing_done(self):
        self.assertEqual((self.ended, self.closed), ([], []))

    def test_binds_loopback_only(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_refuses_with_no_heartbeat_yet(self):
        status, allow, reply = self.ask("end_drs")
        self.assertEqual((status, allow), (200, ORIGIN))
        self.assertFalse(reply["ok"])
        self.assertEqual(reply["text"],
                         "Companion is answering again, so nothing was "
                         "ended.")
        self.nothing_done()

    def test_refuses_both_while_heartbeats_are_recent(self):
        for _ in range(3):
            self.clock.now += 20
            self.server.beat()
        for do in ("end_drs", "close_companion"):
            status, _, reply = self.ask(do)
            self.assertFalse(reply["ok"], do)
        self.assertIn("not closed", reply["text"])
        self.nothing_done()

    def test_acts_after_silence(self):
        self.quiet()
        status, allow, reply = self.ask("end_drs")
        self.assertEqual((status, allow, reply["ok"]), (200, ORIGIN, True))
        self.assertEqual(reply["text"], "DRS was ended (fake).")
        status, allow, reply = self.ask("close_companion")
        self.assertEqual((status, reply["ok"]), (200, True))
        self.assertEqual((self.ended, self.closed), ([1], [1]))

    def test_refuses_both_just_under_the_threshold(self):
        self.quiet(24)
        for do in ("end_drs", "close_companion"):
            self.assertFalse(self.ask(do)[2]["ok"], do)
        self.nothing_done()
        self.quiet(1)
        self.assertTrue(self.ask("close_companion")[2]["ok"])

    def test_a_beat_after_silence_refuses_again(self):
        self.quiet()
        self.server.beat()
        self.assertFalse(self.ask("close_companion")[2]["ok"])
        self.nothing_done()

    def test_localhost_origin_of_companion_is_accepted(self):
        self.quiet()
        status, allow, reply = self.ask("close_companion",
                                        origin="http://localhost:5555")
        self.assertEqual((allow, reply["ok"]), ("http://localhost:5555",
                                                True))

    def test_wrong_or_missing_token_does_nothing(self):
        self.quiet()
        for body in ({"token": "x" * 32, "do": "end_drs"},
                     {"token": TOKEN[:-1], "do": "end_drs"},
                     {"do": "end_drs"}, {"token": "", "do": "end_drs"},
                     {"token": 5, "do": "close_companion"}):
            status, _, _ = post(self.port, body)
            self.assertNotEqual(status, 200, body)
        self.nothing_done()

    def test_wrong_or_missing_origin_does_nothing(self):
        self.quiet()
        for origin in (None, "null", "http://127.0.0.1:5556",
                       "http://localhost:1", "https://127.0.0.1:5555",
                       "http://evil.example", "http://127.0.0.1:%d"
                       % self.port):
            status, allow, _ = self.ask("end_drs", origin=origin)
            self.assertEqual(status, 403, origin)
            self.assertIsNone(allow, origin)
        self.nothing_done()

    def test_wrong_host_does_nothing(self):
        self.quiet()
        for host in ("localhost:%d" % self.port, "127.0.0.1:1",
                     "evil.example", ""):
            status, allow, _ = self.ask("end_drs", host=host)
            self.assertEqual(status, 403, host)
            self.assertIsNone(allow)
        self.nothing_done()

    def test_other_verbs_never_act(self):
        self.quiet()
        for verb in ("GET", "OPTIONS", "PUT", "DELETE", "PATCH"):
            status, _, _ = self.ask("end_drs", method=verb)
            self.assertEqual(status, 405, verb)
        self.nothing_done()

    def test_oversize_or_missing_body_does_nothing(self):
        self.quiet()
        big = json.dumps({"token": TOKEN, "do": "end_drs",
                          "pad": "x" * 4000}).encode()
        self.assertEqual(post(self.port, big)[0], 413)
        self.assertEqual(post(self.port, b"", length=0)[0], 413)
        self.nothing_done()

    def test_bad_request_does_nothing(self):
        self.quiet()
        for body in (b"not json", b"[1]", json.dumps(
                {"token": TOKEN, "do": "format_disk"}).encode(),
                json.dumps({"token": TOKEN}).encode()):
            status, _, _ = post(self.port, body)
            self.assertEqual(status, 400, body)
        self.nothing_done()

    def test_a_failed_close_is_said(self):
        self.server.close_companion = lambda: False
        self.quiet()
        reply = self.ask("close_companion")[2]
        self.assertFalse(reply["ok"])
        self.assertEqual(reply["text"], "Companion could not be closed.")

    def test_an_idle_open_socket_does_not_hold_the_stop(self):
        idle = socket.create_connection(("127.0.0.1", self.port))
        self.addCleanup(idle.close)
        time.sleep(0.2)
        start = time.monotonic()
        self.server.stop()
        self.assertLess(time.monotonic() - start, 6)


class EndDrsTests(unittest.TestCase):
    def test_command_is_windows_taskkill_on_resolve_only(self):
        cmd = rescue.taskkill_command({"SystemRoot": r"C:\Win"})
        self.assertEqual(cmd, [r"C:\Win\System32\taskkill.exe", "/F", "/IM",
                               "Resolve.exe"])
        self.assertNotIn("/T", cmd)

    def test_reports_are_truthful(self):
        self.assertEqual(rescue.report_taskkill(0)[0], True)
        self.assertIn("DRS was ended", rescue.report_taskkill(0)[1])
        self.assertEqual(rescue.report_taskkill(128),
                         (False, "DRS was not running, so nothing was "
                                 "ended."))
        for code in (1, 255, None, -1):
            self.assertEqual(rescue.report_taskkill(code),
                             (False, "DRS could not be ended."))

    def test_end_drs_runs_hidden_and_reports(self):
        # Changed on purpose in 0.4.17 (item 33): the copy just read is
        # ended by its own id, never every Resolve.exe.
        with mock.patch.object(rescue.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=128)
            ok, text = rescue.end_drs(env={"SystemRoot": r"C:\Win"},
                                      copies=lambda: [(5, False)])
        self.assertFalse(ok)
        self.assertIn("not running", text)
        args, kwargs = run.call_args
        self.assertEqual(args[0][1:], ["/F", "/PID", "5"])
        self.assertEqual(kwargs["creationflags"], NO_WINDOW)

    def test_end_drs_that_cannot_start_says_so(self):
        with mock.patch.object(rescue.subprocess, "run",
                               side_effect=OSError("gone")):
            self.assertEqual(rescue.end_drs(env={"SystemRoot": "C:\\W"},
                                            copies=lambda: [(5, False)]),
                             (False, "DRS could not be ended."))


class ModuleRuleTests(unittest.TestCase):
    def test_rescue_uses_no_companion_code(self):
        with open(rescue.__file__, encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        names = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names += [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names.append(node.module or "")
        self.assertTrue(names)
        for name in names:
            self.assertFalse(name.startswith(("drs_companion", ".")), name)
            self.assertNotEqual(name, "")


# ----- the starter, in this process with a fake helper -------------------

class FakeStdin:
    def __init__(self):
        self.data = b""
        self.closed = False

    def write(self, data):
        if self.closed:
            raise ValueError("closed")
        self.data += data
        return len(data)

    def flush(self):
        pass

    def close(self):
        self.closed = True


class FakeHelper:
    def __init__(self, out=b"23456\n", code=None):
        self.stdin = FakeStdin()
        self.stdout = io.BytesIO(out)
        self.code = code
        self.pid = 4242

    def poll(self):
        return self.code


def wait_for(check, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.02)
    return False


class StarterTests(unittest.TestCase):
    def start(self, helper=None, **kw):
        calls = []

        def popen(args, **kwargs):
            calls.append((args, kwargs))
            return helper or FakeHelper()
        starter = rescue.Rescue(7777, pid=999, popen=popen, beat=0.05,
                                **kw).start()
        self.addCleanup(starter.close)
        return starter, calls

    def test_starts_hidden_with_every_stream_set(self):
        starter, calls = self.start()
        args, kwargs = calls[0]
        self.assertEqual(args[1], "-I")
        self.assertEqual(os.path.normcase(args[2]),
                         os.path.normcase(rescue.__file__))
        self.assertEqual(kwargs["stdin"], subprocess.PIPE)
        self.assertEqual(kwargs["stdout"], subprocess.PIPE)
        self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
        self.assertEqual(kwargs["creationflags"], NO_WINDOW)
        self.assertEqual(kwargs["cwd"], tempfile.gettempdir())
        self.assertNotIn(starter.token, " ".join(args))

    def test_first_line_is_config_then_beats(self):
        helper = FakeHelper()
        starter, _ = self.start(helper)
        self.assertTrue(wait_for(lambda: helper.stdin.data.count(b"\n") > 3))
        first = json.loads(helper.stdin.data.split(b"\n")[0])
        self.assertEqual(first["pid"], 999)
        self.assertEqual(first["port"], 7777)
        self.assertEqual(first["token"], starter.token)
        self.assertGreaterEqual(len(starter.token), 24)

    def test_default_pid_is_companions_own(self):
        starter = rescue.Rescue(1, popen=lambda *a, **k: FakeHelper())
        self.assertEqual(starter.pid, os.getpid())

    def test_info_once_port_known_and_alive(self):
        starter, _ = self.start()
        self.assertTrue(wait_for(lambda: starter.info() is not None))
        self.assertEqual(starter.info(), {"port": 23456,
                                          "token": starter.token})

    def test_no_info_from_a_dead_or_mute_helper(self):
        starter, _ = self.start(FakeHelper(code=1))
        time.sleep(0.2)
        self.assertIsNone(starter.info())
        starter, _ = self.start(FakeHelper(out=b""))
        time.sleep(0.2)
        self.assertIsNone(starter.info())
        starter, _ = self.start(FakeHelper(out=b"rubbish\n"))
        time.sleep(0.2)
        self.assertIsNone(starter.info())

    def test_a_helper_that_cannot_start_is_harmless(self):
        def popen(*a, **k):
            raise OSError("no python")
        starter = rescue.Rescue(1, popen=popen).start()
        self.assertIsNone(starter.info())
        starter.close()

    def test_close_stops_beats_and_closes_the_pipe(self):
        helper = FakeHelper()
        starter, _ = self.start(helper)
        self.assertTrue(wait_for(lambda: b"\n" in helper.stdin.data))
        starter.close()
        self.assertTrue(helper.stdin.closed)
        size = len(helper.stdin.data)
        time.sleep(0.2)
        self.assertEqual(len(helper.stdin.data), size)

    def test_a_stuck_pipe_never_stalls_close(self):
        class Stuck(FakeStdin):
            def write(self, data):
                time.sleep(30)

            def close(self):
                time.sleep(30)
        helper = FakeHelper()
        helper.stdin = Stuck()
        starter, _ = self.start(helper)
        time.sleep(0.1)
        began = time.monotonic()
        starter.close()
        self.assertLess(time.monotonic() - began, 4)

    def test_start_rescue_is_the_real_starter(self):
        with mock.patch.object(rescue.Rescue, "start",
                               lambda self: self) as _:
            made = rescue.start_rescue(4321)
        self.assertIsInstance(made, rescue.Rescue)
        self.assertEqual((made.companion_port, made.pid),
                         (4321, os.getpid()))


# ----- the real helper, as a separate process ----------------------------

@unittest.skipUnless(WINDOWS, "Windows processes")
class RealHelperTests(ProcessCase):
    def started(self, starter):
        """Close a real starter at the end and reap its helper."""
        self.addCleanup(self._reap, starter)
        return starter

    def _reap(self, starter):
        starter.close()
        proc = starter._proc
        if proc is not None:
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(10)
            proc.stdout.close()

    def test_exits_when_its_stdin_is_closed(self):
        stand, _ = self.standin()
        proc, port = self.helper(stand.pid, silent=25)
        helper = self.watch(proc.pid)
        self.assertTrue(helper.alive())
        proc.stdin.close()
        self.assertTrue(helper.gone_within(10))
        self.assertTrue(stand.alive())

    def test_exits_when_its_parent_is_hard_killed(self):
        path = self.script("parent.py", PARENT)
        proc = self.spawn([sys.executable, "-I", path, rescue.__file__,
                           "25"])
        said = json.loads(read_line(proc.stdout, 30))
        self.assertTrue(said["port"], said)
        parent, helper = self.watch(said["pid"]), self.watch(said["helper"])
        self.assertTrue(helper.alive())
        parent.kill()
        self.assertTrue(parent.gone_within(10))
        self.assertTrue(helper.gone_within(10))

    def test_close_companion_ends_that_process_and_not_its_child(self):
        stand, kid = self.standin(child=True)
        proc, port = self.helper(stand.pid, silent=0.3)
        time.sleep(0.6)
        status, allow, body = post(port, {"token": TOKEN,
                                          "do": "close_companion"},
                                   origin="http://127.0.0.1:1")
        reply = json.loads(body)
        self.assertEqual((status, allow), (200, "http://127.0.0.1:1"))
        self.assertTrue(reply["ok"], reply)
        self.assertEqual(reply["text"],
                         "Companion was closed. DRS was left as it was.")
        self.assertTrue(stand.gone_within(10))
        self.assertTrue(kid.alive())

    def test_refuses_close_while_the_parent_beats(self):
        stand, _ = self.standin()
        starter = self.started(rescue.Rescue(1, pid=stand.pid).start())
        self.assertTrue(wait_for(lambda: starter.info() is not None, 20))
        info = starter.info()
        self.assertEqual(set(info), {"port", "token"})
        status, _, body = post(info["port"], {"token": info["token"],
                                              "do": "close_companion"},
                               origin="http://127.0.0.1:1")
        self.assertFalse(json.loads(body)["ok"])
        self.assertTrue(stand.alive())
        helper = self.watch(starter._proc.pid)
        starter.close()
        self.assertTrue(helper.gone_within(10))
        self.assertIsNone(starter.info())

    def test_helper_closes_its_own_quiet_parent_and_still_replies(self):
        path = self.script("parent.py", PARENT)
        proc = self.spawn([sys.executable, "-I", path, rescue.__file__,
                           "0.3", "--quiet"])
        said = json.loads(read_line(proc.stdout, 30))
        parent, helper = self.watch(said["pid"]), self.watch(said["helper"])
        time.sleep(0.6)
        status, _, body = post(said["port"], {"token": said["token"],
                                              "do": "close_companion"},
                               origin="http://127.0.0.1:1")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["ok"])
        self.assertTrue(parent.gone_within(10))
        self.assertTrue(helper.gone_within(10))

    def test_a_helper_that_dies_or_never_reads_is_harmless(self):
        dead = self.script("dead.py", "pass\n")
        mute = self.script("mute.py", "import time\ntime.sleep(30)\n")
        for path in (dead, mute):
            starter = self.started(rescue.Rescue(1, pid=12345678,
                                                 script=path).start())
            time.sleep(0.8)
            self.assertIsNone(starter.info(), path)
            began = time.monotonic()
            starter.close()
            self.assertLess(time.monotonic() - began, 4, path)
            if starter._proc.poll() is None:
                starter._proc.kill()

    @unittest.skipUnless(os.path.isfile(os.path.join(
        os.path.dirname(sys.executable), "pythonw.exe")), "no pythonw")
    def test_runs_under_pythonw_as_companion_does(self):
        stand, _ = self.standin()
        pythonw = os.path.join(os.path.dirname(sys.executable),
                               "pythonw.exe")
        starter = self.started(rescue.Rescue(1, pid=stand.pid,
                                             python=pythonw).start())
        self.assertTrue(wait_for(lambda: starter.info() is not None, 20))
        info = starter.info()
        status, _, body = post(info["port"], {"token": info["token"],
                                              "do": "close_companion"},
                               origin="http://127.0.0.1:1")
        self.assertFalse(json.loads(body)["ok"])
        self.assertTrue(stand.alive())
        helper = self.watch(starter._proc.pid)
        starter.close()
        self.assertTrue(helper.gone_within(10))


# ----- Companion side: server, launch, start -----------------------------

class FakeController:
    def __init__(self):
        import threading as th
        self.stopping = th.Event()
        self.stopping.set()
        self.shut = False

    def can_quit(self):
        return True

    def pump(self):
        pass

    def state(self):
        return {"connected": True}

    def shutdown(self):
        self.shut = True


class FakeRescue:
    def __init__(self, info=None, boom=False):
        self._info = info
        self.boom = boom
        self.closed = False

    def info(self):
        if self.boom:
            raise RuntimeError("helper trouble")
        return self._info

    def close(self):
        self.closed = True
        if self.boom:
            raise RuntimeError("helper trouble")


class ServerStateTests(unittest.TestCase):
    def state(self, rescue_obj):
        server = CompanionServer(FakeController())
        server.rescue = rescue_obj
        server.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", server.port,
                                              timeout=10)
            conn.request("GET", "/api/state",
                         headers={"X-DRS-Token": server.token})
            return json.loads(conn.getresponse().read())
        finally:
            server.shutdown()
            server.server_close()

    def test_no_rescue_by_default(self):
        server = CompanionServer(FakeController())
        self.addCleanup(server.server_close)
        self.assertIsNone(server.rescue)
        self.assertNotIn("rescue", self.state(None))

    def test_rescue_only_when_set_and_known(self):
        info = {"port": 1234, "token": "abc"}
        self.assertEqual(self.state(FakeRescue(info))["rescue"], info)
        self.assertNotIn("rescue", self.state(FakeRescue(None)))
        got = self.state(FakeRescue(info, boom=True))
        self.assertNotIn("rescue", got)
        self.assertTrue(got["connected"])


class _Null:
    def write(self, text):
        pass

    def flush(self):
        pass


class LaunchTests(unittest.TestCase):
    def run_app(self, rescue_factory):
        controller = FakeController()
        code = launch.run(controller, "unused", open_window=False,
                          out=_Null(), rescue=rescue_factory)
        return controller, code

    def test_rescue_is_started_with_the_server_port_and_closed(self):
        made, ports = [], []

        def factory(port):
            ports.append(port)
            made.append(FakeRescue({"port": 1, "token": "x"}))
            return made[0]
        controller, code = self.run_app(factory)
        self.assertEqual(code, 0)
        self.assertTrue(ports[0] > 0)
        self.assertTrue(made[0].closed)
        self.assertTrue(controller.shut)

    def test_a_starter_that_fails_never_breaks_run(self):
        def factory(port):
            raise OSError("no helper")
        controller, code = self.run_app(factory)
        self.assertEqual(code, 0)
        self.assertTrue(controller.shut)

    def test_a_rescue_that_fails_to_close_never_breaks_run(self):
        controller, code = self.run_app(lambda port: FakeRescue(boom=True))
        self.assertEqual(code, 0)
        self.assertTrue(controller.shut)

    def test_run_still_works_with_no_rescue(self):
        controller, code = self.run_app(None)
        self.assertEqual(code, 0)


class MainWebTests(unittest.TestCase):
    def start(self, flags):
        with TempDir() as root, \
                mock.patch.object(entry, "APP_FOLDER", root), \
                mock.patch.object(entry, "build_web"), \
                mock.patch("tempfile.mkdtemp", return_value=root), \
                mock.patch("drs_companion.testing.demo."
                           "start_photo_preload"), \
                mock.patch.object(launch, "find_browser",
                                  return_value=r"C:\b.exe"), \
                mock.patch.object(launch, "run", return_value=0) as run:
            startup.save_browser(root, "edge")
            entry.main_web(flags, alert=lambda text: None)
        return run.call_args[1]

    def test_a_practice_run_gets_no_rescue(self):
        self.assertIsNone(self.start(["--demo"])["rescue"])

    def test_a_real_start_gets_the_real_starter(self):
        self.assertIs(self.start([])["rescue"], rescue.start_rescue)


# ----- the page and the guides -------------------------------------------

class PageTests(unittest.TestCase):
    def setUp(self):
        self.js = read_js()

    def test_two_buttons_on_a_card_outside_the_redraw(self):
        page_has(self, "btn('End DRS', endDrs")
        page_has(self, "btn('Close Companion', forceClose")
        page_has(self, "document.body.appendChild(rescueCard)")

    def test_card_shows_only_while_silent_with_a_known_helper(self):
        page_has(self, "silent && !!rescue && !ui.stopped")
        page_has(self, "rescue = (state && state.rescue) || null")

    def test_end_drs_asks_first_in_plain_words(self):
        m = re.search(r"function endDrs\(\) \{(.*?)\n\}", self.js, re.S)
        self.assertTrue(m)
        body = m.group(1)
        self.assertIn("window.confirm(", body)
        for words in ("may only be busy", "not saved will be lost",
                      "comes back by itself", "press Launch DRS"):
            self.assertIn(words, body)
        self.assertNotIn("Resolve", body)

    def test_close_companion_does_not_ask(self):
        m = re.search(r"async function forceClose\(\) \{(.*?)\n\}", self.js,
                      re.S)
        self.assertTrue(m)
        self.assertNotIn("confirm", m.group(1))
        self.assertIn("clearInterval(pollTimer)", m.group(1))
        self.assertIn("window.close()", m.group(1))

    def test_top_bar_close_uses_the_helper_while_silent(self):
        m = re.search(r"async function closeCompanion\(\) \{(.*?)\n\}",
                      self.js, re.S)
        self.assertIn("if (rescueShown()) { forceClose(); return; }",
                      m.group(1))

    def test_request_is_simple_text_to_the_helper_by_number(self):
        page_has(self, "fetch('http://127.0.0.1:' + rescue.port + '/'")
        page_has(self, "'Content-Type': 'text/plain'")
        self.assertNotIn("no-cors", self.js)

    def test_forced_stop_has_its_own_words(self):
        m = re.search(r"if \(ui\.forced\) return (.*?);\n", self.js, re.S)
        self.assertTrue(m)
        words = m.group(1)
        for text in ("Companion was closed while it was not answering",
                     "DRS was left as it was", "close this window"):
            self.assertIn(text, words)
        self.assertNotIn("saved", words)
        page_has(self, "Your settings are saved. You can close this window.")

    def test_refusals_are_said_on_the_card(self):
        page_has(self, "rescueSay(")
        page_has(self, "No answer came back, so it is not known whether "
                       "that worked.")

    def test_card_style_exists(self):
        page_has(self, ".rescue{", "app.css")


class HelperGoneTests(unittest.TestCase):
    """A helper that does not answer must not leave a dead Close button."""

    def setUp(self):
        with open(os.path.join(os.path.dirname(rescue.__file__), "web",
                               "static", "app.js"), encoding="utf-8") as f:
            self.js = f.read()

    def test_no_answer_falls_back_to_the_ordinary_quit(self):
        self.assertIn("down: true, text: 'No answer came back", self.js)
        body = self.js.split("async function forceClose()")[1]
        body = body.split("async function poll")[0]
        self.assertIn("if (j.down)", body)
        self.assertIn("await act('quit')", body)

    def test_that_screen_claims_nothing_about_settings_or_drs(self):
        self.assertIn("'Companion is not running any more. You can close "
                      "this window.'", self.js)


class VersionTests(unittest.TestCase):
    def read(self, *parts):
        with open(os.path.join(PROJECT_DIR, *parts), encoding="utf-8") as h:
            return h.read()

    def test_version_is_current_everywhere(self):
        # Changed on purpose in 0.4.17: the version moved on.
        self.assertEqual(__version__, "0.4.19")
        self.assertIn('#define AppVersion "0.4.19"',
                      self.read("installer", "DRS_Companion.iss"))
        self.assertIn("DRS_Companion_Setup_0.4.19.exe",
                      self.read("docs", "install-guide.md"))
        self.assertIn("version: '0.4.19'",
                      self.read("drs_companion", "web", "static", "app.js"))

    def test_how_to_use_names_the_two_buttons(self):
        text = self.read("docs", "how-to-use.md")
        self.assertIn("**End DRS**", text)
        self.assertNotIn("Buttons do nothing until then", text)


if __name__ == "__main__":
    unittest.main()
