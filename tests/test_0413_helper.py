"""0.4.13: DRS's render helper is not a DRS start.

Seen on real DRS 21.2.1 (2026-12-07): the first render starts a second
Resolve.exe with the argument -bgr that stays running and logs its own
"Running DaVinci Resolve" line, never "Started script server". It must
not make a Companion started after a render wait 10 minutes. When unsure
(a process not read in full) Companion keeps waiting as before. The real
command-line read is tried on cmd.exe children started here, never DRS.
"""

import os
import subprocess
import sys
import threading
import unittest
from datetime import datetime, timedelta

from drs_companion.adapter import connection
from drs_companion.adapter import readiness as rd
from drs_companion.adapter.resolve_adapter import AdapterError
from tests.fake_world import make_adapter, make_world
from tests.fake_world import idle_copies
from tests.test_close_drs_screen import CloseCase

MAIN_START = datetime(2026, 12, 7, 19, 31, 20, 300000)
HELPER_START = datetime(2026, 12, 7, 19, 32, 36, 600000)
LOG = (
    "[0x00010ea8] | Main                 | INFO  | 2026-12-07 "
    "19:31:21,871 | Running DaVinci Resolve Studio v21.2.1.0007 "
    "(Windows/MSVC x86_64)\n"
    "[0x00010ea8] | Fusion               | INFO  | 2026-12-07 "
    "19:32:11,717 | Started script server: 119524\n"
    "[0x00021624] | Main                 | INFO  | 2026-12-07 "
    "19:32:36,887 | Running DaVinci Resolve Studio v21.2.1.0007 "
    "(Windows/MSVC x86_64)\n")
AFTER_RENDER = datetime(2026, 12, 7, 19, 33, 14)


class Read(list):
    """A process read as resolve_start_times gives it."""

    def __init__(self, times, complete=True, helpers=0):
        super().__init__(times)
        self.complete = complete
        self.helpers = helpers


def running_line(when):
    return ("[0x1] | Main | INFO  | %s,000 | Running DaVinci Resolve "
            "Studio v21.2.1.0007\n" % when.strftime("%Y-%m-%d %H:%M:%S"))


def server_line(when):
    return ("[0x1] | Fusion | INFO  | %s,000 | Started script server: 7\n"
            % when.strftime("%Y-%m-%d %H:%M:%S"))


class GateCase(unittest.TestCase):
    def make(self, read, text):
        self.read, self.text, self.reads = read, text, []
        self.running = True

        def log():
            self.reads.append(1)
            return self.text
        return rd.DrsReadiness(process_check=lambda: self.running,
                               started_at=lambda: self.read,
                               read_log=log, now=lambda: self.now)


class AfterRenderTests(GateCase):
    def test_companion_started_after_a_render_is_ready(self):
        # The real case: the helper was read and left out.
        self.now = AFTER_RENDER
        check = self.make(Read([MAIN_START], helpers=1), LOG)
        self.assertEqual(check(), rd.READY)

    def test_helper_line_does_not_cancel_the_server_line(self):
        self.assertEqual(rd.decide(LOG, AFTER_RENDER, MAIN_START,
                                   first=True), rd.READY)

    def test_unread_helper_still_waits(self):
        # Its command line could not be read: it counts, as in 0.4.12.
        self.now = AFTER_RENDER
        read = Read([MAIN_START, HELPER_START], complete=False)
        self.assertEqual(self.make(read, LOG)(), rd.STARTING)

    def test_plain_list_keeps_the_old_rule(self):
        self.now = AFTER_RENDER
        self.assertEqual(self.make([MAIN_START], LOG)(), rd.STARTING)

    def test_not_complete_keeps_the_last_running_line(self):
        self.assertEqual(rd.decide(LOG, AFTER_RENDER, MAIN_START),
                         rd.STARTING)


