"""0.4.2: no call to DRS until DRS is ready (fake DRS, fake log, fake process).

Proven on real DRS: any outside scriptapp("Resolve") call made
while DRS is still starting breaks DRS's own script link until DRS is
restarted. So Companion asks nothing, from any path, until DRS's log says
its script server has started (plus a few seconds), or DRS has run for
about 2 minutes without that line (then it asks anyway). Not running: it
asks nothing at all. These tests never read this computer's DRS log or
process list.
"""

import os
import threading
import unittest
from datetime import datetime, timedelta

from drs_companion import startup
from drs_companion.__main__ import build_web
from drs_companion.adapter import readiness as rd
from drs_companion.adapter import worker as worker_module
from drs_companion.adapter.resolve_adapter import ResolveAdapter
from drs_companion.testing import demo
from drs_companion.testing import fake_resolve as fk
from drs_companion.web import controller as wc
from tests.helpers import PROJECT_DIR, TempDir, write_file
from tests.test_auto_connect import Switchable

T = datetime(2026, 12, 4, 18, 40, 0)


def stamp(when):
    return when.strftime("%Y-%m-%d %H:%M:%S") + ",123"


def running_line(when):
    return ("[0x0000a6f4] | Main                 | INFO  | %s | Running "
            "DaVinci Resolve Studio v21.2.0.0006 (Windows/MSVC x86_64)\n"
            % stamp(when))


def server_line(when):
    return ("[0x0000a6f4] | Fusion               | INFO  | %s | Started "
            "script server: 42832\n" % stamp(when))


def other_line(when):
    return ("[0x0000a198] | IO                   | INFO  | %s | Show "
            "splash screen\n" % stamp(when))


def at(seconds):
    return T + timedelta(seconds=seconds)


# ----- the decision ----------------------------------------------------

class DecideTests(unittest.TestCase):
    def decide(self, text, now, since):
        return rd.decide(text, at(now), at(since) if since is not None
                         else None)

    def test_running_then_server_then_settle(self):
        text = running_line(at(1)) + other_line(at(2)) + server_line(at(15))
        self.assertEqual(self.decide(text, 10, 0), rd.STARTING)
        self.assertEqual(self.decide(text, 15 + rd.SETTLE_SECONDS - 1, 0),
                         rd.STARTING)
        self.assertEqual(self.decide(text, 15 + rd.SETTLE_SECONDS, 0),
                         rd.READY)

    def test_previous_runs_lines_do_not_count(self):
        text = running_line(at(-600)) + server_line(at(-585))
        self.assertEqual(self.decide(text, 5, 0), rd.STARTING)

    def test_mid_load_when_companion_opens(self):
        text = running_line(at(-600)) + server_line(at(-585)) + \
            running_line(at(1)) + other_line(at(3))
        self.assertEqual(self.decide(text, 10, 0), rd.STARTING)

    def test_server_line_of_the_previous_run_after_its_running_line(self):
        # Last Running is this run's; the only server line is older.
        text = server_line(at(-500)) + running_line(at(1))
        self.assertEqual(self.decide(text, 20, 0), rd.STARTING)

    def test_running_for_hours_with_the_marker_rolled_out(self):
        self.assertEqual(self.decide(other_line(at(-10)), 0, -5 * 3600),
                         rd.READY)

    def test_this_runs_line_without_server_waits_ten_minutes(self):
        text = running_line(at(1)) + other_line(at(30))
        self.assertEqual(self.decide(text, rd.GIVE_UP_SECONDS + 5, 0),
                         rd.STARTING)
        self.assertEqual(self.decide(text, rd.NO_SERVER_SECONDS - 1, 0),
                         rd.STARTING)
        self.assertEqual(self.decide(text, rd.NO_SERVER_SECONDS, 0),
                         rd.READY)
        self.assertEqual(rd.NO_SERVER_SECONDS, 600)

    def test_no_line_for_this_run_asks_after_the_short_limit(self):
        text = running_line(at(-900)) + server_line(at(-880))
        self.assertEqual(self.decide(text, rd.GIVE_UP_SECONDS - 1, 0),
                         rd.STARTING)
        self.assertEqual(self.decide(text, rd.GIVE_UP_SECONDS, 0), rd.READY)

    def test_bare_server_line_after_this_runs_line_counts(self):
        text = running_line(at(1)) + other_line(at(14)) + \
            "Started script server: 42832\n"
        self.assertEqual(self.decide(text, 14 + rd.SETTLE_SECONDS - 1, 0),
                         rd.STARTING)
        self.assertEqual(self.decide(text, 14 + rd.SETTLE_SECONDS, 0),
                         rd.READY)

    def test_bare_server_line_before_this_runs_line_does_not(self):
        text = other_line(at(-50)) + "Started script server: 1\n" + \
            running_line(at(1))
        self.assertEqual(self.decide(text, 30, 0), rd.STARTING)

    def test_new_running_line_not_written_yet_waits(self):
        self.assertEqual(self.decide(other_line(at(-30)), 2, 0), rd.STARTING)

    def test_unreadable_log_waits_out_the_limit_then_asks(self):
        self.assertEqual(self.decide(None, 30, 0), rd.STARTING)
        self.assertEqual(self.decide(None, rd.GIVE_UP_SECONDS, 0), rd.READY)

    def test_running_line_just_before_the_start_time_counts(self):
        # The start time read can be a moment late; a second is allowed.
        text = running_line(at(-1)) + server_line(at(12))
        self.assertEqual(self.decide(text, 12 + rd.SETTLE_SECONDS, 0),
                         rd.READY)


