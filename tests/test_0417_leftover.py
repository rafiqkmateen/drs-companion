"""0.4.17, item 22: a left-over render copy that may still be writing.

Before a left-over render copy (Resolve.exe -bgr) is ended on Companion's
own, Windows' bytes-written count for it is read twice, a few seconds
apart (no sleeping: each copy's last reading is kept and compared on the
next look). Growing or unreadable: it is not ended. Launch DRS then does
not start DRS, an already running DRS is not asked, and the person may
answer "End it anyway?". After Close DRS such a copy is left and that is
said. Every process here is a stand-in: the real-handle tests use only
child processes they start.
"""

import os
import re
import subprocess
import sys
import threading
import time
import unittest
from datetime import timedelta
from unittest import mock

from drs_companion.adapter import connection, process_handle
from drs_companion.adapter import readiness as rd
from drs_companion.adapter.resolve_adapter import Status
from drs_companion.web import controller as wc
from tests.helpers import PROJECT_DIR
from tests.test_0413_helper import (MAIN_START, GateCase, Read,
                                    running_line, server_line)
from tests.test_close_drs_screen import CloseCase

OLD = MAIN_START - timedelta(minutes=3)
NEWER = MAIN_START + timedelta(minutes=1)
WINDOWS = sys.platform == "win32"


def at(seconds):
    return MAIN_START + timedelta(seconds=seconds)


def page_line(when):
    return ("[0x1] | SyManager.Signals | INFO  | %s,000 | Main view page "
            "is changed to 1\n" % when.strftime("%Y-%m-%d %H:%M:%S"))


class FakeHandle:
    """A stand-in for a held process handle."""

    def __init__(self, pid, made, world):
        self.pid, self.made, self.world = pid, made, world
        self.missing = pid in world.missing
        self.closed = False
        world.opened.append(pid)

    def gone(self):
        return self.missing or self.pid in self.world.exited

    def written(self):
        value = self.world.written.get(self.pid)
        return value() if callable(value) else value

    def terminate(self):
        if self.pid in self.world.refuse_end:
            return False
        self.world.ended.append(self.pid)
        self.world.exited.add(self.pid)
        return True

    def close(self):
        self.closed = True
        self.world.closed.append(self.pid)


class World:
    """The process list, write counts and clock the sampler sees."""

    def __init__(self):
        self.found = []
        self.written = {}
        self.missing, self.exited, self.refuse_end = set(), set(), set()
        self.opened, self.ended, self.closed = [], [], []
        self.now = 1000.0
        self.broken = False

    def processes(self):
        if self.broken:
            raise OSError("no list")
        return list(self.found)

    def copies(self, **kw):
        return connection.RenderCopies(
            processes=self.processes,
            opener=lambda pid, made: FakeHandle(pid, made, self),
            clock=lambda: self.now, **kw)


