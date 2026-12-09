"""Start-up order, one copy at a time, version and Help, keep awake.

A hung DRS scripting call holds Python's lock, so the whole of Companion
stops while it waits; a pretend DRS waiting in Python cannot show that.
These tests therefore check the ORDER: no DRS call before the page has
been served one state reply that carries the stuck-DRS helper's details
(or before the time limit). No real mutex name, message box, window,
browser or DRS is used.
"""

import http.client
import io
import json
import os
import re
import threading
import time
import unittest
from unittest import mock

from drs_companion import __main__ as entry
from drs_companion import __version__, startup
from drs_companion.__main__ import build_web
from drs_companion.testing import demo
from drs_companion.web import controller as wc
from drs_companion.web import launch
from drs_companion.web.server import CompanionServer
from tests.helpers import TempDir, write_file
from tests.test_connect_notice import page_has, read_js


# ----- shared stand-ins ---------------------------------------------------

class Events(list):
    """A thread-safe record of what happened, in order."""

    def __init__(self):
        super().__init__()
        self._lock = threading.Lock()

    def add(self, what):
        with self._lock:
            self.append(what)


class HoldController:
    """Records begin() and the state replies, for launch.run."""

    def __init__(self, events, first_start=False):
        self.events = events
        self.stopping = threading.Event()
        self.first_start = first_start
        self.lock = threading.RLock()
        self.held = False
        self.busy = False
        self.shut = False
        self.begun = 0

    def can_quit(self):
        return True

    def pump(self):
        pass

    def state(self):
        self.events.add("state")
        return {"connected": False}

    def begin(self):
        self.begun += 1
        self.events.add("begin")

    def shutdown(self):
        self.shut = True


class Helper:
    """A stuck-DRS helper whose details may arrive late."""

    def __init__(self, info=None):
        self.value = info
        self.closed = False

    def info(self):
        return self.value

    def close(self):
        self.closed = True


class Window:
    def __init__(self, gone=False):
        self.code = 0 if gone else None
        self.pid = 4242

    def poll(self):
        return self.code

    def terminate(self):
        self.code = 1


class Run:
    """launch.run on a thread, with the test acting as the page."""

    def __init__(self, case, controller, helper=None, open_window=True,
                 hold_seconds=30, window=None, **extra):
        self.case = case
        self.controller = controller
        self.out = io.StringIO()
        self.window = window or Window()
        self.result = []
        kwargs = dict(open_window=open_window, out=self.out,
                      find=lambda: "edge.exe",
                      popen=lambda command: self.window,
                      alert=lambda text: None, close_wait=0.01,
                      make_profile=lambda path: None,
                      rescue=(lambda port: helper) if helper else None,
                      begin_after_page=True, hold_seconds=hold_seconds)
        kwargs.update(extra)
        self.thread = threading.Thread(
            target=lambda: self.result.append(launch.run(
                controller, "unused-profile", **kwargs)), daemon=True)
        self.thread.start()
        case.addCleanup(self.stop)

    def url(self):
        end = time.monotonic() + 10
        while time.monotonic() < end:
            match = re.search(r"http://127\.0\.0\.1:(\d+)/\?t=(\S+)",
                              self.out.getvalue())
            if match:
                return int(match.group(1)), match.group(2)
            time.sleep(0.01)
        self.case.fail("run() printed no address")

    def get_state(self):
        port, token = self.url()
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("GET", "/api/state",
                     headers={"Host": "127.0.0.1:%d" % port,
                              "X-DRS-Token": token})
        data = json.loads(conn.getresponse().read())
        conn.close()
        return data

    def stop(self):
        self.controller.stopping.set()
        self.thread.join(10)


def wait_until(test, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.01)
    return test()


# ----- the first DRS contact waits for the page -------------------