class TailTests(unittest.TestCase):
    def test_roll_split_reads_the_older_file_too(self):
        with TempDir() as folder:
            write_file(os.path.join(folder, "davinci_resolve.log.1"),
                       other_line(at(-5)) + running_line(at(1)))
            write_file(os.path.join(folder, "davinci_resolve.log"),
                       other_line(at(2)) + server_line(at(14)))
            text = rd.read_log_tail(folder)
        self.assertEqual(rd.decide(text, at(14 + rd.SETTLE_SECONDS), at(0)),
                         rd.READY)
        self.assertEqual(rd.decide(text, at(8), at(0)), rd.STARTING)

    def test_only_a_tail_is_read(self):
        with TempDir() as folder:
            write_file(os.path.join(folder, "davinci_resolve.log"),
                       running_line(at(-900)) + other_line(at(-800)) * 5000 +
                       server_line(at(14)))
            text = rd.read_log_tail(folder, tail_bytes=4096)
        self.assertLessEqual(len(text), 4096)
        self.assertNotIn("Running DaVinci", text)
        self.assertIn("Started script server", text)

    def test_missing_logs_are_unreadable(self):
        with TempDir() as folder:
            self.assertIsNone(rd.read_log_tail(folder))
        self.assertIsNone(rd.read_log_tail(None))

    def test_log_folder_comes_from_appdata(self):
        self.assertEqual(
            rd.log_folder({"APPDATA": r"C:\A"}),
            os.path.join(r"C:\A", "Blackmagic Design", "DaVinci Resolve",
                         "Support", "logs"))
        self.assertIsNone(rd.log_folder({}))