class SamplerTests(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.w.found = [(7, OLD, True)]
        self.w.written = {7: 0}
        self.c = self.w.copies()

    def state(self):
        look = self.c.look()
        return {c.pid: c.state for c in look.copies}

    def test_first_reading_is_not_known(self):
        self.assertEqual(self.state(), {7: connection.UNSURE})

    def gap(self, written=None):
        self.w.now += connection.IDLE_GAP_SECONDS
        if written is not None:
            self.w.written[7] = written
        return self.state()

    def test_idle_only_after_no_growth_over_two_gaps_in_a_row(self):
        # Audit finding 2, set from the real meter (2026-12-09): three
        # gaps with no growth at all (one zero gap came just before a
        # render began writing; never two).
        self.assertEqual(connection.IDLE_GAPS, 3)
        self.assertEqual(connection.IDLE_GROWTH, 0)
        self.state()
        self.assertEqual(self.gap(), {7: connection.UNSURE})
        self.assertEqual(self.gap(), {7: connection.UNSURE})
        self.assertEqual(self.gap(), {7: connection.IDLE})

    def test_a_zero_gap_just_before_writing_is_not_idle(self):
        # The real start of a reused copy: 243 B, then exactly 0, then
        # writing.
        self.state()
        self.assertEqual(self.gap(243), {7: connection.WRITING})
        self.assertEqual(self.gap(), {7: connection.WRITING})
        self.assertEqual(self.gap(), {7: connection.WRITING})
        self.assertEqual(self.gap(10 ** 9), {7: connection.WRITING})

    def test_any_growth_is_writing(self):
        self.state()
        self.assertEqual(self.gap(1), {7: connection.WRITING})

    def test_a_slow_writer_with_one_quiet_gap_is_still_writing(self):
        # A slow render, or one whose buffer shows nothing for 3 seconds.
        self.state()
        self.assertEqual(self.gap(100), {7: connection.WRITING})
        self.assertEqual(self.gap(), {7: connection.WRITING})
        self.assertEqual(self.gap(200), {7: connection.WRITING})
        self.assertEqual(self.gap(), {7: connection.WRITING})
        self.assertEqual(self.gap(), {7: connection.WRITING})
        self.assertEqual(self.gap(), {7: connection.IDLE})

    def test_the_rule_is_set_in_one_place(self):
        w = World()
        w.found, w.written = [(7, OLD, True)], {7: 0}
        c = w.copies(gaps=1, growth=50)
        c.look()
        w.now += connection.IDLE_GAP_SECONDS
        w.written[7] = 50
        self.assertEqual({x.pid: x.state for x in c.look().copies},
                         {7: connection.IDLE})

    def test_two_readings_too_close_decide_nothing(self):
        self.state()
        self.w.now += connection.IDLE_GAP_SECONDS / 3
        self.assertEqual(self.state(), {7: connection.UNSURE})
        self.assertEqual(self.gap(), {7: connection.UNSURE})
        self.assertEqual(self.gap(), {7: connection.UNSURE})
        self.assertEqual(self.gap(), {7: connection.IDLE})

    def test_a_close_reading_keeps_the_last_answer(self):
        self.state()
        self.w.now += connection.IDLE_GAP_SECONDS
        self.w.written[7] = 10 ** 9
        self.assertEqual(self.state(), {7: connection.WRITING})
        self.w.now += 0.1
        self.assertEqual(self.state(), {7: connection.WRITING})

    def test_an_old_reading_starts_again(self):
        self.state()
        self.w.now += connection.MAX_GAP_SECONDS + 1
        self.assertEqual(self.state(), {7: connection.UNSURE})

    def test_unreadable_count(self):
        self.w.written[7] = None
        self.assertEqual(self.state(), {7: connection.UNREADABLE})

    def test_gone_is_not_unreadable(self):
        # Exited between the list and the look, or a reused id.
        self.w.missing.add(7)
        self.assertEqual(self.state(), {})
        self.w.missing.clear()
        self.w.exited.add(7)
        self.c = self.w.copies()
        self.assertEqual(self.state(), {})

    def test_only_render_copies_are_watched(self):
        self.w.found = [(1, MAIN_START, False), (2, OLD, None),
                        (3, None, True), (4, OLD, rd.CRASH_REPORT),
                        (7, OLD, True)]
        self.assertEqual(self.state(), {7: connection.UNSURE})
        self.assertEqual(self.w.opened, [7])

    def test_a_handle_is_held_and_closed_once_the_copy_goes(self):
        self.state()
        self.state()
        self.assertEqual(self.w.opened, [7])
        self.w.found = []
        self.state()
        self.assertEqual(self.w.closed, [7])

    def test_an_unreadable_list_is_none(self):
        self.w.broken = True
        self.assertIsNone(self.c.look())


class EndTests(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.c = self.w.copies()

    def settle(self, written):
        """Readings a gap apart, then ``written`` bytes before the next."""
        for _ in range(connection.IDLE_GAPS):
            self.c.look()
            self.w.now += connection.IDLE_GAP_SECONDS
        for pid, value in written.items():
            self.w.written[pid] = value

    def test_an_idle_copy_is_ended_through_its_handle(self):
        self.w.found = [(7, OLD, True)]
        self.w.written = {7: 0}
        self.settle({7: 0})
        got = self.c.end_helpers()
        self.assertEqual(self.w.ended, [7])
        self.assertEqual((got.ended, got.held, got.unsure), (1, 0, 0))

    def test_a_writing_or_unreadable_copy_is_left(self):
        self.w.found = [(7, OLD, True), (8, OLD, True)]
        self.w.written = {7: 0, 8: 0}
        self.settle({7: 10 ** 9, 8: None})
        got = self.c.end_helpers()
        self.assertEqual(self.w.ended, [])
        self.assertEqual((got.ended, got.held, got.unsure), (0, 2, 0))

    def test_a_first_reading_is_unsure_and_left(self):
        self.w.found = [(7, OLD, True)]
        self.w.written = {7: 0}
        got = self.c.end_helpers()
        self.assertEqual(self.w.ended, [])
        self.assertEqual((got.ended, got.held, got.unsure), (0, 0, 1))

    def test_end_it_anyway_ends_every_copy(self):
        self.w.found = [(7, OLD, True), (8, OLD, True)]
        self.w.written = {7: 0, 8: 0}
        self.settle({7: 10 ** 9})
        got = self.c.end_helpers(force=True)
        self.assertEqual(sorted(self.w.ended), [7, 8])
        self.assertEqual(got.ended, 2)

    def test_drs_itself_and_its_report_are_never_ended(self):
        self.w.found = [(1, MAIN_START, False), (4, OLD, rd.CRASH_REPORT),
                        (5, OLD, None)]
        self.c.end_helpers(force=True)
        self.c.allow_held()
        self.c.end_stale()
        self.assertEqual(self.w.ended, [])

    def test_a_copy_that_will_not_end_counts_as_left(self):
        self.w.found = [(7, OLD, True)]
        self.w.written = {7: 0}
        self.w.refuse_end.add(7)
        self.settle({7: 0})
        got = self.c.end_helpers()
        self.assertEqual((got.ended, got.held), (0, 1))

    def test_trouble_ends_nothing(self):
        self.w.broken = True
        got = self.c.end_helpers(force=True)
        self.assertEqual((got.ended, got.held, got.unsure), (0, 0, 0))


class StaleTests(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.c = self.w.copies()

    def settle(self, found, written_after):
        self.w.found = found
        self.w.written = {pid: 0 for pid, _, kind in found if kind is True}
        for _ in range(connection.IDLE_GAPS):
            self.c.end_stale()
            self.w.now += connection.IDLE_GAP_SECONDS
        self.w.written.update(written_after)
        return self.c.end_stale()

    def test_an_idle_copy_older_than_drs_is_ended(self):
        got = self.settle([(7, OLD, True), (8, MAIN_START, False)], {7: 0})
        self.assertEqual((self.w.ended, got.ended), ([7], 1))

    def test_a_writing_one_is_held(self):
        got = self.settle([(7, OLD, True), (8, MAIN_START, False)],
                          {7: 10 ** 9})
        self.assertEqual((self.w.ended, got.held), ([], 1))

    def test_drs_own_render_copy_is_never_touched(self):
        got = self.settle([(8, MAIN_START, False), (9, NEWER, True)], {9: 0})
        self.assertEqual((self.w.ended, got), ([], (0, 0, 0)))

    def test_a_copy_not_read_ends_nothing(self):
        for unread in ((3, None, None), (3, at(1), None), (3, None, False)):
            with self.subTest(unread=unread):
                self.w.ended = []
                got = self.settle([(7, OLD, True), (8, MAIN_START, False),
                                   unread], {7: 0})
                self.assertEqual((self.w.ended, got), ([], (0, 0, 0)))

    def test_no_drs_ends_nothing(self):
        got = self.settle([(7, OLD, True)], {7: 0})
        self.assertEqual((self.w.ended, got), ([], (0, 0, 0)))

    def test_yes_ends_only_the_copies_asked_about(self):
        got = self.settle([(7, OLD, True), (8, MAIN_START, False)],
                          {7: 10 ** 9})
        self.assertEqual(got.held, 1)
        self.c.allow_held()
        # A copy that turns up after the question is not ended by the yes.
        self.w.found.append((6, OLD - timedelta(seconds=5), True))
        self.w.written[6] = 0
        self.w.written[7] = 2 * 10 ** 9
        got = self.c.end_stale()
        self.assertEqual(self.w.ended, [7])
        self.assertEqual(got.ended, 1)


    def test_yes_counts_what_it_can_end(self):
        # Audit finding 3: a copy whose reading started again (unsure) is
        # allowed too; one with no handle can never be ended: not counted.
        self.w.found = [(7, OLD, True), (8, MAIN_START, False)]
        self.w.written = {7: 0}
        self.c.end_stale()
        self.w.now += connection.MAX_GAP_SECONDS + 1  # starts again
        self.assertEqual(self.c.allow_held(), 1)
        self.c.end_stale()
        self.assertEqual(self.w.ended, [7])

    def test_yes_with_no_handle_counts_nothing(self):
        c = connection.RenderCopies(
            processes=self.w.processes, opener=lambda pid, made: None,
            clock=lambda: self.w.now)
        self.w.found = [(7, OLD, True), (8, MAIN_START, False)]
        self.assertEqual(c.allow_held(), 0)

    def test_yes_with_no_list_counts_nothing(self):
        self.w.broken = True
        self.assertEqual(self.c.allow_held(), 0)


class SparingForceEndTests(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.c = self.w.copies()
        self.sent = []

    def end(self, copies=None):
        self.sent.append(copies())
        return True, "ended"

    def test_close_drs_force_end_spares_a_writing_copy(self):
        self.w.found = [(1, MAIN_START, False), (7, OLD, True),
                        (8, OLD, True)]
        self.w.written = {7: 0, 8: 0}
        for _ in range(connection.IDLE_GAPS):
            self.c.look()
            self.w.now += connection.IDLE_GAP_SECONDS
        self.w.written[7] = 10 ** 9
        listing = lambda: [(1, False), (7, False), (8, False)]  # noqa
        connection.end_drs_sparing(self.c, end=self.end, listing=listing)
        self.assertEqual(self.sent, [[(1, False), (8, False)]])

    def test_an_unsure_copy_is_spared_too(self):
        self.w.found = [(1, MAIN_START, False), (7, OLD, True)]
        self.w.written = {7: 0}
        connection.end_drs_sparing(self.c, end=self.end,
                                   listing=lambda: [(1, False), (7, False)])
        self.assertEqual(self.sent, [[(1, False)]])

    def test_an_unreadable_list_with_a_copy_spared_ends_nothing(self):
        self.w.found = [(7, OLD, True)]
        self.w.written = {7: 0}

        def broken():
            raise OSError("no list")
        connection.end_drs_sparing(self.c, end=self.end, listing=broken)
        self.assertEqual(self.sent, [[]])

    def test_an_unreadable_list_otherwise_is_as_end_drs(self):
        def broken():
            raise OSError("no list")
        seen = []

        def end(copies=None):
            try:
                copies()
            except OSError:
                seen.append("unreadable")
            return True, "ended"
        connection.end_drs_sparing(self.c, end=end, listing=broken)
        self.assertEqual(seen, ["unreadable"])


# ----- the start-up check (no DRS call while an older copy is held) ------

class HeldGateTests(GateCase):
    def gate(self, text, answers):
        check = self.make(Read([MAIN_START], helpers=1), text)
        self.calls = []
        self.answers = list(answers)

        def end():
            self.calls.append(self.now)
            got = self.answers.pop(0) if len(self.answers) > 1 \
                else self.answers[0]
            if got.ended:
                self.read = Read([MAIN_START])
            return got
        check.end_stale = end
        check.old_server = lambda run: True
        return check

    def test_a_held_copy_keeps_drs_unasked_however_long(self):
        held = connection.Outcome(0, 1, 0)
        text = running_line(at(0)) + page_line(at(47))
        check = self.gate(text, [held])
        for seconds in (60, rd.GIVE_UP_SECONDS + 5,
                        rd.NO_SERVER_SECONDS + 60, 3600):
            self.now = at(seconds)
            self.assertEqual(check(), rd.STARTING, seconds)
            self.assertTrue(check.copy_held)

    def test_unsure_waits_without_the_question(self):
        check = self.gate(running_line(at(0)), [connection.Outcome(0, 0, 1)])
        self.now = at(rd.NO_SERVER_SECONDS + 1)
        self.assertEqual(check(), rd.STARTING)
        self.assertFalse(check.copy_held)

    def test_once_ended_the_usual_wait_after_ending(self):
        text = running_line(at(0)) + page_line(at(47))
        check = self.gate(text, [connection.Outcome(0, 1, 0),
                                 connection.Outcome(1, 0, 0)])
        self.now = at(120)
        self.assertEqual(check(), rd.STARTING)
        self.assertTrue(check.copy_held)
        self.now = at(125)
        self.assertEqual(check(), rd.STARTING)
        self.assertFalse(check.copy_held)
        self.now = at(125 + rd.FREED_SECONDS)
        self.assertEqual(check(), rd.READY)

    def test_a_copy_that_finishes_by_itself_gets_the_usual_wait(self):
        # Audit finding 1: the copy goes on its own long after DRS started
        # (past NO_SERVER_SECONDS, an old script server seen): DRS is not
        # asked at once but after the wait as after any ending.
        text = running_line(at(0)) + page_line(at(47))
        check = self.gate(text, [connection.Outcome(0, 1, 0)])
        late = rd.NO_SERVER_SECONDS + 300
        self.now = at(late)
        self.assertEqual(check(), rd.STARTING)
        self.read = Read([MAIN_START])  # the copy has gone by itself
        self.now = at(late + 3)
        self.assertEqual(check(), rd.STARTING)
        self.assertFalse(check.copy_held)
        self.now = at(late + 3 + rd.FREED_SECONDS - 1)
        self.assertEqual(check(), rd.STARTING)
        self.now = at(late + 3 + rd.FREED_SECONDS)
        self.assertEqual(check(), rd.READY)

    def test_a_held_copy_stays_held_while_the_list_is_not_read(self):
        text = running_line(at(0)) + page_line(at(47))
        check = self.gate(text, [connection.Outcome(0, 1, 0)])
        self.now = at(rd.NO_SERVER_SECONDS + 60)
        self.assertEqual(check(), rd.STARTING)
        self.read = Read([MAIN_START], complete=False, helpers=1)
        self.now = at(rd.NO_SERVER_SECONDS + 3600)
        self.assertEqual(check(), rd.STARTING)
        self.assertTrue(check.copy_held)

    def test_a_working_drs_is_not_held_up(self):
        text = running_line(at(0)) + server_line(at(30))
        check = self.gate(text, [connection.Outcome(0, 1, 0)])
        self.now = at(100)
        self.assertEqual(check(), rd.READY)
        self.assertEqual(self.calls, [])
        self.assertFalse(check.copy_held)

    def test_the_flag_goes_when_drs_closes(self):
        check = self.gate(running_line(at(0)), [connection.Outcome(0, 1, 0)])
        self.now = at(30)
        check()
        self.assertTrue(check.copy_held)
        self.running = False
        check()
        self.assertFalse(check.copy_held)

    def test_plain_counts_still_work(self):
        check = self.gate(running_line(at(0)), [connection.Outcome(0, 0, 0)])
        check.end_stale = lambda: 0
        self.now = at(30)
        self.assertEqual(check(), rd.STARTING)
        self.assertFalse(check.copy_held)


# ----- the screen side ----------------------------------------------------

class LaunchTests(CloseCase):
    def setUp(self):
        super().setUp()
        self.order = []
        self.outcome = connection.Outcome(0, 0, 0)
        self.c.adapter.launch_resolve = lambda: self.order.append("launch")

        def end(force=False):
            self.order.append("end!" if force else "end")
            return connection.Outcome(1, 0, 0) if force else self.outcome
        self.c._end_helpers = end
        with self.c.lock:
            self.c.status = Status(False, resolve_running=False,
                                   message="DaVinci Resolve is not open.")

    def launch(self, running=False, **args):
        self.c.adapter.resolve_process_running = lambda: running
        return self.c.action("launch_resolve", args)

    def test_a_writing_copy_stops_launch_and_offers_the_question(self):
        self.outcome = connection.Outcome(0, 1, 0)
        ok, error = self.launch()
        self.assertFalse(ok)
        self.assertEqual(error, wc.LEFTOVER_LAUNCH_TEXT)
        self.assertEqual(self.order, ["end"])
        self.assertEqual(self.c.state()["leftover"], {"case": "launch"})
        for wanted in ("may still be writing", "Wait", "Launch DRS again"):
            self.assertIn(wanted, error)

    def test_a_first_reading_says_to_press_again_without_the_question(self):
        self.outcome = connection.Outcome(0, 0, 1)
        ok, error = self.launch()
        self.assertFalse(ok)
        self.assertEqual(error, wc.LEFTOVER_CHECKING_TEXT)
        self.assertIsNone(self.c.state()["leftover"])

    def test_yes_ends_it_then_launches(self):
        self.outcome = connection.Outcome(0, 1, 0)
        self.launch()
        ok, error = self.launch(confirm=True)
        self.assertEqual((ok, error), (True, None))
        self.assertEqual(self.order, ["end", "end!", "launch"])
        self.assertIsNone(self.c.state()["leftover"])

    def test_nothing_held_launches_as_before(self):
        self.assertEqual(self.launch(), (True, None))
        self.assertEqual(self.order, ["end", "launch"])

    def test_yes_never_starts_a_second_drs(self):
        self.assertEqual(self.launch(running=True, confirm=True),
                         (False, wc.ALREADY_RUNNING_TEXT))
        self.assertEqual(self.order, [])

    def test_unsure_whether_drs_runs_ends_nothing(self):
        self.assertEqual(self.launch(running=None), (True, None))
        self.assertEqual(self.order, ["launch"])

    def test_the_launch_card_goes_once_no_copy_is_left(self):
        # Audit finding 4: the watch's look found no copies.
        self.outcome = connection.Outcome(0, 1, 0)
        self.launch()
        self.assertEqual(self.c.state()["leftover"], {"case": "launch"})
        with self.c.lock:
            self.c._watch_seen("no-copies")
        self.assertIsNone(self.c.state()["leftover"])

    def test_the_watch_tells_when_the_copies_have_gone(self):
        look = connection.Look
        went = wc._copies_went
        self.assertEqual(went(False, look([], [], True)), (False, False))
        self.assertEqual(went(False, look([1], [], True)), (True, False))
        self.assertEqual(went(True, look([1], [], True)), (True, False))
        self.assertEqual(went(True, look([], [], True)), (False, True))
        self.assertEqual(went(True, None), (True, False))  # unreadable

    def test_question_words(self):
        self.assertEqual(wc.LEFTOVER_ASK, "End it anyway? The video it is "
                         "writing may be unfinished.")


class RunningCopyHeldTests(CloseCase):
    """DRS already running beside an older copy that may still write."""

    def setUp(self):
        super().setUp()

        class Gate:
            copy_held = True

            def __call__(self):
                return rd.READY
        self.c.adapter._ready_check = Gate()
        self.allowed = []
        self.can_end = 1

        def allow():
            self.allowed.append(1)
            return self.can_end
        self.c._allow_copies = allow

    def test_starting_card_says_why_and_offers_the_question(self):
        with self.c.lock:
            self.c.status = None
            self.c._drs_starting()
        state = self.c.state()
        self.assertEqual(state["notice"], wc.LEFTOVER_RUNNING_TEXT)
        self.assertEqual(state["leftover"], {"case": "running"})

    def test_plain_starting_is_unchanged(self):
        self.c.adapter._ready_check.copy_held = False
        with self.c.lock:
            self.c.status = None
            self.c._drs_starting()
        state = self.c.state()
        self.assertEqual(state["notice"], rd.STARTING_TEXT)
        self.assertIsNone(state["leftover"])

    def test_yes_lets_the_check_end_it_without_starting_drs(self):
        with self.c.lock:
            self.c.status = None
            self.c._drs_starting()
        launched = []
        self.c.adapter.launch_resolve = lambda: launched.append(1)
        self.assertEqual(self.c.action("end_leftover", {}), (True, None))
        self.assertEqual((self.allowed, launched), ([1], []))
        self.assertIn(wc.LEFTOVER_ENDING_TEXT, self.texts())

    def texts(self):
        return [line["text"] for line in self.c.state()["log"]]

    def test_yes_that_can_end_nothing_says_so(self):
        # Audit finding 3.
        self.can_end = 0
        with self.c.lock:
            self.c.status = None
            self.c._drs_starting()
        ok, error = self.c.action("end_leftover", {})
        self.assertFalse(ok)
        self.assertEqual(error, wc.LEFTOVER_CANNOT_END_TEXT)
        self.assertNotIn(wc.LEFTOVER_ENDING_TEXT, self.texts())
        for wanted in ("End DRS", "Task Manager"):
            self.assertIn(wanted, error)

    def test_yes_with_nothing_held_is_refused(self):
        self.c.adapter._ready_check.copy_held = False
        ok, _ = self.c.action("end_leftover", {})
        self.assertFalse(ok)
        self.assertEqual(self.allowed, [])


class CloseDrsLeavesItTests(CloseCase):
    def close(self, outcome):
        self.running = False
        self.c._end_helpers = lambda: outcome
        self.act("close_resolve")
        self.assertTrue(self.wait_for(
            lambda: not self.c.state()["drsClosing"]))
        return self.c.state()

    def test_a_writing_copy_is_left_and_that_is_said(self):
        state = self.close(connection.Outcome(0, 1, 0))
        self.assertEqual(state["notice"], wc.LEFTOVER_CLOSED_TEXT)
        self.assertNotEqual(state["notice"], wc.GONE_TEXT)
        texts = [line["text"] for line in state["log"]]
        self.assertIn(wc.LEFTOVER_CLOSED_TEXT, texts)

    def test_nothing_left_is_as_before(self):
        state = self.close(connection.Outcome(1, 0, 0))
        self.assertEqual(state["notice"], wc.GONE_TEXT)

    def test_the_watch_reads_the_copies_while_it_waits(self):
        looks = []
        self.c._look_copies = lambda: looks.append(1)
        self.close(connection.Outcome(0, 0, 0))
        self.assertTrue(looks)


class WiringTests(unittest.TestCase):
    def source(self, *parts):
        with open(os.path.join(PROJECT_DIR, *parts), encoding="utf-8") as h:
            return re.sub(r"\s+", " ", h.read().replace("\\\n", ""))

    def test_only_the_real_start_wires_the_sampler(self):
        main = self.source("drs_companion", "__main__.py")
        start = main.index("places = startup.Places.real(APP_FOLDER)")
        for wire in ("connection.RenderCopies()",
                     "controller._end_helpers = copies.end_helpers",
                     "controller._look_copies = copies.look",
                     "controller._allow_copies = copies.allow_held",
                     "_ready_check.end_stale = copies.end_stale",
                     "connection.end_drs_sparing(copies)"):
            self.assertEqual(main.count(wire), 1, wire)
            self.assertGreater(main.index(wire), start, wire)

    def test_the_page_asks_end_it_anyway(self):
        page = self.source("drs_companion", "web", "static", "app.js")
        self.assertIn("End it anyway? The video it is writing may be "
                      "unfinished.", page)
        self.assertIn("act('end_leftover')", page)
        self.assertIn("act('launch_resolve', { confirm: true })", page)


# ----- real handles, on child processes this test starts only -------------

WRITER = """\
import os, sys, time
path = sys.argv[1]
with open(path, "wb") as h:
    while True:
        h.write(b"x" * 262144); h.flush(); os.fsync(h.fileno())
        time.sleep(0.05)
"""


@unittest.skipUnless(WINDOWS, "Windows processes")
class RealHandleTests(unittest.TestCase):
    def setUp(self):
        from tests.helpers import TempDir
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)

    def child(self, code, *args):
        proc = subprocess.Popen([sys.executable, "-I", "-c", code] +
                                list(args),
                                stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                                creationflags=getattr(
                                    subprocess, "CREATE_NO_WINDOW", 0))

        def end():
            if proc.poll() is None:
                proc.kill()
            proc.wait(10)
        self.addCleanup(end)
        return proc

    def made(self, pid):
        found = [m for p, m, _ in rd._processes_win(
            "python.exe", classify=lambda line: True) if p == pid]
        if not found:
            found = [m for p, m, _ in rd._processes_win(
                os.path.basename(sys.executable).lower(),
                classify=lambda line: True) if p == pid]
        self.assertTrue(found and found[0] is not None)
        return found[0]

    def test_counts_writing_and_idle_children_and_ends_through_handle(self):
        writer = self.child(WRITER, os.path.join(self.root, "out.bin"))
        idle = self.child("import time; time.sleep(60)")
        time.sleep(0.5)
        handles = {}
        for proc in (writer, idle):
            handles[proc] = process_handle.CopyHandle(proc.pid,
                                                  self.made(proc.pid))
            self.addCleanup(handles[proc].close)
            self.assertFalse(handles[proc].missing)
        first = {p: h.written() for p, h in handles.items()}
        time.sleep(1.5)
        second = {p: h.written() for p, h in handles.items()}
        self.assertGreater(second[writer] - first[writer], 1024 * 1024)
        self.assertLess(second[idle] - first[idle], 64 * 1024)
        self.assertFalse(handles[idle].gone())
        self.assertTrue(handles[idle].terminate())
        idle.wait(10)
        self.assertTrue(handles[idle].gone())

    def test_a_wrong_start_time_is_not_that_process(self):
        idle = self.child("import time; time.sleep(60)")
        time.sleep(0.3)
        handle = process_handle.CopyHandle(idle.pid, self.made(idle.pid) -
                                       timedelta(seconds=5))
        self.addCleanup(handle.close)
        self.assertTrue(handle.missing)
        self.assertFalse(handle.terminate())
        self.assertIsNone(idle.poll())

    def test_an_id_with_no_process_is_missing(self):
        idle = self.child("import time")
        idle.wait(10)
        handle = process_handle.CopyHandle(idle.pid, MAIN_START)
        self.addCleanup(handle.close)
        self.assertTrue(handle.gone())


if __name__ == "__main__":
    unittest.main()