class HoldOrderTests(unittest.TestCase):
    def test_begin_waits_for_a_state_reply_with_the_helper(self):
        events = Events()
        controller = HoldController(events)
        run = Run(self, controller, helper=Helper({"port": 1, "token": "x"}))
        run.url()
        time.sleep(0.4)  # the server and loop are running; no page yet
        self.assertEqual(controller.begun, 0)
        self.assertTrue(controller.held)
        reply = run.get_state()
        self.assertEqual(reply["rescue"], {"port": 1, "token": "x"})
        self.assertTrue(wait_until(lambda: controller.begun == 1))
        self.assertEqual(events.index("state"), 0)
        self.assertLess(events.index("state"), events.index("begin"))
        self.assertFalse(controller.held)
        run.get_state()
        time.sleep(0.3)
        self.assertEqual(controller.begun, 1)  # once only

    def test_replies_without_the_helper_do_not_release_it(self):
        events = Events()
        controller = HoldController(events)
        helper = Helper(None)  # its port is not known yet
        run = Run(self, controller, helper=helper)
        self.assertNotIn("rescue", run.get_state())
        time.sleep(0.4)
        self.assertEqual(controller.begun, 0)
        helper.value = {"port": 2, "token": "y"}
        self.assertIn("rescue", run.get_state())
        self.assertTrue(wait_until(lambda: controller.begun == 1))
        served = [i for i, e in enumerate(events) if e == "state"]
        self.assertLess(served[-1], events.index("begin"))

    def test_with_no_helper_any_state_reply_releases_it(self):
        events = Events()
        controller = HoldController(events)
        run = Run(self, controller)  # practice run: no helper
        time.sleep(0.3)
        self.assertEqual(controller.begun, 0)
        run.get_state()
        self.assertTrue(wait_until(lambda: controller.begun == 1))

    def test_time_limit_begins_with_no_page(self):
        events = Events()
        controller = HoldController(events)
        Run(self, controller, helper=Helper(None), hold_seconds=0.3)
        self.assertTrue(wait_until(lambda: controller.begun == 1))
        self.assertNotIn("state", events)

    def test_no_window_begins_at_once(self):
        controller = HoldController(Events())
        Run(self, controller, open_window=False, hold_seconds=30)
        self.assertTrue(wait_until(lambda: controller.begun == 1, 3))

    def test_a_window_process_that_ended_does_not_begin_early(self):
        # A browser may hand its window to another process and exit.
        controller = HoldController(Events())
        Run(self, controller, helper=Helper(None), hold_seconds=30,
            window=Window(gone=True))
        time.sleep(0.4)
        self.assertEqual(controller.begun, 0)

    def test_first_start_never_begins_from_run(self):
        controller = HoldController(Events(), first_start=True)
        run = Run(self, controller, hold_seconds=0.2)
        run.get_state()
        time.sleep(0.5)
        self.assertEqual(controller.begun, 0)
        self.assertFalse(controller.held)

    def test_default_run_keeps_its_old_behaviour(self):
        # begin_after_page=False: run() never calls begin (tests and the
        # old callers build the controller themselves).
        controller = HoldController(Events())
        controller.stopping.set()
        code = launch.run(controller, "unused", open_window=False,
                          out=io.StringIO())
        self.assertEqual(code, 0)
        self.assertEqual(controller.begun, 0)


class Tripwire:
    """A DRS script module that records every scriptapp call."""

    def __init__(self, resolve, events):
        self.resolve = resolve
        self.events = events

    def scriptapp(self, name):
        self.events.add("drs")
        return self.resolve if name == "Resolve" else None


class RealControllerOrderTests(unittest.TestCase):
    """The real controller, the fake DRS and the real run() loop."""

    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.places = startup.Places.sandbox(self.root)
        self.events = Events()
        self.c = build_web(self.places, demo=demo.build_resolve(),
                           start_worker=False, auto_watch=True)
        self.c.first_start = False
        self.c.adapter._script_module = Tripwire(self.c.adapter._script_module
                                                 ._resolve, self.events)
        real_state = self.c.state

        def state():
            data = real_state()
            self.events.add("state")
            return data
        self.c.state = state

    def test_no_drs_call_before_the_page_has_the_helper(self):
        helper = Helper({"port": 3, "token": "z"})
        run = Run(self, self.c, helper=helper)
        run.url()
        time.sleep(0.5)
        self.c.pump()
        self.assertEqual(list(self.events), [])
        self.assertFalse(self.c._begun)
        self.assertIsNone(self.c.worker.thread_ident)  # no worker yet
        # A Refresh pressed during the hold is refused and calls nothing.
        ok, error = self.c.action("refresh", {})
        self.assertFalse(ok)
        self.assertEqual(error, wc.HELD_TEXT)
        self.assertNotIn("drs", self.events)
        reply = run.get_state()
        self.assertIn("rescue", reply)
        self.assertTrue(reply["waiting"])  # neutral words, not "cannot"
        self.assertTrue(wait_until(lambda: "drs" in self.events))
        self.assertLess(self.events.index("state"), self.events.index("drs"))
        self.assertTrue(wait_until(
            lambda: self.c.state()["connected"] is True))
        self.assertFalse(self.c.state()["waiting"])


class BeginTests(unittest.TestCase):
    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.places = startup.Places.sandbox(self.root)
        self.c = build_web(self.places, demo=demo.build_resolve(),
                           start_worker=False)
        self.addCleanup(self.c.shutdown)
        self.addCleanup(self.c.wait_idle)
        self.c.first_start = False
        self.connects = []
        real = self.c.adapter.connect

        def counting():
            self.connects.append(1)
            return real()
        self.c.adapter.connect = counting

    def test_begin_twice_connects_once_and_never_raises(self):
        self.c.begin()
        self.c.begin()
        self.assertTrue(self.c.wait_idle())
        self.assertEqual(len(self.connects), 1)
        self.assertTrue(self.c.state()["connected"])

    def test_begin_while_busy_never_raises(self):
        self.c.render_percent = 0  # busy: a refresh would be refused
        try:
            self.c.begin()
        finally:
            self.c.render_percent = None
        self.assertTrue(self.c.wait_idle())
        self.assertEqual(len(self.connects), 1)

    def test_refresh_before_begin_begins_once(self):
        self.assertEqual(self.c.action("refresh", {}), (True, None))
        self.assertTrue(self.c.wait_idle())
        self.assertTrue(self.c._begun)
        self.c.begin()  # run() releasing later does nothing more
        self.assertTrue(self.c.wait_idle())
        self.assertEqual(len(self.connects), 1)

    def test_waiting_until_the_first_connect_answers(self):
        self.assertTrue(self.c.state()["waiting"])
        self.c.begin()
        self.assertTrue(self.c.wait_idle())
        self.assertFalse(self.c.state()["waiting"])

    def test_building_the_controller_contacts_nothing(self):
        self.assertIsNone(self.c.worker.thread_ident)
        self.c.state()
        self.c.pump()
        self.assertEqual(self.connects, [])


