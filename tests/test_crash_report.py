"""DRS's crash report window is not DRS, and is never ended by Companion.

From a fault seen on real DRS 21.2.1 on the second computer, 2026-12-07.
"""

import http.client
import json
import queue
import threading
import types
import unittest
from datetime import datetime
from unittest import mock

from drs_companion import rescue
from drs_companion.adapter import connection, readiness
from drs_companion.web import controller
from tests.fake_world import idle_copies

EXE = '"C:\\Program Files\\Blackmagic Design\\DaVinci Resolve\\Resolve.exe"'
# The command line seen on 2026-12-07 after DRS crashed while closing.
REPORT = (EXE + "  -reportCrash C:/Users/x/AppData/Local/Temp/Resolve.sacwmR"
          " -versionUpdate")
HELPER = EXE + " -bgr"
PLAIN = EXE + " "
OLD = datetime(2026, 12, 7, 23, 0, 0)
NEW = datetime(2026, 12, 7, 23, 5, 0)


def copy(pid, line, made=NEW):
    return (pid, made, readiness._is_helper(line))


def read(*copies):
    with mock.patch.object(readiness, "_processes_win",
                           lambda name: list(copies)):
        return readiness.resolve_start_times()


def tasklist(*_args, **_kwargs):
    return types.SimpleNamespace(returncode=0, stdout="Resolve.exe  1 Console")


class NotDrs(unittest.TestCase):
    def test_report_alone_means_drs_is_closed(self):
        got = read(copy(1, REPORT))
        self.assertEqual(list(got), [])
        self.assertTrue(readiness.only_helpers(got))
        self.assertFalse(connection.resolve_running(runner=tasklist,
                                                    copies=lambda: got))
        self.assertTrue(readiness.link_gone((OLD,), got))

    def test_report_and_render_helper_means_closed(self):
        self.assertTrue(readiness.only_helpers(
            read(copy(1, REPORT), copy(2, HELPER))))

    def test_report_beside_real_drs_is_not_a_start(self):
        got = read(copy(1, REPORT, NEW), copy(2, PLAIN, OLD))
        self.assertEqual(list(got), [OLD])
        self.assertTrue(got.complete)

    def test_unreadable_copy_still_counts(self):
        got = read((1, NEW, None))
        self.assertFalse(readiness.only_helpers(got))

    def test_helper_and_plain_unchanged(self):
        self.assertIs(readiness._is_helper(HELPER), True)
        self.assertIs(readiness._is_helper(PLAIN), False)
        self.assertIs(readiness._is_helper(None), None)
        # only as the first argument: a project path must not hide real DRS
        self.assertIs(readiness._is_helper(
            EXE + ' "D:\\a -reportCrash b.drp"'), False)


class NeverEnded(unittest.TestCase):
    # 0.4.17: through RenderCopies (idle copies here), which replaced
    # connection.end_helpers and end_stale_helpers.
    def test_end_helpers_leaves_the_report(self):
        killed = []
        found = [copy(1, REPORT), copy(2, HELPER)]
        idle_copies(found, killed.append).end_helpers(force=True)
        self.assertEqual(killed, [2])

    def test_end_stale_helpers_leaves_the_report(self):
        killed = []
        found = [copy(1, REPORT, OLD), copy(2, PLAIN, NEW)]
        idle_copies(found, killed.append).end_stale()
        self.assertEqual(killed, [])


class CloseDrsAfterCrash(unittest.TestCase):
    def test_watcher_says_gone_and_force_ends_nothing(self):
        forced = []
        got = read(copy(1, REPORT))
        fake = types.SimpleNamespace(
            adapter=types.SimpleNamespace(
                resolve_process_running=lambda: connection.resolve_running(
                    runner=tasklist, copies=lambda: got)),
            stopping=threading.Event(), _exit_done=queue.Queue(),
            _force_end=lambda: forced.append(1), _end_helpers=None,
            _crash_check=None, _crash_base=None)
        with mock.patch.object(controller, "EXIT_POLL_SECONDS", 0.05), \
                mock.patch.object(controller, "EXIT_WAIT_SECONDS", 0.5), \
                mock.patch.object(controller, "FORCE_WAIT_SECONDS", 0.5):
            controller.WebController._watch_exit(fake)
            answer = fake._exit_done.get(timeout=10)
        fake.stopping.set()
        self.assertEqual((answer, forced), ("gone", []))


class ForceEnd(unittest.TestCase):
    """Close DRS and End DRS force-end DRS, never its crash report."""

    def run_end(self, copies):
        ran = []

        def fake_run(command, **_kwargs):
            ran.append(command[1:])
            return types.SimpleNamespace(returncode=0)
        with mock.patch.object(rescue.subprocess, "run", fake_run):
            answer = rescue.end_drs(env={}, copies=copies)
        return ran, answer

    def test_report_is_spared_when_drs_hangs_beside_it(self):
        # Changed on purpose in 0.4.17 (item 32): one taskkill per copy.
        ran, answer = self.run_end(lambda: [(11, False), (22, True),
                                            (33, False)])
        self.assertEqual(ran, [["/F", "/PID", "11"], ["/F", "/PID", "33"]])
        self.assertTrue(answer[0])

    def test_report_alone_ends_nothing(self):
        ran, answer = self.run_end(lambda: [(22, True)])
        self.assertEqual((ran, answer), ([], (False, rescue.NOT_RUNNING)))

    def test_no_report_ends_only_the_copies_read(self):
        # Changed on purpose in 0.4.17 (item 33): a report window opening
        # meanwhile is not in the list, so it is spared.
        ran, _ = self.run_end(lambda: [(11, False)])
        self.assertEqual(ran, [["/F", "/PID", "11"]])

    def test_unreadable_list_is_as_before(self):
        def broken():
            raise OSError("no list")
        ran, _ = self.run_end(broken)
        self.assertEqual(ran, [["/F", "/IM", "Resolve.exe"]])


class StuckScreen(unittest.TestCase):
    """What the helper tells the page while Companion itself is frozen."""

    def windows(self, *is_report):
        return mock.patch.object(
            rescue, "_drs_windows",
            lambda: [(n, flag) for n, flag in enumerate(is_report, 1)])

    def test_only_the_report_window_is_a_crash(self):
        with self.windows(True):
            self.assertIs(rescue.drs_crash_report_open(), True)
            self.assertIsNone(rescue.drs_window_responsive())

    def test_a_drs_window_beside_it_is_not(self):
        with self.windows(True, False):
            self.assertIs(rescue.drs_crash_report_open(), False)

    def test_no_window_is_not(self):
        with self.windows():
            self.assertIs(rescue.drs_crash_report_open(), False)

    def ask(self, window, crash):
        server = rescue.RescueServer("t" * 24, 5000, end_drs=None,
                                     close_companion=None,
                                     window_probe=lambda: window,
                                     crash_probe=lambda: crash)
        server.start()
        try:
            link = http.client.HTTPConnection("127.0.0.1", server.port,
                                              timeout=5)
            link.request("POST", "/", json.dumps(
                {"token": "t" * 24, "do": "drs_window"}),
                {"Origin": "http://127.0.0.1:5000"})
            answer = json.loads(link.getresponse().read())
            link.close()
            return answer
        finally:
            server.stop()

    def test_helper_says_crashed_not_busy(self):
        got = self.ask(True, True)
        self.assertEqual((got["busy"], got["crashed"]), (False, True))

    def test_helper_still_says_busy_for_a_busy_drs(self):
        got = self.ask(True, False)
        self.assertEqual((got["busy"], got["crashed"]), (True, False))


if __name__ == "__main__":
    unittest.main()
