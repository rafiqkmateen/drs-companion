"""Window decisions that need no screen: pill, positions, flags, buttons."""

import unittest

from drs_companion.adapter.resolve_adapter import Status
from drs_companion.logic import cutlist as cl
from drs_companion.logic.transitions import BUILT_INS, TransitionRef
from drs_companion.web import state

CROSS = BUILT_INS[0]
LIMITS = cl.Limits(58, 25, 10, 20, 25.0)


def cut(start, end, frames=1200):
    return cl.Cut("a", "a.MP4", start, end, 25.0, frames)


class PillTests(unittest.TestCase):
    def test_connection_pill(self):
        self.assertEqual(state.pill(Status(True)), ("● Connected", "ok"))
        self.assertEqual(state.pill(Status(False)),
                         ("● Disconnected", "bad"))
        self.assertEqual(state.pill(None), ("● Disconnected", "bad"))


class PositionTests(unittest.TestCase):
    def test_parse_positions(self):
        self.assertEqual(state.parse_position("00:03.0", 25), 75)
        self.assertEqual(state.parse_position("1:15.2", 25), 1880)
        self.assertEqual(state.parse_position("19.2", 25), 480)
        self.assertEqual(state.parse_position(" 00:11.4 ", 25), 285)

    def test_bad_positions(self):
        for text in ("", "abc", "1:2:3:4", "-3", "00:75.0"):
            with self.assertRaises(ValueError):
                state.parse_position(text, 25)


class FlagTests(unittest.TestCase):
    def test_flags_point_at_cuts_and_gaps(self):
        whip = TransitionRef("Whip", "fusion")
        lst = cl.CutList([cut(10, 200), cut(300, 500)], [cl.Join(whip, 12)])
        flags = state.flags(lst, LIMITS, set(BUILT_INS))
        self.assertEqual(flags.cuts, {0})
        self.assertEqual(flags.gaps, {0})
        self.assertEqual(len(flags.texts), 2)

    def test_clean_list(self):
        lst = cl.CutList([cut(75, 285), cut(480, 685)], [cl.Join(CROSS, 12)])
        flags = state.flags(lst, LIMITS, set(BUILT_INS))
        self.assertEqual((flags.cuts, flags.gaps, flags.texts),
                         (set(), set(), []))


class ButtonTests(unittest.TestCase):
    def test_build_buttons(self):
        good = cl.CutList([cut(75, 285)])
        self.assertTrue(state.build_enabled(good, LIMITS, set(), busy=False,
                                            connected=True))
        self.assertFalse(state.build_enabled(good, LIMITS, set(), busy=True,
                                             connected=True))
        self.assertFalse(state.build_enabled(good, LIMITS, set(),
                                             busy=False, connected=False))
        self.assertFalse(state.build_enabled(None, LIMITS, set(),
                                             busy=False, connected=True))
        bad = cl.CutList([cut(0, 285)])
        self.assertFalse(state.build_enabled(bad, LIMITS, set(), busy=False,
                                             connected=True))

    def test_plan_needs_ticked_clips(self):
        self.assertTrue(state.plan_enabled(2, busy=False, connected=True))
        self.assertFalse(state.plan_enabled(0, busy=False, connected=True))
        self.assertFalse(state.plan_enabled(2, busy=True, connected=True))

    def test_replan_asks_only_after_hand_changes(self):
        lst = cl.CutList([cut(75, 285), cut(480, 685)])
        self.assertFalse(state.must_ask_before_replan(lst))
        lst.remove(1)
        self.assertTrue(state.must_ask_before_replan(lst))
        self.assertFalse(state.must_ask_before_replan(None))


if __name__ == "__main__":
    unittest.main()