class MainWebWiringTests(unittest.TestCase):
    def start(self, flags):
        with TempDir() as root, \
                mock.patch.object(entry, "APP_FOLDER", root), \
                mock.patch.object(entry, "build_web") as build, \
                mock.patch("tempfile.mkdtemp", return_value=root), \
                mock.patch("drs_companion.testing.demo."
                           "start_photo_preload"), \
                mock.patch.object(launch, "find_browser",
                                  return_value=r"C:\b.exe"), \
                mock.patch.object(launch, "run", return_value=0) as run:
            startup.save_browser(root, "edge")
            entry.main_web(flags, alert=lambda text: None)
        return build.call_args[1], run.call_args[1]

    def test_both_starts_hold_the_first_contact(self):
        for flags in ([], ["--demo"]):
            built, ran = self.start(flags)
            self.assertIs(built["start_worker"], False, flags)
            self.assertIs(ran["begin_after_page"], True, flags)
            self.assertTrue(20 <= ran["hold_seconds"] <= 30, flags)

    def test_only_the_real_start_keeps_the_pc_awake_and_flashes(self):
        _, real = self.start([])
        self.assertIs(real["awake"], launch.keep_awake)
        self.assertIs(real["flasher"], launch.flash_own_window)
        _, practice = self.start(["--demo"])
        self.assertIsNone(practice["awake"])
        self.assertIsNone(practice["flasher"])


class ServerReadyTests(unittest.TestCase):
    def test_page_ready_is_set_only_after_a_reply_with_the_helper(self):
        server = CompanionServer(HoldController(Events()))
        self.addCleanup(server.server_close)
        server.rescue = Helper(None)
        server.start()
        self.addCleanup(server.shutdown)

        def get():
            conn = http.client.HTTPConnection("127.0.0.1", server.port,
                                              timeout=5)
            conn.request("GET", "/api/state", headers={
                "Host": "127.0.0.1:%d" % server.port,
                "X-DRS-Token": server.token})
            conn.getresponse().read()
            conn.close()
        self.assertFalse(server.page_ready.is_set())
        get()
        self.assertFalse(server.page_ready.is_set())
        server.rescue.value = {"port": 9, "token": "t"}
        get()
        self.assertTrue(server.page_ready.is_set())


class WaitingPageTests(unittest.TestCase):
    def test_neutral_words_until_the_first_answer(self):
        js = read_js()
        self.assertTrue("if (s.waiting) return" in js)
        self.assertTrue("Contacting DaVinci Resolve" in js)
        # The page's own stand-in state (no reply yet) is "waiting" too.
        self.assertTrue("{ connected: false, waiting: true, log: []" in js)
        self.assertIn("s.waiting ? h('span', { class: 'pill' }, "
                      "'● Contacting DRS')", js)
        self.assertTrue("hash === 'waiting'" in js)


# ----- after DRS closes, say Launch DRS ---------------------------

from tests.test_auto_connect import AutoCase  # noqa: E402


class GoneWordsTests(AutoCase):
    def lost(self):
        notice = self.c.state()["notice"]
        return notice.startswith("DaVinci Resolve stopped answering.") and \
            "Refresh" in notice

    def test_lost_first_then_the_process_goes(self):
        self.resolve.failures["Resolve.GetProjectManager"] = None
        self.assertTrue(self.wait_for(self.lost))
        self.running = False
        self.assertTrue(self.wait_for(
            lambda: self.c.state()["notice"] == wc.GONE_TEXT))
        self.settle()
        state = self.c.state()
        self.assertEqual(state["notice"], wc.GONE_TEXT)  # it stays
        self.assertFalse(state["connected"])
        self.assertIsNone(self.c._auto_until)

    def test_lost_while_still_running_keeps_the_lost_words(self):
        self.resolve.failures["Resolve.GetProjectManager"] = None
        self.assertTrue(self.wait_for(self.lost))
        self.settle()
        self.assertTrue(self.lost())

    def test_companions_own_close_ends_on_launch_words(self):
        old = wc.EXIT_POLL_SECONDS
        wc.EXIT_POLL_SECONDS = 0.01
        self.addCleanup(setattr, wc, "EXIT_POLL_SECONDS", old)
        self.assertEqual(self.c.action("close_resolve", {}), (True, None))
        self.c.wait_idle()
        self.running = False
        self.assertTrue(self.wait_for(
            lambda: not self.c.state()["drsClosing"]))
        self.settle()
        state = self.c.state()
        self.assertEqual(state["notice"], wc.GONE_TEXT)
        self.assertIn("DaVinci Resolve has closed.", self.texts())
        self.assertEqual(self.texts().count(wc.GONE_TEXT), 0)

    def test_a_connect_to_a_closed_drs_says_launch(self):
        self.running = False
        self.c.adapter._process_check = lambda: False
        status = self.c.adapter._disconnected("", running=False)
        self.assertIn("Press Launch DRS", status.message)
        self.assertNotIn("Refresh", status.message)


