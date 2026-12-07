"""Close DRS on the screen side, on the fake DRS only.

The close is refused while Companion works or is not connected; after it,
this session's picks and cut list are cleared and nothing is saved. A watch
off the worker says when DRS has gone, or gives up after two minutes; a
hung close never stops Close Companion.
"""

import os
import threading
import unittest

from drs_companion import startup
from drs_companion.__main__ import build_web
from drs_companion.adapter.resolve_adapter import Status
from drs_companion.testing import demo
from drs_companion.web import controller as wc
from drs_companion.web import launch
from tests.helpers import TempDir
from tests.test_connect_notice import page_has

CLOSED = "Companion closed DaVinci Resolve."
CLOSING = "DRS is still closing; wait until it has closed."


class CloseCase(unittest.TestCase):
    running = True  # what resolve_process_running answers

    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.places = startup.Places.sandbox(self.root)
        self.resolve = demo.build_resolve()
        self.c = build_web(self.places, demo=self.resolve,
                           start_worker=False)
        self.addCleanup(self.c.shutdown)
        self.addCleanup(self.c.wait_idle)
        self.c.first_start = False
        self.c.begin()
        self.assertTrue(self.c.wait_idle())
        self.c.adapter.resolve_process_running = lambda: self.running
        self._poll = wc.EXIT_POLL_SECONDS
        wc.EXIT_POLL_SECONDS = 0.01
        self.addCleanup(setattr, wc, "EXIT_POLL_SECONDS", self._poll)

    def act(self, name, **args):
        result = self.c.action(name, args)
        self.c.wait_idle()
        return result

    def config_bytes(self):
        path = self.places.config_path
        if not os.path.exists(path):
            return None
        with open(path, "rb") as handle:
            return handle.read()

    def plan(self):
        for clip in self.c.state()["clips"][:2]:
            self.act("set_clip", id=clip["id"], picked=True)
        self.assertEqual(self.act("plan_cuts"), (True, None))

    def wait_for(self, test, seconds=5.0):
        end = wc._clock() + seconds
        while wc._clock() < end:
            self.c.pump()
            if test():
                return True
            threading.Event().wait(0.01)
        return False


class RefusalTests(CloseCase):
    def test_refused_while_busy(self):
        self.c.render_percent = 0
        try:
            ok, error = self.c.action("close_resolve", {})
        finally:
            self.c.render_percent = None
        self.assertFalse(ok)
        self.assertIn("still working", error)
        self.assertTrue(self.c.state()["connected"])

    def test_refused_while_not_connected(self):
        with self.c.lock:
            self.c.status = Status(False, message="Not connected.")
        ok, error = self.c.action("close_resolve", {})
        self.assertFalse(ok)
        self.assertIn("not connected", error)

    def test_limits(self):
        self.assertEqual(wc.CLOSE_WAIT_SECONDS, 60)
        self.assertEqual(wc.EXIT_WAIT_SECONDS, 60)
        self.assertIn("close_resolve", wc.FRESH_ACTIONS)


class AfterCloseTests(CloseCase):
    def test_close_clears_this_session_and_saves_nothing(self):
        self.plan()
        self.act("set_finishing", key="title_on", value=True)
        self.act("set_finishing", key="title", value="Coast")
        self.assertEqual(self.act("set_timing", total=90), (True, None))
        before = self.config_bytes()
        seen = self.c._project_seen
        self.assertEqual(self.act("close_resolve"), (True, None))
        state = self.c.state()
        self.assertFalse(state["connected"])
        self.assertTrue(state["drsClosing"])
        self.assertEqual(state["notice"], CLOSED)
        self.assertFalse(any(c["picked"] for c in state["clips"]))
        self.assertEqual(state["plan"]["cuts"], [])
        self.assertIsNone(state["plan"]["selected"])
        self.assertEqual(state["finishing"]["title"], "")
        self.assertFalse(state["finishing"]["title_on"])
        self.assertEqual(state["timing"]["total"], 90)  # choices stay
        # Kept: DRS's blank project after a Launch is not a project, and
        # another real project afterwards starts fresh.
        self.assertEqual(self.c._project_seen, seen)
        self.assertEqual(self.config_bytes(), before)

    def test_refresh_and_launch_wait_while_closing(self):
        self.act("close_resolve")
        for name in ("refresh", "launch_resolve"):
            ok, error = self.c.action(name, {})
            self.assertFalse(ok, name)
            self.assertEqual(error, CLOSING)

    def test_a_refused_close_keeps_drs_open(self):
        self.resolve.quit_result = False
        ok, _ = self.act("close_resolve")
        self.assertTrue(ok)  # queued; the refusal comes back as a notice
        self.c.wait_idle()
        state = self.c.state()
        self.assertIn("did not agree to close", state["notice"])
        self.assertFalse(state["drsClosing"])
        self.assertFalse(state["connected"])  # the adapter let go of DRS


