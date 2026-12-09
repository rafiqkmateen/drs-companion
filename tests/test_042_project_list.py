"""0.4.2: DRS waiting for a project (its project list up) is said plainly.

Proven on real DRS: with its project list up, GetCurrentPage()
returns None. Companion notices this while connected and at the first
connect, after two readings in a row, never while its own work runs or DRS
closes. It says so and minimizes its own window once per episode; when a
page returns the words go and DRS is read again. Tests never touch a real
window.
"""

import threading
import unittest

from drs_companion import startup
from drs_companion.__main__ import build_web
from drs_companion.adapter import worker as worker_module
from drs_companion.testing import demo
from drs_companion.web import controller as wc
from drs_companion.web import launch
from tests.helpers import TempDir


class FakeListTests(unittest.TestCase):
    def test_project_list_gives_no_page_and_refuses_pages(self):
        resolve = demo.build_resolve()
        resolve.project_list_open = True
        self.assertIsNone(resolve.GetCurrentPage())
        self.assertFalse(resolve.OpenPage("edit"))
        resolve.project_list_open = False
        self.assertEqual(resolve.GetCurrentPage(), "edit")


def page_line(number):
    return ("[0x000057b8] | SyManager.Signals    | INFO  | 2026-12-04 "
            "19:06:34,630 | Main view page is changed to %d\n" % number)


class LogConfirmsTests(unittest.TestCase):
    """No page AND (when the log is readable) the last page change is 12."""

    def adapter(self, log):
        from drs_companion.adapter.resolve_adapter import ResolveAdapter
        from drs_companion.testing.fake_resolve import FakeScriptModule
        self.resolve = demo.build_resolve()
        self.resolve.project_list_open = True
        a = ResolveAdapter(script_module=FakeScriptModule(self.resolve),
                           process_check=lambda: True,
                           page_log=lambda: log)
        self.assertTrue(a.connect().connected)
        return a

    def test_last_page_change_12_confirms(self):
        a = self.adapter(page_line(3) + page_line(12))
        self.assertTrue(a.status().project_list)
        self.assertTrue(a.peek()[2])

    def test_other_last_page_is_no_alarm(self):
        a = self.adapter(page_line(12) + page_line(3))
        self.assertFalse(a.status().project_list)
        self.assertFalse(a.peek()[2])

    def test_readable_log_without_the_line_is_no_alarm(self):
        self.assertFalse(self.adapter("nothing here\n").status().project_list)

    def test_unreadable_log_goes_by_the_page_alone(self):
        self.assertTrue(self.adapter(None).status().project_list)

    def test_a_page_shown_never_reads_the_log(self):
        def boom():
            raise AssertionError("log read")
        from drs_companion.adapter.resolve_adapter import ResolveAdapter
        from drs_companion.testing.fake_resolve import FakeScriptModule
        a = ResolveAdapter(script_module=FakeScriptModule(
            demo.build_resolve()), process_check=lambda: True,
            page_log=boom)
        self.assertFalse(a.connect().project_list)

    def test_works_on_a_loaded_project_not_only_the_blank_one(self):
        a = self.adapter(page_line(12))
        self.assertNotEqual(a.status().project, "Untitled Project")
        self.assertTrue(a.status().project_list)

    def test_page_number_is_read_from_the_log(self):
        from drs_companion.adapter import readiness as rd
        self.assertEqual(rd.last_main_page(page_line(4) + page_line(12)), 12)
        self.assertIsNone(rd.last_main_page("x\n"))
        self.assertIsNone(rd.last_main_page(None))


class ListCase(unittest.TestCase):
    list_at_start = False

    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        for module, name, value in ((worker_module, "IDLE_SECONDS", 0.02),
                                    (wc, "WATCH_POLL_SECONDS", 0.02)):
            self.addCleanup(setattr, module, name, getattr(module, name))
            setattr(module, name, value)
        self.resolve = demo.build_resolve()
        self.resolve.project_list_open = self.list_at_start
        self.c = build_web(startup.Places.sandbox(self.root),
                           demo=self.resolve, start_worker=False)
        self.c._auto_watch = True
        self.c.adapter.resolve_process_running = lambda: True
        self.minimized = []
        self.c.minimize_window = lambda: self.minimized.append(1) or True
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

    def notice(self):
        return self.c.state()["notice"]