class ReadinessTests(unittest.TestCase):
    def make(self, running, started=None, text=""):
        self.now = at(0)
        self.running = running
        self.reads = []

        def read():
            self.reads.append(1)
            return text
        return rd.DrsReadiness(process_check=lambda: self.running,
                               started_at=lambda: started,
                               read_log=read, now=lambda: self.now)

    def test_not_running_reads_nothing(self):
        check = self.make(False)
        self.assertEqual(check(), rd.NOT_RUNNING)
        self.assertEqual(self.reads, [])

    def test_known_start_time_is_used(self):
        check = self.make(True, started=at(0),
                          text=running_line(at(1)) + server_line(at(12)))
        self.now = at(5)
        self.assertEqual(check(), rd.STARTING)
        self.now = at(12 + rd.SETTLE_SECONDS)
        self.assertEqual(check(), rd.READY)

    def test_unknown_start_time_falls_back_to_first_seen(self):
        old = running_line(at(-900)) + server_line(at(-880))
        check = self.make(False, text=old)
        self.assertEqual(check(), rd.NOT_RUNNING)
        self.running = True
        self.now = at(3)
        self.assertEqual(check(), rd.STARTING)  # old run's lines
        self.now = at(3 + rd.GIVE_UP_SECONDS)
        self.assertEqual(check(), rd.READY)    # asks anyway

    def test_second_copy_does_not_end_ready_while_the_first_runs(self):
        self.times = [at(0)]
        text = running_line(at(1)) + server_line(at(12))
        check = rd.DrsReadiness(process_check=lambda: True,
                                started_at=lambda: list(self.times),
                                read_log=lambda: text + self.extra,
                                now=lambda: self.now)
        self.extra = ""
        self.now = at(20)
        self.assertEqual(check(), rd.READY)
        self.times = [at(0), at(100)]  # Launch pressed again
        self.extra = running_line(at(101))
        self.now = at(102)
        self.assertEqual(check(), rd.READY)
        self.times = [at(100)]  # the first one has gone: a new run
        self.assertEqual(check(), rd.STARTING)

    def test_a_failing_part_never_raises(self):
        def boom():
            raise OSError("no")
        check = rd.DrsReadiness(process_check=lambda: True, started_at=boom,
                                read_log=boom, now=lambda: at(0))
        self.assertEqual(check(), rd.STARTING)


# ----- the adapter: one gate before every scriptapp call -----------------

class Counting(fk.FakeScriptModule):
    def __init__(self, resolve):
        super().__init__(resolve)
        self.asked = 0

    def scriptapp(self, name):
        self.asked += 1
        return super().scriptapp(name)


class AdapterGateTests(unittest.TestCase):
    def setUp(self):
        self.resolve = demo.build_resolve()
        self.module = Counting(self.resolve)
        self.gate = rd.STARTING
        self.loads = []

        def loader(env):
            self.loads.append(1)
            return self.module
        self.adapter = ResolveAdapter(module_loader=loader, env={},
                                      process_check=lambda: True,
                                      ready_check=lambda: self.gate)

    def test_connect_while_starting_asks_nothing(self):
        status = self.adapter.connect()
        self.assertFalse(status.connected)
        self.assertTrue(status.starting)
        self.assertTrue(status.resolve_running)
        self.assertEqual(status.message, rd.STARTING_TEXT)
        self.assertNotIn("External scripting", status.message)
        self.assertEqual((self.module.asked, self.loads), (0, []))

    def test_connect_while_not_running_asks_nothing(self):
        self.gate = rd.NOT_RUNNING
        status = self.adapter.connect()
        self.assertFalse(status.connected)
        self.assertIs(status.resolve_running, False)
        self.assertIn("not open", status.message)
        self.assertEqual(self.module.asked, 0)

    def test_connect_when_ready_asks(self):
        self.gate = rd.READY
        self.assertTrue(self.adapter.connect().connected)
        self.assertEqual(self.module.asked, 1)

    def test_peek_while_starting_or_closed_asks_nothing(self):
        self.assertEqual(self.adapter.peek(), ("starting",))
        self.gate = rd.NOT_RUNNING
        self.assertEqual(self.adapter.peek(), ("silent",))
        self.assertEqual((self.module.asked, self.loads), (0, []))

    def test_stale_link_is_dropped_not_used_while_drs_starts_again(self):
        self.gate = rd.READY
        self.assertTrue(self.adapter.connect().connected)
        self.resolve.calls.clear()
        self.gate = rd.STARTING  # DRS closed and opened again
        self.assertEqual(self.adapter.peek(), ("starting",))
        self.assertEqual(self.resolve.calls, [])
        self.assertIsNone(self.adapter._resolve)
        self.assertTrue(self.adapter.was_lost)

    def test_one_closed_look_while_connected_asks_nothing_keeps_link(self):
        # The process watch (two misses in a row) decides "gone".
        self.gate = rd.READY
        self.adapter.connect()
        self.resolve.calls.clear()
        self.gate = rd.NOT_RUNNING
        self.assertIsNone(self.adapter.peek())
        self.assertEqual(self.resolve.calls, [])
        self.assertIsNotNone(self.adapter._resolve)

    def test_a_raising_gate_counts_as_starting(self):
        def boom():
            raise RuntimeError("no")
        self.adapter._ready_check = boom
        self.assertEqual(self.adapter.peek(), ("starting",))
        self.assertFalse(self.adapter.connect().connected)
        self.assertEqual(self.module.asked, 0)


