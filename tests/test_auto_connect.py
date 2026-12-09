"""Companion notices DRS by itself, on the fake DRS only.

After Launch it connects once DRS answers; it notices a project opening
after DRS's blank untitled project; it shows not connected when DRS is
gone (closed, crashed or found lost by a job). The quiet check runs on the
worker when it is idle, is never busy, and queues a connect only on a
change. The blank untitled project is not a project: going to it resets
nothing.
"""

import subprocess
import threading
import unittest

from drs_companion import startup
from drs_companion.__main__ import build_web
from drs_companion.adapter import connection
from drs_companion.adapter import worker as worker_module
from drs_companion.adapter.resolve_adapter import Status
from drs_companion.testing import demo
from drs_companion.web import controller as wc
from tests.helpers import TempDir


class Switchable:
    """A script module whose DRS answers only once ``open`` is set."""

    def __init__(self, resolve):
        self.resolve = resolve
        self.open = False
        self.asked = 0

    def scriptapp(self, name):
        self.asked += 1
        return self.resolve if self.open and name == "Resolve" else None


class AutoCase(unittest.TestCase):
    start_blank = False
    start_closed = False
    no_project = False

    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        for module, name, value in ((worker_module, "IDLE_SECONDS", 0.02),
                                    (wc, "WATCH_POLL_SECONDS", 0.02)):
            self.addCleanup(setattr, module, name, getattr(module, name))
            setattr(module, name, value)
        self.places = startup.Places.sandbox(self.root)
        self.resolve = demo.build_resolve()
        manager = self.resolve.project_manager
        self.real = manager.current
        if self.start_blank:
            self.blank = self.resolve.add_unsaved_project("Untitled Project")
        if self.no_project:
            manager.current = None
        self.c = build_web(self.places, demo=self.resolve,
                           start_worker=False)
        self.c._auto_watch = True
        self.running = True
        self.c.adapter.resolve_process_running = lambda: self.running
        self.module = Switchable(self.resolve)
        self.module.open = not self.start_closed
        self.c.adapter._script_module = self.module
        self.connects = []
        real_connect = self.c.adapter.connect

        def counting():
            self.connects.append(1)
            return real_connect()
        self.c.adapter.connect = counting
        self.addCleanup(self.c.shutdown)
        self.c.first_start = False
        self.c.begin()
        self.assertTrue(self.c.wait_idle())

    def wait_for(self, test, seconds=5.0):
        end = wc._clock() + seconds
        while wc._clock() < end:
            self.c.pump()
            if test():
                return True
            threading.Event().wait(0.01)
        return False

    def settle(self, seconds=0.3):
        self.wait_for(lambda: False, seconds)

    def texts(self):
        return [line["text"] for line in self.c.state()["log"]]


class BlankThenProjectTests(AutoCase):
    start_blank = True

    def test_connect_on_untitled_then_a_project_opens(self):
        state = self.c.state()
        self.assertTrue(state["connected"])
        self.assertEqual(state["project"], "Untitled Project")
        self.assertIsNone(self.c._project_seen)  # blank is not a project
        self.settle()
        self.assertEqual(len(self.connects), 1)  # no connect on a timer
        self.resolve.project_manager.current = self.real
        self.assertTrue(self.wait_for(
            lambda: self.c._project_seen == self.real.uid))
        self.assertTrue(self.c.wait_idle())
        self.assertEqual(len(self.connects), 2)  # exactly one more
        state = self.c.state()
        self.assertEqual(state["project"], "Sample Trip")
        self.assertTrue(state["clips"])
        self.assertTrue(state["photos"]["available"])