class GoneAfterNoAnswerTests(AutoCase):
    start_closed = True  # DRS runs but scripting does not answer

    def test_does_not_answer_then_closed_says_launch(self):
        self.assertIn("does not answer", self.c.state()["notice"])
        self.settle()  # the process watch has seen DRS running
        self.running = False
        self.assertTrue(self.wait_for(
            lambda: self.c.state()["notice"] == wc.GONE_TEXT))
        self.assertFalse(self.c.status.resolve_running)

    def test_an_old_press_refresh_message_goes_when_drs_closes(self):
        self.settle()  # the process watch has seen DRS running
        with self.c.lock:
            self.c.notice = "Not connected to DaVinci Resolve. Press Refresh."
        self.running = False
        self.assertTrue(self.wait_for(
            lambda: self.c.state()["notice"] == wc.GONE_TEXT))
        # A job failing the same way afterwards keeps the Launch words.
        with self.c.lock:
            self.c._show_error(wc.ActionError(
                "Not connected to DaVinci Resolve. Press Refresh."))
        self.assertEqual(self.c.state()["notice"], wc.GONE_TEXT)


class PracticeRefreshAfterCloseTests(unittest.TestCase):
    def test_refresh_with_the_practice_drs_closed_says_launch(self):
        with TempDir() as root:
            resolve = demo.build_resolve()
            c = build_web(startup.Places.sandbox(root), demo=resolve,
                          start_worker=False)
            try:
                c.first_start = False
                c.begin()
                self.assertTrue(c.wait_idle())
                resolve.has_quit = True  # as after Close DRS
                self.assertEqual(c.action("refresh", {}), (True, None))
                self.assertTrue(c.wait_idle())
                notice = c.state()["notice"]
                self.assertIn("Press Launch DRS", notice)
                self.assertNotIn("Refresh", notice)
            finally:
                c.shutdown()
                c.wait_idle()


class OneLaunchButtonPageTests(unittest.TestCase):
    def test_one_launch_button_and_none_while_starting(self):
        js = read_js()
        # Changed on purpose in 0.4.9: the Waiting card has its own Launch
        # DRS. One per card, and only one card is ever shown (one chain).
        # Changed on purpose in 0.4.17: the left-over render copy card has
        # its own Launch DRS (shown instead of the others, never beside).
        self.assertEqual(js.count("act('launch_resolve')"), 3)
        for card in ("function disconnected(s)", "function unprovenCard(s)",
                     "function leftoverCard(s)"):
            body = js.split(card)[1].split("\n}\n")[0]
            self.assertEqual(body.count("act('launch_resolve')"), 1, card)
        self.assertIn("  if (s.blocked) out.push(blockedCard(s));\n"
                      "  else if (s.unproven && !s.connected) "
                      "out.push(unprovenCard(s));\n"
                      "  else if (!s.connected) out.push(disconnected(s));",
                      js)
        # None while DRS starts or runs without answering.
        self.assertIn("const offerLaunch = !s.drsStarting && !u.running;", js)
        self.assertIn("offerLaunch ? btn('Launch DRS'", js)
        self.assertFalse("Launch DaVinci Resolve" in js)
        starting = js.split("if (s.drsStarting) return")[1].split(
            "\n  return ")[0]
        self.assertFalse("btn(" in starting)
        waiting = js.split("if (s.waiting) return")[1].split(
            "if (s.drsStarting)")[0]
        self.assertFalse("btn(" in waiting)

    def test_new_project_name_box_starts_empty(self):
        page_has(self, "btn('New project', () => { ui.newProject = true; "
                 "ui.newName = ''; render(); }")
        self.assertFalse("ui.newName = s.project" in read_js())

    def test_end_drs_question_says_launch(self):
        page_has(self, "then press Launch DRS.')) return;")


# ----- one Companion at a time -----------------------------------

class FakeKernel:
    def __init__(self, handle=77, error=0, boom=False):
        self.handle, self.error, self.boom = handle, error, boom
        self.made, self.closed = [], []

    def CreateMutexW(self, security, owner, name):  # noqa: N802
        if self.boom:
            raise OSError("no")
        self.made.append((security, owner, name))
        return self.handle

    def CloseHandle(self, handle):  # noqa: N802
        self.closed.append(handle)
        return 1


class SingleLockTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(startup._HELD.clear)

    def lock(self, kernel):
        return startup.hold_single_lock(
            "TestName", kernel32=kernel, last_error=lambda: kernel.error)

    def test_the_name_setup_checks(self):
        self.assertEqual(startup.LOCK_NAME, "DRSCompanionRunning_B0C9BE18")

    def test_first_copy_holds_and_keeps_the_handle(self):
        kernel = FakeKernel()
        self.assertTrue(self.lock(kernel))
        self.assertEqual(kernel.made, [(None, False, "TestName")])
        self.assertEqual(startup._HELD["TestName"], 77)
        self.assertEqual(kernel.closed, [])

    def test_second_copy_is_refused(self):
        kernel = FakeKernel(handle=78, error=183)
        self.assertFalse(self.lock(kernel))
        self.assertEqual(kernel.closed, [78])
        self.assertNotIn("TestName", startup._HELD)

    def test_a_lock_that_cannot_be_made_never_blocks(self):
        self.assertTrue(self.lock(FakeKernel(handle=0, error=5)))
        self.assertTrue(self.lock(FakeKernel(boom=True)))

    def test_not_windows_never_blocks(self):
        with mock.patch.object(startup.sys, "platform", "linux"):
            self.assertTrue(startup.hold_single_lock("TestName"))

    @unittest.skipUnless(os.name == "nt", "Windows mutex")
    def test_real_windows_mutex_under_a_test_name(self):
        name = "DRSCompanionTest_%d_%d" % (os.getpid(), time.time_ns())
        self.assertTrue(startup.hold_single_lock(name))
        self.assertFalse(startup.hold_single_lock(name))
        self.assertIn(name, startup._HELD)
        import ctypes
        ctypes.WinDLL("kernel32").CloseHandle(startup._HELD.pop(name))


class MainLockTests(unittest.TestCase):
    def run_main(self, argv, held=True):
        asked, boxes = [], []

        def lock():
            asked.append(1)
            return held
        with mock.patch.object(entry, "main_web", return_value=0) as web, \
                mock.patch.object(startup, "check_ready", return_value=0):
            code = entry.main(argv, alert=boxes.append, lock=lock)
        return code, web, asked, boxes

    def test_second_start_is_refused_with_plain_words(self):
        for argv in ([], ["--demo"], ["--no-window"]):
            code, web, asked, boxes = self.run_main(argv, held=False)
            self.assertEqual(code, 1)
            web.assert_not_called()
            self.assertEqual(asked, [1])
            self.assertEqual(boxes, [startup.ALREADY_RUNNING_TEXT])
        text = startup.ALREADY_RUNNING_TEXT
        self.assertIn("already running", text)
        self.assertIn("closes by itself when the render ends", text)
        # A closed window stops Companion about 3 seconds later, so the
        # words say a few seconds; a DRS that hangs holds Companion until
        # DRS is closed, so the words say what to do then.
        self.assertLessEqual(launch.QUICK_EXIT_SECONDS, 5)
        self.assertIn("wait a few seconds", text)
        self.assertNotIn("half a minute", text)
        self.assertIn("DRS may be stuck: close DRS", text)
        self.assertIn("Task Manager", text)

    def test_with_a_console_it_is_printed_and_no_box_is_shown(self):
        out = io.StringIO()
        with mock.patch.object(entry, "main_web", return_value=0) as web, \
                mock.patch.object(entry, "message_box") as box, \
                mock.patch("sys.stdout", out):
            code = entry.main([], lock=lambda: False)
        self.assertEqual(code, 1)
        web.assert_not_called()
        box.assert_not_called()
        self.assertIn(startup.ALREADY_RUNNING_TEXT, out.getvalue())

    def test_first_start_goes_on(self):
        code, web, asked, boxes = self.run_main([])
        self.assertEqual(code, 0)
        web.assert_called_once()
        self.assertEqual((asked, boxes), ([1], []))

    def test_check_and_unknown_flags_never_take_it(self):
        for argv in (["--check"], ["--nonsense"]):
            _, web, asked, _ = self.run_main(argv, held=False)
            self.assertEqual(asked, [])
            web.assert_not_called()


class StopController:
    def __init__(self):
        self.stopping = threading.Event()
        self.quit_ok = True

    def can_quit(self):
        return self.quit_ok


class Seen:
    def __init__(self, last_seen):
        self.last_seen = last_seen