class DefaultGateTests(unittest.TestCase):
    def test_real_start_gets_the_log_gate(self):
        adapter = ResolveAdapter(env={"APPDATA": r"C:\nowhere"})
        self.assertIsInstance(adapter._ready_check, rd.DrsReadiness)

    def test_injected_module_or_loader_gets_no_gate(self):
        for kwargs in ({"script_module": fk.FakeScriptModule(None)},
                       {"module_loader": lambda env: None}):
            adapter = ResolveAdapter(env={}, **kwargs)
            self.assertEqual(adapter._ready_check(), rd.READY)

    def test_only_the_adapter_calls_scriptapp(self):
        found = {}
        root = os.path.join(PROJECT_DIR, "drs_companion")
        for folder, _, files in os.walk(root):
            if os.path.basename(folder) == "testing":
                continue
            for name in files:
                if name.endswith(".py"):
                    with open(os.path.join(folder, name),
                              encoding="utf-8") as handle:
                        count = handle.read().count("scriptapp(")
                    if count:
                        found[name] = count
        self.assertEqual(found, {"resolve_adapter.py": 2})


# ----- the controller: every path waits; the window does not run out ------

class StartingCase(unittest.TestCase):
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
        self.c = build_web(self.places, demo=self.resolve,
                           start_worker=False)
        self.c._auto_watch = True
        self.running = True
        self.gate = rd.STARTING
        self.c.adapter.resolve_process_running = lambda: self.running
        self.c.adapter._ready_check = lambda: self.gate
        self.module = Switchable(self.resolve)
        self.module.open = True  # would answer: it must not be asked
        self.c.adapter._script_module = self.module
        self.connects = []
        real_connect = self.c.adapter.connect

        def counting():
            self.connects.append(1)
            return real_connect()
        self.c.adapter.connect = counting
        self.addCleanup(self.c.shutdown)
        self.c.first_start = False

    def begin(self):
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