class BlankAfterProjectTests(AutoCase):
    def test_blank_after_a_project_resets_nothing_and_relists(self):
        self.assertEqual(self.c.action("set_timing", {"total": 90}),
                         (True, None))
        self.c.photos.items = [{"id": "p9", "name": "A.JPG", "thumb": "",
                                "ticked": False, "camera": ""}]
        blank = self.resolve.add_unsaved_project("Untitled Project")
        self.assertTrue(self.wait_for(
            lambda: self.c.state()["project"] == "Untitled Project"))
        self.assertTrue(self.c.wait_idle())
        self.assertEqual(self.c.settings.max_total_seconds, 90)
        self.assertEqual(self.c._project_seen, self.real.uid)
        self.assertTrue(self.c._relist)
        restored = []
        self.c._restore_photos = lambda: restored.append(1)
        count = len(self.connects)
        self.settle()
        self.assertEqual(len(self.connects), count)  # asked once only
        self.resolve.project_manager.current = self.real
        self.assertTrue(self.wait_for(lambda: restored == [1]))
        self.assertEqual(self.c.settings.max_total_seconds, 90)
        self.assertIsNotNone(blank)

    def test_blank_keeps_the_ticks_and_the_cut_list(self):
        self.c.action("auto_pick", {})
        self.c.wait_idle()
        self.c.action("plan_cuts", {})
        self.c.wait_idle()
        ticked = {uid for uid, on in self.c.ticks.items() if on}
        self.assertTrue(ticked)
        self.assertTrue(self.c.state()["plan"]["cuts"])
        self.resolve.add_unsaved_project("Untitled Project")
        self.assertTrue(self.wait_for(
            lambda: self.c.state()["project"] == "Untitled Project"))
        self.assertTrue(self.c.wait_idle())
        self.assertEqual({u for u, on in self.c.ticks.items() if on},
                         ticked)
        self.assertTrue(self.c.state()["plan"]["cuts"])
        self.resolve.project_manager.current = self.real
        self.assertTrue(self.wait_for(
            lambda: self.c.state()["project"] == "Sample Trip"))
        self.assertTrue(self.c.wait_idle())
        self.c.pump()
        self.assertEqual({u for u, on in self.c.ticks.items() if on},
                         ticked)
        self.assertTrue(self.c.state()["plan"]["cuts"])
        self.assertFalse(any("cut list was cleared" in t
                             for t in self.texts()))

    def test_a_change_while_busy_is_asked_again(self):
        self.c.render_percent = 0  # Resolve works
        try:
            with self.c.lock:
                self.c._connected(Status(True, project="Other",
                                         project_id="other-id"))
            self.assertEqual(self.c._project_seen, self.real.uid)
            self.assertNotEqual(self.c._handled_key, "other-id")
        finally:
            self.c.render_percent = None
            self.c.wait_idle()


class QuietCheckTests(AutoCase):
    def test_the_check_is_never_busy(self):
        seen = []
        stop = threading.Event()

        def look():
            while not stop.is_set():
                seen.append((self.c.worker.busy, self.c.worker.current_job))
                threading.Event().wait(0.005)
        thread = threading.Thread(target=look)
        thread.start()
        self.settle(0.3)
        stop.set()
        thread.join()
        self.assertTrue(seen)
        self.assertTrue(all(busy is False and job is None
                            for busy, job in seen), seen[:5])
        self.assertIsNone(self.c.state()["job"])

    def test_nothing_changes_nothing_is_queued(self):
        count = len(self.connects)
        self.settle()
        self.assertEqual(len(self.connects), count)