class WindowExitTests(unittest.TestCase):
    """When Companion stops after its window closes (times are made up)."""

    def follow(self, window, ended_at, last_seen, started=0.0):
        watch = launch.WindowWatch(window, started)
        t = started
        while t < ended_at:  # the loop turns every 0.1 s while it is open
            watch.tick(t, last_seen)
            t += 0.1
        window.code = 0
        watch.tick(ended_at, last_seen)
        return watch

    @staticmethod
    def walk(watch, start, end, server):
        """The loop turning every 0.1 s from ``start`` to ``end``."""
        t = start
        while t <= end + 1e-9:
            watch.tick(t, server.last_seen)
            t += 0.1

    def stop(self, controller, server, window, watch, now):
        return launch.should_stop(controller, server, window, now=now,
                                  watch=watch)

    def test_a_real_window_closed_stops_about_three_seconds_later(self):
        c, window = StopController(), Window()
        server = Seen(59.9)
        watch = self.follow(window, 60.0, server.last_seen)
        watch.tick(61.0, server.last_seen)
        self.assertFalse(self.stop(c, server, window, watch, 61.0))
        watch.tick(63.1, server.last_seen)
        self.assertTrue(self.stop(c, server, window, watch, 63.1))

    def test_never_while_work_runs(self):
        c, window = StopController(), Window()
        c.quit_ok = False  # a render or job runs
        server = Seen(59.9)
        watch = self.follow(window, 60.0, server.last_seen)
        watch.tick(500.0, server.last_seen)
        self.assertFalse(self.stop(c, server, window, watch, 500.0))
        c.quit_ok = True  # the render ended
        self.assertTrue(self.stop(c, server, window, watch, 500.1))

    def test_never_while_the_window_process_runs(self):
        # A reload keeps the window process running, however long the
        # page is quiet.
        c, window = StopController(), Window()
        watch = launch.WindowWatch(window, 0.0)
        watch.tick(0.1, 0.0)
        watch.tick(900.0, 0.0)
        self.assertFalse(self.stop(c, Seen(0.0), window, watch, 900.0))

    def test_a_hand_off_keeps_the_long_wait(self):
        # The browser handed its window to another process and exited at
        # once: only 30 seconds with no page request count.
        c, window = StopController(), Window()
        server = Seen(0.0)
        watch = self.follow(window, 1.0, 0.0)
        for t in (2.0, 10.0, 20.0):
            self.walk(watch, watch._last_tick + 0.1, t, server)
            server.last_seen = t  # the page still asks
            self.walk(watch, t + 0.1, t + 3.5, server)
            self.assertFalse(self.stop(c, server, window, watch, t + 3.5))
        self.walk(watch, watch._last_tick + 0.1, 49.0, server)
        self.assertFalse(self.stop(c, server, window, watch, 49.0))
        self.walk(watch, 49.1, 51.0, server)
        self.assertTrue(self.stop(c, server, window, watch, 51.0))

    def test_a_page_request_after_the_end_means_it_lives_elsewhere(self):
        c, window = StopController(), Window()
        server = Seen(59.9)
        watch = self.follow(window, 60.0, server.last_seen)
        server.last_seen = 61.0
        watch.tick(61.0, server.last_seen)
        watch.tick(64.0, server.last_seen)
        self.assertFalse(self.stop(c, server, window, watch, 64.0))

    def test_a_held_loop_never_stops_under_an_open_hand_off_window(self):
        # A DRS call that hangs holds all of Python: the page's requests
        # are not answered meanwhile, so that silence never counts.
        c, window = StopController(), Window()
        server = Seen(0.0)
        watch = self.follow(window, 1.0, 0.0)
        self.walk(watch, 1.1, 5.0, server)
        server.last_seen = 5.0
        self.walk(watch, 5.0, 5.0, server)
        watch.tick(85.0, server.last_seen)  # 80 seconds held
        self.assertFalse(self.stop(c, server, window, watch, 85.0))
        self.walk(watch, 85.1, 86.0, server)
        self.assertFalse(self.stop(c, server, window, watch, 86.0))
        # Without the page asking again, the long wait counts from there.
        self.walk(watch, 86.1, 116.2, server)
        self.assertTrue(self.stop(c, server, window, watch, 116.2))

    def test_a_window_closed_while_held_stops_soon_after_drs_answers(self):
        c, window = StopController(), Window()
        server = Seen(59.9)
        watch = launch.WindowWatch(window, 0.0)
        for step in range(600):
            watch.tick(step / 10, server.last_seen)
        window.code = 0  # closed during an 80-second hold
        watch.tick(140.0, server.last_seen)  # the loop runs again
        self.assertFalse(self.stop(c, server, window, watch, 140.0))
        watch.tick(143.1, server.last_seen)
        self.assertTrue(self.stop(c, server, window, watch, 143.1))

    def test_a_hand_off_hidden_by_a_held_loop_keeps_the_long_wait(self):
        c, window = StopController(), Window()
        server = Seen(0.0)
        watch = launch.WindowWatch(window, 0.0)
        watch.tick(0.1, 0.0)  # seen running once
        window.code = 0  # handed off and gone while Python was held
        watch.tick(40.0, 0.0)
        self.walk(watch, 40.1, 44.0, server)
        self.assertFalse(self.stop(c, server, window, watch, 44.0))

    def test_old_rule_without_a_watch_is_unchanged(self):
        c, window = StopController(), Window(gone=True)
        server = Seen(0.0)
        self.assertFalse(launch.should_stop(c, server, window, now=29.0))
        self.assertTrue(launch.should_stop(c, server, window, now=31.0))

    def test_run_stops_soon_after_a_real_window_closes(self):
        controller = HoldController(Events())
        window = Window()
        with mock.patch.object(launch, "REAL_WINDOW_SECONDS", 0.3), \
                mock.patch.object(launch, "QUICK_EXIT_SECONDS", 0.3):
            run = Run(self, controller, window=window, hold_seconds=0.1)
            run.url()
            time.sleep(0.5)
            closed = time.monotonic()
            window.code = 0
            run.thread.join(10)
        self.assertFalse(run.thread.is_alive())
        self.assertLess(time.monotonic() - closed, 5)
        self.assertTrue(controller.shut)