class ExitWatchTests(CloseCase):
    def test_drs_gone_is_said_and_launch_works_again(self):
        self.running = False
        self.act("close_resolve")
        self.assertTrue(self.wait_for(
            lambda: not self.c.state()["drsClosing"]))
        texts = [line["text"] for line in self.c.state()["log"]]
        self.assertIn("DaVinci Resolve has closed.", texts)
        self.assertNotEqual(self.c.action("refresh", {})[1], CLOSING)

    def test_still_running_after_the_limit_gives_way(self):
        old = wc.EXIT_WAIT_SECONDS
        wc.EXIT_WAIT_SECONDS = 0.05
        self.addCleanup(setattr, wc, "EXIT_WAIT_SECONDS", old)
        self.running = True
        self.act("close_resolve")
        self.assertTrue(self.wait_for(
            lambda: not self.c.state()["drsClosing"]))
        self.assertIn("DRS is still running after Companion asked it to "
                      "close.", self.c.state()["notice"])
        self.assertNotEqual(self.c.action("refresh", {})[1], CLOSING)

    def test_unknown_answer_is_not_gone(self):
        self.running = None
        self.act("close_resolve")
        threading.Event().wait(0.1)
        self.c.pump()
        self.assertTrue(self.c.state()["drsClosing"])


class HungCloseTests(CloseCase):
    def test_close_companion_works_while_quit_hangs(self):
        gate = threading.Event()
        self.resolve.quit_gate = gate
        self.addCleanup(gate.set)
        self.assertEqual(self.c.action("close_resolve", {}), (True, None))
        self.assertTrue(self.wait_for(
            lambda: self.c.worker.current_job == "close_resolve"))
        self.assertFalse(self.c.can_quit())  # not yet overdue
        self.c.worker.job_started = wc._clock() - 61
        self.assertTrue(self.c.can_quit())
        self.c.stopping.set()  # as Close Companion does
        self.assertTrue(launch.should_stop(self.c, None, None))
        self.c.stopping.clear()
        self.assertIn("DRS has not closed after 60 seconds.",
                      self.c.state()["job"]["detail"])
        self.assertIn("still working", self.c.action("refresh", {})[1])
        self.c.render_percent = 0  # a render still blocks quitting
        try:
            self.assertFalse(self.c.can_quit())
        finally:
            self.c.render_percent = None


class RestartGuardTests(CloseCase):
    def test_guard_text_after_ninety_seconds_of_no_answer(self):
        self.running = False
        self.act("close_resolve")
        self.wait_for(lambda: not self.c.state()["drsClosing"])
        silent = Status(False, resolve_running=True,
                        message="DaVinci Resolve is running but does not "
                                "answer.")
        with self.c.lock:
            self.c._connected(silent)
        self.assertNotIn("opened again", self.c.notice)
        self.c._silent_since = wc._clock() - 91
        with self.c.lock:
            self.c._connected(silent)
        self.assertIn("DRS was opened again while Companion stayed open",
                      self.c.notice)


class StateAndPageTests(CloseCase):
    def test_state_has_drs_closing(self):
        self.assertIs(self.c.state()["drsClosing"], False)


class PagePins(unittest.TestCase):
    def test_top_bar_slot(self):
        page_has(self, "btn('Close DRS', closeDrs, '', busy)")
        # One Launch button only: the top bar holds none (it is on the
        # not-connected card).
        page_has(self, "const drsSlot = s.connected ? btn('Close DRS', "
                 "closeDrs, '', busy) : null;")
        page_has(self, "act('close_resolve')")
        page_has(self, "window.confirm(")
        page_has(self, "Close DaVinci Resolve Studio? Companion saves the "
                 "open project first, then closes DRS.")
        page_has(self, " Companion's picks and cut list are cleared; your "
                 "choices stay.")

    def test_panel_launch_waits_while_closing(self):
        page_has(self, "btn('Launch DRS', () => "
                 "act('launch_resolve'), 'pri', s.busy || s.drsClosing)")


if __name__ == "__main__":
    unittest.main()