class GoneTests(AutoCase):
    def test_closed_by_the_person_shows_not_connected(self):
        self.running = False
        self.assertTrue(self.wait_for(
            lambda: not self.c.state()["connected"]))
        state = self.c.state()
        self.assertEqual(state["notice"], wc.GONE_TEXT)
        self.assertTrue(self.c._closed_by_us)  # the restart guard is armed

    def test_one_unknown_or_single_miss_is_not_gone(self):
        answers = iter([False, True] * 50)
        self.c.adapter.resolve_process_running = lambda: next(answers, True)
        self.settle()
        self.assertTrue(self.c.state()["connected"])

    def test_drs_that_stops_answering_shows_not_connected(self):
        self.resolve.failures["Resolve.GetProjectManager"] = None
        self.assertTrue(self.wait_for(
            lambda: not self.c.state()["connected"]))
        self.assertEqual(self.c.state()["notice"], wc.LOST_TEXT)

    def test_one_failed_check_reconnects_by_itself(self):
        real = self.resolve.__class__.GetProjectManager
        failed = []

        def once(fake):
            if not failed:
                failed.append(1)
                raise RuntimeError("scripting hiccup")
            return real.__wrapped__(fake)
        self.resolve.failures["Resolve.GetProjectManager"] = once
        self.assertTrue(self.wait_for(
            lambda: not self.c.state()["connected"]))
        self.assertIsNotNone(self.c._auto_until)  # keeps trying
        self.assertTrue(self.wait_for(
            lambda: self.c.state()["connected"]))
        self.assertEqual(self.c.state()["notice"], "")

    def test_lost_in_a_job_shows_not_connected(self):
        self.c._auto_watch = False
        self.c.worker.idle_check = None
        self.c.adapter._lost("pipe closed")
        self.c.pump()
        state = self.c.state()
        self.assertFalse(state["connected"])
        self.assertEqual(state["notice"], wc.LOST_TEXT)

    def test_reopened_drs_connects_by_itself_and_relists(self):
        self.running = False
        self.assertTrue(self.wait_for(
            lambda: not self.c.state()["connected"]))
        restored = []
        self.c._restore_photos = lambda: restored.append(1)
        self.running = True
        self.assertTrue(self.wait_for(
            lambda: self.c.state()["connected"]))
        self.assertTrue(self.wait_for(lambda: restored == [1]))


class LaunchTests(AutoCase):
    start_closed = True

    def test_launch_then_connects_when_drs_answers(self):
        self.assertFalse(self.c.state()["connected"])
        self.assertIsNotNone(self.c._auto_until)  # running, no answer yet
        before = sum("does not answer" in t for t in self.texts())
        self.settle()
        self.assertGreater(self.module.asked, 3)  # it keeps trying
        self.assertEqual(sum("does not answer" in t for t in self.texts()),
                         before)  # quietly
        self.module.open = True
        self.assertTrue(self.wait_for(
            lambda: self.c.state()["connected"]))
        self.assertIsNone(self.c._auto_until)

    def test_launch_opens_the_window(self):
        self.c._auto_until = None
        self.running = False  # 0.4.2: Launch is refused while DRS runs
        self.c.adapter._exists = lambda path: True
        self.assertEqual(self.c.action("launch_resolve", {}), (True, None))
        self.assertIsNotNone(self.c._auto_until)
        self.assertIn("connects by itself", " ".join(self.texts()))

    def test_after_about_three_minutes_it_says_so_and_stops(self):
        self.assertEqual(wc.AUTO_CONNECT_SECONDS, 180)
        self.c._auto_until = wc._clock() - 1
        self.c.pump()
        self.assertIn(wc.SILENT_TEXT, self.c.state()["notice"])
        asked = self.module.asked
        self.settle()
        self.assertEqual(self.module.asked, asked)  # no more tries


class NoProjectTests(AutoCase):
    no_project = True

    def test_connected_with_no_project_then_one_opens(self):
        state = self.c.state()
        self.assertTrue(state["connected"])
        self.assertEqual(state["notice"], "")  # no "Open a project" notice
        self.resolve.project_manager.current = self.real
        self.assertTrue(self.wait_for(
            lambda: bool(self.c.state()["clips"])))


class ConnectFailTests(AutoCase):
    def test_a_failed_connect_shows_not_connected(self):
        with self.c.lock:
            self.c._connect_failed(RuntimeError("boom"))
        self.assertFalse(self.c.state()["connected"])


class TasklistTests(unittest.TestCase):
    def test_a_failed_tasklist_is_unknown(self):
        def runner(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 1, "", "error")
        if connection.sys.platform == "win32":
            self.assertIsNone(connection.resolve_running(runner))

    def test_a_good_tasklist_is_read(self):
        def runner(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 0, "Resolve.exe 1 x", "")
        if connection.sys.platform == "win32":
            self.assertTrue(connection.resolve_running(
                runner, copies=lambda: []))  # not this PC's


if __name__ == "__main__":
    unittest.main()