class StillTrueTests(GateCase):
    def test_fresh_start_beside_a_hung_copy_waits(self):
        old = MAIN_START - timedelta(hours=2)
        fresh = MAIN_START
        text = running_line(old) + server_line(old + timedelta(seconds=20))
        text += running_line(fresh + timedelta(seconds=1))
        self.now = fresh + timedelta(seconds=30)
        check = self.make(Read([old, fresh]), text)
        self.assertEqual(check(), rd.STARTING)
        self.text += server_line(fresh + timedelta(seconds=35))
        self.now = fresh + timedelta(seconds=35 + rd.SETTLE_SECONDS)
        self.assertEqual(check(), rd.READY)

    def test_second_copy_does_not_end_ready(self):
        self.now = AFTER_RENDER
        check = self.make(Read([MAIN_START], helpers=1), LOG)
        self.assertEqual(check(), rd.READY)
        second = AFTER_RENDER + timedelta(seconds=10)
        self.read = Read([MAIN_START, second], helpers=1)
        self.text += running_line(second + timedelta(seconds=1))
        self.now = second + timedelta(seconds=5)
        self.assertEqual(check(), rd.READY)

    def test_not_running_still_reads_nothing(self):
        check = self.make(Read([]), LOG)
        self.running = False
        self.now = AFTER_RENDER
        self.assertEqual(check(), rd.NOT_RUNNING)
        self.assertEqual(self.reads, [])


class OrphanHelperTests(GateCase):
    def test_only_a_helper_left_is_never_asked(self):
        self.now = AFTER_RENDER
        check = self.make(Read([], helpers=1), LOG)
        self.assertEqual(check(), rd.NOT_RUNNING)
        self.assertTrue(check.helpers_only)
        self.assertEqual(self.reads, [])

    def test_unknown_reads_with_no_start_still_wait(self):
        self.now = AFTER_RENDER
        check = self.make(Read([], complete=False, helpers=1), LOG)
        self.assertEqual(check(), rd.STARTING)

    def test_fresh_start_beside_an_orphan_helper_waits(self):
        self.now = AFTER_RENDER
        check = self.make(Read([], helpers=1), LOG)
        self.assertEqual(check(), rd.NOT_RUNNING)
        fresh = AFTER_RENDER + timedelta(minutes=5)
        self.read = Read([fresh], helpers=1)
        self.text += running_line(fresh + timedelta(seconds=1))
        self.now = fresh + timedelta(seconds=20)
        self.assertEqual(check(), rd.STARTING)
        self.text += server_line(fresh + timedelta(seconds=30))
        self.now = fresh + timedelta(seconds=30 + rd.SETTLE_SECONDS)
        self.assertEqual(check(), rd.READY)

    def test_unreadable_fresh_start_does_not_inherit_an_old_time(self):
        self.now = AFTER_RENDER
        check = self.make(Read([], helpers=1), LOG)
        self.assertEqual(check(), rd.NOT_RUNNING)
        fresh = AFTER_RENDER + timedelta(minutes=5)
        self.read = Read([], complete=False, helpers=1)
        self.now = fresh + timedelta(seconds=1)  # no line written yet
        self.assertEqual(check(), rd.STARTING)
        self.text += running_line(fresh + timedelta(seconds=2))
        self.now = fresh + timedelta(seconds=60)
        self.assertEqual(check(), rd.STARTING)

    def test_process_check_saying_no_still_notes_the_helper(self):
        self.now = AFTER_RENDER
        check = self.make(Read([], helpers=1), LOG)
        self.running = False
        self.assertEqual(check(), rd.NOT_RUNNING)
        self.assertTrue(check.helpers_only)
        self.read = Read([])
        self.assertEqual(check(), rd.NOT_RUNNING)
        self.assertFalse(check.helpers_only)


class HelperArgumentTests(unittest.TestCase):
    def test_helper_argument(self):
        exe = r'"C:\Program Files\Blackmagic Design\DaVinci Resolve' \
            r'\Resolve.exe"'
        self.assertIs(rd._is_helper(exe + " -bgr zVImvy="), True)
        self.assertIs(rd._is_helper(exe + " "), False)
        self.assertIs(rd._is_helper(exe), False)
        self.assertIs(rd._is_helper(r"C:\DRS\Resolve.exe -BGR x"), True)

    def test_lookalikes_are_not_helpers(self):
        self.assertIs(rd._is_helper(r'"C:\x -bgr\Resolve.exe"'), False)
        self.assertIs(rd._is_helper(r"C:\DRS\Resolve.exe -bgrx"), False)
        self.assertIs(rd._is_helper(r"C:\DRS\Resolve.exe x-bgr"), False)
        project = r'"C:\DRS\Resolve.exe" "D:\my -bgr folder\x.drp"'
        self.assertIs(rd._is_helper(project), False)

    def test_unreadable_is_unknown(self):
        self.assertIsNone(rd._is_helper(None))