# ----- version and Help ------------------------------------------

class HelpCase(unittest.TestCase):
    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.places = startup.Places.sandbox(os.path.join(self.root, "box"))
        os.makedirs(self.places.app_folder)
        self.c = build_web(self.places, demo=demo.build_resolve(),
                           start_worker=False)
        self.addCleanup(self.c.shutdown)
        self.opened, self.noted = [], []
        self.c.opener = self.opened.append
        self.c.notepad = self.noted.append
        self.app = os.path.join(self.root, "app")
        os.makedirs(self.app)
        self.c.guide_folder = self.app


class HelpTests(HelpCase):
    def test_version_is_in_the_state(self):
        self.assertEqual(self.c.state()["version"], __version__)

    def test_installed_guide_is_opened(self):
        write_file(os.path.join(self.app, "how-to-use.md"), "# guide")
        write_file(os.path.join(self.app, "docs", "how-to-use.md"), "x")
        self.assertEqual(self.c.action("open_guide", {}), (True, None))
        self.assertEqual(self.opened,
                         [os.path.join(self.app, "how-to-use.md")])

    def test_source_copy_guide_is_in_docs(self):
        path = os.path.join(self.app, "docs", "how-to-use.md")
        write_file(path, "# guide")
        self.assertEqual(self.c.action("open_guide", {}), (True, None))
        self.assertEqual(self.opened, [path])

    def test_md_with_no_program_falls_back_to_notepad(self):
        path = os.path.join(self.app, "how-to-use.md")
        write_file(path, "# guide")

        def no_program(target):
            raise OSError("No application is associated")
        self.c.opener = no_program
        self.assertEqual(self.c.action("open_guide", {}), (True, None))
        self.assertEqual(self.noted, [path])

    def test_missing_guide_is_said_plainly(self):
        ok, error = self.c.action("open_guide", {})
        self.assertFalse(ok)
        self.assertIn("guide", error)
        self.assertEqual((self.opened, self.noted), ([], []))

    def test_guide_is_never_looked_for_in_the_sandbox(self):
        write_file(os.path.join(self.places.app_folder, "how-to-use.md"), "")
        ok, _ = self.c.action("open_guide", {})
        self.assertFalse(ok)

    def test_real_controller_looks_in_the_app_folder(self):
        from drs_companion.logic import paths
        c = build_web(self.places, demo=demo.build_resolve(),
                      start_worker=False)
        self.addCleanup(c.shutdown)
        self.assertEqual(c.guide_folder, paths.app_folder())

    def test_log_folder_is_the_settings_folder(self):
        self.assertEqual(self.c.action("open_logs", {}), (True, None))
        self.assertEqual(self.opened,
                         [os.path.dirname(self.places.config_path)])

    def test_help_works_while_not_connected_or_busy(self):
        write_file(os.path.join(self.app, "how-to-use.md"), "# guide")
        self.c.render_percent = 0
        try:
            self.assertEqual(self.c.action("open_guide", {}), (True, None))
            self.assertEqual(self.c.action("open_logs", {}), (True, None))
        finally:
            self.c.render_percent = None


class TopBarPins(unittest.TestCase):
    """The pictures at 760, 960 and 1280 wide are the full proof."""

    def test_buttons_wrap_and_the_name_keeps_its_room(self):
        from drs_companion.web.server import STATIC_DIR
        with open(os.path.join(STATIC_DIR, "app.css"),
                  encoding="utf-8") as handle:
            css = handle.read()
        buttons = re.findall(r"\.topbtns\{([^}]*)\}", css)
        self.assertTrue(buttons)
        for part in ("flex-wrap:wrap", "min-width:0", "flex:0 1 auto"):
            self.assertIn(part, buttons[0])
        # Changed on purpose in 0.4.11: the name keeps 260px and wraps
        # rather than ending in "..." (test_0411_fixes.py has the rules).
        self.assertIn(".topbar .brand{flex:1 1 0;min-width:min(260px,100%)}",
                      css)
        page_has(self, "h('div', { class: 'topbtns' },")
        js = read_js()
        group = js.split("h('div', { class: 'topbtns' },")[1].split(
            "\n}")[0]
        self.assertIn("btn('Close Companion', closeCompanion, '')", group)


class HelpPageTests(unittest.TestCase):
    def test_version_and_help_on_the_page(self):
        page_has(self, "'Version ' + s.version")
        page_has(self, "btn('Help', () => { ui.help = true; render(); }")
        page_has(self, "else if (ui.help) out.push(helpDialog(s));")
        page_has(self, "act('open_guide')")
        page_has(self, "act('open_logs')")


# ----- keep the PC awake, flash when done ------------------------