class StartingTests(StartingCase):
    def test_first_connect_when_companion_opens_waits(self):
        self.begin()
        self.settle()
        self.assertEqual(self.module.asked, 0)
        state = self.c.state()
        self.assertFalse(state["connected"])
        self.assertEqual(state["notice"], rd.STARTING_TEXT)
        self.assertIsNotNone(self.c._auto_until)
        self.assertEqual(len(self.connects), 1)  # peeks queue no connect

    def test_connects_by_itself_once_ready(self):
        self.begin()
        self.settle(0.1)
        self.gate = rd.READY
        self.assertTrue(self.wait_for(lambda: self.c.state()["connected"]))
        self.assertGreaterEqual(self.module.asked, 1)
        self.assertNotEqual(self.c.state()["notice"], rd.STARTING_TEXT)

    def test_retry_window_does_not_run_out_while_starting(self):
        self.addCleanup(setattr, wc, "AUTO_CONNECT_SECONDS",
                        wc.AUTO_CONNECT_SECONDS)
        wc.AUTO_CONNECT_SECONDS = 0.1
        self.begin()
        self.settle(0.5)
        self.assertIsNotNone(self.c._auto_until)
        self.assertEqual(self.c.state()["notice"], rd.STARTING_TEXT)
        self.gate = rd.READY
        self.assertTrue(self.wait_for(lambda: self.c.state()["connected"]))

    def test_refresh_while_starting_asks_nothing(self):
        self.begin()
        self.assertEqual(self.c.action("refresh", {}), (True, None))
        self.assertTrue(self.c.wait_idle())
        self.settle(0.1)
        self.assertEqual(self.module.asked, 0)
        self.assertEqual(self.c.state()["notice"], rd.STARTING_TEXT)

    def test_launch_then_idle_check_asks_nothing(self):
        self.running = False
        self.gate = rd.NOT_RUNNING
        self.begin()
        self.assertEqual(self.c.action("launch_resolve", {}), (True, None))
        self.running, self.gate = True, rd.STARTING
        self.settle(0.3)
        self.assertEqual(self.module.asked, 0)
        self.gate = rd.READY
        self.assertTrue(self.wait_for(lambda: self.c.state()["connected"]))

    def test_launch_is_refused_while_drs_runs(self):
        self.gate = rd.READY
        self.begin()
        self.assertTrue(self.c.state()["connected"])
        started = []
        self.c.adapter._starter = started.append
        ok, error = self.c.action("launch_resolve", {})
        self.assertFalse(ok)
        self.assertIn("already running", error)
        self.assertEqual(started, [])
        self.assertTrue(self.c.state()["connected"])

    def test_drs_appearing_is_waited_for(self):
        self.running = False
        self.gate = rd.NOT_RUNNING
        self.begin()
        self.assertEqual(self.module.asked, 0)  # not running: not asked
        self.settle(0.2)  # the watch sees DRS closed first
        self.running, self.gate = True, rd.STARTING
        self.assertTrue(self.wait_for(lambda: self.c._auto_until is not None))
        self.settle(0.2)
        self.assertEqual(self.module.asked, 0)
        self.assertEqual(self.c.state()["notice"], rd.STARTING_TEXT)

    def test_reopened_drs_is_waited_for_after_it_was_gone(self):
        self.gate = rd.READY
        self.begin()
        self.assertTrue(self.c.state()["connected"])
        asked = self.module.asked
        self.running, self.gate = False, rd.NOT_RUNNING
        self.assertTrue(self.wait_for(
            lambda: not self.c.state()["connected"]))
        self.running, self.gate = True, rd.STARTING
        self.settle(0.3)
        self.assertEqual(self.module.asked, asked)
        self.gate = rd.READY
        self.assertTrue(self.wait_for(lambda: self.c.state()["connected"]))

    def test_ready_but_not_answering_ends_with_the_scripting_text(self):
        self.addCleanup(setattr, wc, "AUTO_CONNECT_SECONDS",
                        wc.AUTO_CONNECT_SECONDS)
        wc.AUTO_CONNECT_SECONDS = 0.2
        self.module.open = False  # a start whose script link never came up
        self.begin()
        self.settle(0.1)
        self.gate = rd.READY
        self.assertTrue(self.wait_for(
            lambda: self.c.state()["notice"] == wc.SILENT_TEXT))
        self.assertIsNone(self.c._auto_until)
        self.assertFalse(self.c.state()["drsStarting"])

    def test_drs_closing_while_starting_says_closed(self):
        self.begin()
        self.assertTrue(self.c.state()["drsStarting"])
        self.running, self.gate = False, rd.NOT_RUNNING
        self.assertTrue(self.wait_for(
            lambda: self.c.state()["notice"] == wc.GONE_TEXT))
        self.assertFalse(self.c.state()["drsStarting"])
        self.assertEqual(self.module.asked, 0)

    def test_screen_state_says_starting(self):
        self.begin()
        state = self.c.state()
        self.assertTrue(state["drsStarting"])
        self.assertFalse(state["connected"])

    def test_restart_guard_does_not_count_while_starting(self):
        self.c._closed_by_us = True
        self.begin()
        self.settle(0.1)
        self.assertIsNone(self.c._silent_since)
        self.assertNotIn(wc.RESTART_GUARD_TEXT, self.c.state()["notice"])


if __name__ == "__main__":
    unittest.main()