@unittest.skipUnless(sys.platform == "win32", "Windows process read")
class StartTimesTests(unittest.TestCase):
    def read(self, records):
        def fake(name):
            if isinstance(records, Exception):
                raise records
            return records
        real = rd._processes_win
        self.addCleanup(setattr, rd, "_processes_win", real)
        rd._processes_win = fake
        return rd.resolve_start_times()

    def test_unknown_kind_counts_and_is_not_complete(self):
        got = self.read([(1, MAIN_START, False), (2, HELPER_START, None)])
        self.assertEqual(list(got), [MAIN_START, HELPER_START])
        self.assertFalse(got.complete)

    def test_unopened_copy_is_not_complete(self):
        got = self.read([(1, MAIN_START, False), (2, None, None)])
        self.assertEqual((list(got), got.complete), ([MAIN_START], False))

    def test_copy_with_no_time_is_not_complete(self):
        got = self.read([(1, None, False)])
        self.assertEqual((list(got), got.complete), ([], False))

    def test_helper_is_left_out(self):
        got = self.read([(1, MAIN_START, False), (2, None, True)])
        self.assertEqual(list(got), [MAIN_START])
        self.assertEqual((got.complete, got.helpers), (True, 1))

    def test_failed_read_is_unknown(self):
        got = self.read(OSError("no"))
        self.assertEqual(got, [])
        self.assertFalse(getattr(got, "complete", False))

    def test_no_copies_is_not_helper_only(self):
        got = self.read([])
        self.assertEqual((list(got), got.helpers), ([], 0))
        check = rd.DrsReadiness(process_check=lambda: True,
                                started_at=lambda: Read([], helpers=0),
                                read_log=lambda: LOG,
                                now=lambda: AFTER_RENDER)
        self.assertEqual(check(), rd.STARTING)