class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class AwakeWatchTests(unittest.TestCase):
    def make(self):
        self.calls, self.flashes, self.clock = [], [], Clock()
        return launch.AwakeWatch(self.calls.append,
                                 lambda: self.flashes.append(1),
                                 clock=self.clock)

    def test_on_and_off_once_each(self):
        watch = self.make()
        for busy in (False, True, True, True, False, False):
            watch.update(busy)
        self.assertEqual(self.calls, [True, False])

    def test_flash_only_after_a_long_job(self):
        watch = self.make()
        watch.update(True)
        self.clock.now = 5
        watch.update(False)
        self.assertEqual(self.flashes, [])
        watch.update(True)
        self.clock.now = 5 + launch.LONG_JOB_SECONDS
        watch.update(False)
        self.assertEqual(self.flashes, [1])

    def test_clear_turns_it_off_only_if_on(self):
        watch = self.make()
        watch.clear()
        self.assertEqual(self.calls, [])
        watch.update(True)
        watch.clear()
        watch.clear()
        self.assertEqual(self.calls, [True, False])

    def test_a_failing_windows_call_never_stops_companion(self):
        def boom(on):
            raise OSError("no")
        watch = launch.AwakeWatch(boom, lambda: 1 / 0, clock=Clock())
        watch.update(True)
        watch.clock.now = 99
        watch.update(False)
        watch.clear()

    def test_keep_awake_flags(self):
        # On: a one-time reset of the sleep timer (no lasting request),
        # so a Companion held by a hung DRS call stops keeping the PC up.
        class Kernel:
            def __init__(self):
                self.flags = []

            def SetThreadExecutionState(self, flags):  # noqa: N802
                self.flags.append(flags)
                return 1
        kernel = Kernel()
        launch.keep_awake(True, kernel32=kernel)
        launch.keep_awake(False, kernel32=kernel)
        self.assertEqual(kernel.flags, [0x00000001, 0x80000000])

    def test_asks_again_while_work_goes_on(self):
        watch = self.make()
        watch.update(True)
        self.clock.now = launch.AWAKE_PULSE_SECONDS - 1
        watch.update(True)
        self.assertEqual(self.calls, [True])
        self.clock.now = launch.AWAKE_PULSE_SECONDS + 1
        watch.update(True)
        self.assertEqual(self.calls, [True, True])
        self.assertLess(launch.AWAKE_PULSE_SECONDS, 60)

    def test_not_kept_awake_while_drs_does_not_answer(self):
        watch = self.make()
        watch.update(True)
        self.clock.now = 100
        watch.update(True, True)  # shown as not answering
        self.clock.now = 200
        watch.update(True, True)
        self.assertEqual(self.calls, [True, False])
        self.assertEqual(self.flashes, [])  # nothing finished
        watch.update(True)  # it answers again, still working
        self.assertEqual(self.calls, [True, False, True])

    def test_flash_needs_exactly_one_own_window(self):
        flashed = []
        windows = [(1, 42, "DRS Companion", True), (2, 7, "Other", True)]
        self.assertTrue(launch.flash_own_window(
            42, windows=lambda: windows, flash=flashed.append))
        self.assertEqual(flashed, [1])
        self.assertFalse(launch.flash_own_window(
            42, windows=lambda: windows + [(3, 42, "DRS Companion", True)],
            flash=flashed.append))
        self.assertFalse(launch.flash_own_window(
            9, windows=lambda: windows, flash=flashed.append))
        self.assertEqual(flashed, [1])


class BusyController(HoldController):
    def __init__(self, busy_steps, boom_after=None):
        super().__init__(Events())
        self.steps = list(busy_steps)
        self.boom_after = boom_after
        self.pumps = 0

    def pump(self):
        self.pumps += 1
        if self.boom_after is not None and self.pumps > self.boom_after:
            raise RuntimeError("pump failed")
        if self.steps:
            self.busy = self.steps.pop(0)
        else:
            self.stopping.set()


class RunAwakeTests(unittest.TestCase):
    def run_app(self, controller, flasher=None):
        calls = []
        code = None
        try:
            code = launch.run(controller, "unused", open_window=True,
                              out=io.StringIO(), find=lambda: "edge.exe",
                              popen=lambda command: Window(),
                              close_wait=0.01, make_profile=lambda p: None,
                              awake=calls.append, flasher=flasher)
        except RuntimeError:
            pass
        return code, calls

    def test_busy_turns_it_on_and_off(self):
        code, calls = self.run_app(BusyController([True, True, False]))
        self.assertEqual(code, 0)
        self.assertEqual(calls, [True, False])

    def test_finally_clears_it_when_the_loop_fails(self):
        _, calls = self.run_app(BusyController([True, True], boom_after=1))
        self.assertEqual(calls, [True, False])

    def test_stopping_while_busy_clears_it(self):
        controller = BusyController([True])
        controller.can_quit = lambda: not controller.steps
        _, calls = self.run_app(controller)
        self.assertEqual(calls[-1], False)

    def test_drs_not_answering_lets_the_pc_sleep(self):
        controller = BusyController([True, True, True, False])
        controller.not_answering = True
        _, calls = self.run_app(controller)
        self.assertNotIn(True, calls)

    def test_no_awake_given_calls_nothing(self):
        code = launch.run(BusyController([True, False]), "unused",
                          open_window=False, out=io.StringIO())
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