class WhileConnectedTests(ListCase):
    def test_list_is_said_and_window_minimized_once(self):
        self.assertNotEqual(self.notice(), wc.PROJECT_LIST_TEXT)
        self.resolve.project_list_open = True
        self.assertTrue(self.wait_for(
            lambda: self.notice() == wc.PROJECT_LIST_TEXT))
        self.settle()
        self.assertEqual(self.minimized, [1])  # once, though it stays up
        self.assertTrue(self.c.state()["projectList"])
        texts = [x["text"] for x in self.c.state()["log"]]
        self.assertEqual(texts.count(wc.PROJECT_LIST_TEXT), 1)

    def test_page_back_clears_and_reads_again(self):
        self.resolve.project_list_open = True
        self.assertTrue(self.wait_for(
            lambda: self.notice() == wc.PROJECT_LIST_TEXT))
        reads = []
        real = self.c.adapter.connect
        self.c.adapter.connect = lambda: reads.append(1) or real()
        self.resolve.project_list_open = False
        self.assertTrue(self.wait_for(
            lambda: self.notice() != wc.PROJECT_LIST_TEXT))
        self.assertTrue(self.c.wait_idle())
        self.assertGreaterEqual(len(reads), 1)
        self.assertFalse(self.c.state()["projectList"])
        # A new episode minimizes again.
        self.resolve.project_list_open = True
        self.assertTrue(self.wait_for(lambda: len(self.minimized) == 2))

    def test_one_reading_is_not_enough(self):
        self.c.worker.idle_check = None
        with self.c.lock:
            self.c._list_seen(True)
        self.assertNotEqual(self.notice(), wc.PROJECT_LIST_TEXT)
        with self.c.lock:
            self.c._list_seen(False)
            self.c._list_seen(True)
        self.assertNotEqual(self.notice(), wc.PROJECT_LIST_TEXT)
        with self.c.lock:
            self.c._list_seen(True)
        self.assertEqual(self.notice(), wc.PROJECT_LIST_TEXT)

    def test_not_counted_during_own_work_or_closing(self):
        self.c.worker.idle_check = None
        for flag in ("_photo_active", "_photo_following", "drs_closing"):
            with self.subTest(flag=flag):
                setattr(self.c, flag, True)
                try:
                    with self.c.lock:
                        self.c._list_seen(True)
                        self.c._list_seen(True)
                    self.assertNotEqual(self.notice(), wc.PROJECT_LIST_TEXT)
                finally:
                    setattr(self.c, flag, False)
        self.c.render_percent = 10
        try:
            with self.c.lock:
                self.c._list_seen(True)
                self.c._list_seen(True)
            self.assertNotEqual(self.notice(), wc.PROJECT_LIST_TEXT)
        finally:
            self.c.render_percent = None
        self.assertEqual(self.minimized, [])

    def test_a_job_in_between_restarts_the_count(self):
        self.c.worker.idle_check = None
        with self.c.lock:
            self.c._list_seen(True)
            self.c._pending.append((None, None, None))
            self.c._list_seen(True)  # during a job: ignored, count reset
            self.c._pending.clear()
            self.c._list_seen(True)
        self.assertNotEqual(self.notice(), wc.PROJECT_LIST_TEXT)

    def test_window_that_cannot_be_minimized_still_says_it(self):
        self.c.minimize_window = lambda: False
        self.resolve.project_list_open = True
        self.assertTrue(self.wait_for(
            lambda: self.notice() == wc.PROJECT_LIST_TEXT))


class AtFirstConnectTests(ListCase):
    list_at_start = True

    def test_first_connect_with_the_list_up(self):
        self.assertTrue(self.c.state()["connected"])
        self.assertTrue(self.wait_for(
            lambda: self.notice() == wc.PROJECT_LIST_TEXT))
        self.assertEqual(self.minimized, [1])


class NoWindowByDefaultTests(unittest.TestCase):
    def test_controller_default_touches_no_window(self):
        with TempDir() as root:
            c = build_web(startup.Places.sandbox(root),
                          demo=demo.build_resolve(), start_worker=False)
            self.assertFalse(c.minimize_window())

    def test_run_sets_the_minimizer_only_when_given(self):
        class Controller:
            minimize_window = None
        made = []

        def minimizer(pid):
            made.append(pid)
            return True
        controller = Controller()
        launch.attach_minimizer(controller, None, minimizer)
        self.assertIsNone(controller.minimize_window)

        class Window:
            pid = 4321
        launch.attach_minimizer(controller, Window(), None)
        self.assertIsNone(controller.minimize_window)
        launch.attach_minimizer(controller, Window(), minimizer)
        self.assertTrue(controller.minimize_window())
        self.assertEqual(made, [4321])

    def test_own_window_is_found_only_by_its_process_and_title(self):
        windows = [(1, 10, "DRS Companion", True),
                   (2, 10, "DRS Companion", False),   # hidden
                   (3, 99, "DRS Companion", True),    # another process
                   (4, 10, "Other", True)]
        self.assertEqual(launch.pick_own_windows(windows, 10), [1])
        self.assertEqual(launch.pick_own_windows(windows, 55), [])


if __name__ == "__main__":
    unittest.main()