@unittest.skipUnless(sys.platform == "win32", "Windows process read")
class RealReadTests(unittest.TestCase):
    # cmd.exe waits on its open input whatever its arguments: harmless.
    def start(self, *extra):
        child = subprocess.Popen(
            ["cmd.exe"] + list(extra), stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(child.stdin.close)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        return child

    def test_children_read_by_pid(self):
        plain = self.start("/q")
        helper = self.start("-bgr", "TOKEN=")
        name = "cmd.exe"
        found = {}
        for _ in range(50):
            found = {pid: (made, kind)
                     for pid, made, kind in rd._processes_win(name)}
            if plain.pid in found and helper.pid in found:
                break
            threading.Event().wait(0.1)
        self.assertIs(found[plain.pid][1], False)
        self.assertIs(found[helper.pid][1], True)
        self.assertIsInstance(found[plain.pid][0], datetime)
        times = rd.resolve_start_times(name)
        self.assertIn(found[plain.pid][0], times)
        self.assertGreaterEqual(times.helpers, 1)


class ProcessCheckTests(unittest.TestCase):
    """Launch DRS and the process watch do not count the helper."""

    def ask(self, listed, copies):
        class Done:
            returncode = 0
            stdout = "Resolve.exe  1234" if listed else "INFO: No tasks"
        return connection.resolve_running(runner=lambda *a, **k: Done,
                                          copies=copies)

    @unittest.skipUnless(sys.platform == "win32", "tasklist")
    def test_only_a_helper_is_not_running(self):
        self.assertIs(self.ask(True, lambda: Read([], helpers=1)), False)

    @unittest.skipUnless(sys.platform == "win32", "tasklist")
    def test_doubt_and_a_real_drs_still_count(self):
        def broken():
            raise OSError("no")
        for copies in (lambda: Read([MAIN_START], helpers=1),
                       lambda: Read([], complete=False, helpers=1),
                       lambda: Read([]), broken):
            self.assertIs(self.ask(True, copies), True)

    @unittest.skipUnless(sys.platform == "win32", "tasklist")
    def test_not_listed_stays_not_running(self):
        self.assertIs(self.ask(False, lambda: Read([MAIN_START])), False)


class OldLinkTests(unittest.TestCase):
    """With only the helper left, an old link is dropped, never used."""

    def adapter(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        self.assertTrue(adapter.connect().connected)

        def asked(*args):
            raise AssertionError("DRS was asked")
        resolve.GetProjectManager = asked
        adapter._script_module.scriptapp = asked

        def gate():
            return rd.NOT_RUNNING
        adapter._ready_check = gate
        return adapter, gate

    def test_peek_drops_the_link_unused(self):
        adapter, gate = self.adapter()
        gate.helpers_only = True
        self.assertEqual(adapter.peek(), ("lost",))
        self.assertEqual(adapter.peek(), ("silent",))
        self.assertTrue(adapter.was_lost)

    def test_one_missed_look_still_keeps_the_link(self):
        adapter, _ = self.adapter()
        self.assertIsNone(adapter.peek())
        self.assertIsNotNone(adapter._resolve)

    def test_connect_says_closed_and_asks_nothing(self):
        adapter, gate = self.adapter()
        gate.helpers_only = True
        status = adapter.connect()
        self.assertFalse(status.connected)
        self.assertIs(status.resolve_running, False)
        self.assertIn("is not open", status.message)


class JobTests(unittest.TestCase):
    """A job (a render being followed) never uses the old link either."""

    def test_a_job_with_only_the_helper_left_asks_nothing(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        self.assertTrue(adapter.connect().connected)

        def asked(*args):
            raise AssertionError("DRS was asked")
        resolve.GetProjectManager = asked
        resolve.GetProductName = asked
        adapter._closed_check = lambda: True
        with self.assertRaises(AdapterError) as caught:
            adapter.render_progress("job")
        self.assertIn("Not connected", str(caught.exception))
        self.assertTrue(adapter.was_lost)
        self.assertFalse(adapter.status().connected)

    def test_doubt_keeps_the_link(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        self.assertTrue(adapter.connect().connected)

        def broken():
            raise OSError("no")
        for check in (lambda: False, broken):
            adapter._closed_check = check
            self.assertTrue(adapter.status().connected)


class EndHelpersTests(unittest.TestCase):
    # 0.4.17: connection.end_helpers became RenderCopies.end_helpers, which
    # also looks at what each copy writes (tests\test_0417_leftover.py);
    # here every copy is idle, so the 0.4.13 rules still hold.
    def test_only_helpers_are_ended(self):
        ended = []
        found = [(11, MAIN_START, False), (12, HELPER_START, True),
                 (13, None, None)]
        got = idle_copies(found, ended.append).end_helpers()
        self.assertEqual((ended, got.ended), ([12], 1))

    def test_trouble_ends_nothing_and_raises_nothing(self):
        def broken(*args):
            raise OSError("no")
        self.assertEqual(idle_copies(broken, broken).end_helpers().ended, 0)
        found = [(12, HELPER_START, True)]
        self.assertEqual(idle_copies(found, broken).end_helpers().ended, 0)


class CloseDrsTests(CloseCase):
    """Close DRS ends the helper DRS leaves behind, once DRS has gone."""

    def close(self, running):
        self.running = running
        self.ended = []
        self.c._end_helpers = lambda: self.ended.append(1)
        self.act("close_resolve")

    def test_helper_is_ended_when_drs_has_gone(self):
        self.close(False)
        self.assertTrue(self.wait_for(
            lambda: not self.c.state()["drsClosing"]))
        self.assertEqual(self.ended, [1])

    def test_nothing_is_ended_while_drs_still_runs(self):
        self.close(True)
        threading.Event().wait(0.1)
        self.assertEqual(self.ended, [])

    def launch(self, running):
        order = []
        self.c.adapter.resolve_process_running = lambda: running
        self.c.adapter.launch_resolve = lambda: order.append("launch")
        self.c._end_helpers = lambda: order.append("end")
        self.c.action("launch_resolve", {})
        return order

    def test_launch_clears_a_left_over_helper_first(self):
        # With it still there the new DRS never answered (real DRS).
        self.assertEqual(self.launch(False), ["end", "launch"])

    def test_launch_ends_nothing_when_unsure(self):
        self.assertEqual(self.launch(None), ["launch"])

    def test_launch_ends_nothing_while_drs_runs(self):
        self.assertEqual(self.launch(True), [])

    def test_practice_never_has_it(self):
        self.assertIsNone(self.c._end_helpers)


# The version and README pins moved to test_0414_reopen.py in 0.4.14.


if __name__ == "__main__":
    unittest.main()
