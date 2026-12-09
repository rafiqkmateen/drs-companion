"""Tests for the cut list: editing, limits, build gating."""

import unittest

from drs_companion.logic import cutlist as cl
from drs_companion.logic.transitions import BUILT_INS, TransitionRef

CROSS = BUILT_INS[0]
WHIP = TransitionRef("Whip", "fusion")
LIMITS = cl.Limits(max_seconds=58, handle=25, trans_min=10, trans_max=20)
WORKING = set(BUILT_INS) | {WHIP}


def cut(name, start, end, frames=1200, fps=25.0):
    return cl.Cut(clip_uid=name, clip_name=name + ".MP4", start=start, end=end,
                  fps=fps, clip_frames=frames)


def sample_list():
    return cl.CutList([cut("a", 75, 285), cut("a", 480, 685),
                       cut("b", 150, 355)],
                      [cl.Join(CROSS, 12), cl.Join(WHIP, 16)])


class ModelTests(unittest.TestCase):
    def test_append_range_has_exclusive_end(self):
        # Resolve 21.2.0.6: AppendToTimeline's endFrame is excluded
        # (start 37, end 94 placed 57 frames).
        self.assertEqual(cl.append_range(cut("a", 75, 285)), (75, 285))

    def test_joins_default_to_none(self):
        lst = cl.CutList([cut("a", 75, 285), cut("b", 100, 300)])
        self.assertEqual(lst.joins, [cl.Join(None, 0)])

    def test_join_count_must_match(self):
        with self.assertRaises(ValueError):
            cl.CutList([cut("a", 75, 285)], [cl.Join(CROSS, 12)])

    def test_rows_show_picture_clip_start_end_length(self):
        rows = sample_list().rows()
        self.assertEqual(rows[0], {"picture": None, "clip": "a.MP4",
                                   "start": "00:03.0", "end": "00:11.4",
                                   "length": "8.4 s"})

    def test_row_length_matches_the_shown_start_and_end(self):
        # 00:00.0 to 00:14.5 read "14.6 s" before.
        row = cl.CutList([cut("a", 0, 350, fps=24.0)]).rows()[0]
        self.assertEqual((row["start"], row["end"], row["length"]),
                         ("00:00.0", "00:14.5", "14.5 s"))

    def test_summary(self):
        self.assertEqual(sample_list().summary(LIMITS),
                         "3 cuts · 24.8 of 58 seconds")


class EditTests(unittest.TestCase):
    def test_move_down_and_up_keeps_transitions_with_the_gap(self):
        lst = sample_list()
        lst.move(0, +1)
        self.assertEqual([c.start for c in lst.cuts], [480, 75, 150])
        # The transition belongs to the gap position, not to a cut.
        self.assertEqual(lst.joins, [cl.Join(CROSS, 12), cl.Join(WHIP, 16)])
        self.assertTrue(lst.edited)
        lst.move(1, -1)
        self.assertEqual([c.start for c in lst.cuts], [75, 480, 150])

    def test_move_past_ends_is_refused(self):
        lst = sample_list()
        with self.assertRaises(IndexError):
            lst.move(0, -1)
        with self.assertRaises(IndexError):
            lst.move(2, +1)
        self.assertFalse(lst.edited)

    def test_remove_middle_keeps_the_gap_before(self):
        lst = sample_list()
        lst.remove(1)
        self.assertEqual([c.start for c in lst.cuts], [75, 150])
        self.assertEqual(lst.joins, [cl.Join(CROSS, 12)])

    def test_remove_first_and_last(self):
        lst = sample_list()
        lst.remove(0)
        self.assertEqual(lst.joins, [cl.Join(WHIP, 16)])
        lst = sample_list()
        lst.remove(2)
        self.assertEqual(lst.joins, [cl.Join(CROSS, 12)])
        lst.remove(0)
        lst.remove(0)
        self.assertEqual((lst.cuts, lst.joins), ([], []))

    def test_trim_both_ends(self):
        lst = sample_list()
        lst.trim(0, start=100)
        lst.trim(0, end=250)
        self.assertEqual((lst.cuts[0].start, lst.cuts[0].end), (100, 250))
        self.assertTrue(lst.edited)

    def test_trim_outside_clip_or_empty_is_refused(self):
        lst = sample_list()
        for kwargs in ({"start": -1}, {"end": 1201}, {"start": 285},
                       {"start": 200, "end": 150}):
            with self.assertRaises(ValueError):
                lst.trim(0, **kwargs)
        self.assertFalse(lst.edited)

    def test_set_transition_only_from_working_ones(self):
        lst = sample_list()
        lst.set_join(0, None, 0, available=WORKING)
        self.assertEqual(lst.joins[0], cl.Join(None, 0))
        lst.set_join(0, WHIP, 14, available=WORKING)
        self.assertEqual(lst.joins[0], cl.Join(WHIP, 14))
        with self.assertRaises(ValueError):
            lst.set_join(1, TransitionRef("Broken", "fusion"), 12,
                         available=WORKING)

    def test_locked_list_refuses_every_edit(self):
        lst = sample_list()
        lst.locked = True
        for action in (lambda: lst.move(0, 1), lambda: lst.remove(0),
                       lambda: lst.trim(0, start=100),
                       lambda: lst.set_join(0, None, 0, available=WORKING)):
            with self.assertRaises(cl.CutListBusy):
                action()
        self.assertFalse(lst.edited)
        lst.locked = False
        lst.move(0, 1)

    def test_unedited_list_does_not_ask_before_planning_again(self):
        self.assertFalse(sample_list().edited)


class LimitTests(unittest.TestCase):
    def test_clean_list_has_no_problems_and_can_build(self):
        lst = sample_list()
        self.assertEqual(cl.problems(lst, LIMITS, WORKING), [])
        self.assertTrue(cl.can_build(lst, LIMITS, WORKING))

    def test_empty_list_cannot_build(self):
        self.assertFalse(cl.can_build(cl.CutList([]), LIMITS, WORKING))

    def test_busy_cannot_build(self):
        self.assertFalse(cl.can_build(sample_list(), LIMITS, WORKING,
                                      busy=True))

    def test_total_over_limit_is_flagged(self):
        lst = cl.CutList([cut("a", 25, 1000), cut("b", 25, 600)])
        found = cl.problems(lst, LIMITS, WORKING)
        self.assertEqual(len(found), 1)
        self.assertIn("62 seconds", found[0].text)
        self.assertIn("58 second limit", found[0].text)
        self.assertFalse(cl.can_build(lst, LIMITS, WORKING))

    def test_over_sixty_seconds_is_fine_under_a_longer_target(self):
        # 62 s against a 75 s target: no length problem.
        lst = cl.CutList([cut("a", 25, 1000, frames=2000),
                          cut("b", 25, 600, frames=2000)],
                         [cl.Join(None, 0)])
        loose = cl.Limits(max_seconds=75, handle=25, trans_min=10,
                          trans_max=20)
        kinds = [p.kind for p in cl.problems(lst, loose, WORKING)]
        self.assertNotIn("total", kinds)
        self.assertNotIn("ceiling", kinds)
        self.assertTrue(cl.can_build(lst, loose, WORKING))

    def test_target_bounds_are_one_second_to_one_hour(self):
        self.assertEqual((cl.MIN_TARGET_SECONDS, cl.MAX_TARGET_SECONDS),
                         (1, 3600))
        self.assertFalse(hasattr(cl, "LIMIT_SECONDS"))
        self.assertIn("MIN_TARGET_SECONDS", cl.__all__)
        self.assertIn("MAX_TARGET_SECONDS", cl.__all__)
        self.assertNotIn("LIMIT_SECONDS", cl.__all__)

    def test_missing_spare_frames_before_and_after(self):
        lst = cl.CutList([cut("a", 10, 200), cut("b", 300, 1190)],
                         [cl.Join(None, 0)])
        texts = [p.text for p in cl.problems(lst, LIMITS, WORKING)]
        self.assertTrue(any("Cut 1" in t and "10 spare frames before" in t
                            for t in texts), texts)
        self.assertTrue(any("Cut 2" in t and "10 spare frames after" in t
                            for t in texts), texts)

    def test_transition_needing_more_spare_frames_than_exist(self):
        limits = cl.Limits(max_seconds=58, handle=2, trans_min=10,
                           trans_max=20)
        lst = cl.CutList([cut("a", 100, 1195), cut("b", 4, 300)],
                         [cl.Join(CROSS, 20)])
        texts = [p.text for p in cl.problems(lst, limits, WORKING)]
        self.assertTrue(any("Transition 1" in t and "10 spare frames" in t
                            for t in texts), texts)

    def test_transition_length_outside_range(self):
        lst = sample_list()
        lst.joins[0] = cl.Join(CROSS, 25)
        texts = [p.text for p in cl.problems(lst, LIMITS, WORKING)]
        self.assertTrue(any("between 10 and 20" in t for t in texts), texts)

    def test_transition_not_working_is_flagged(self):
        lst = sample_list()
        working = set(BUILT_INS)
        texts = [p.text for p in cl.problems(lst, LIMITS, working)]
        self.assertTrue(any("Whip" in t and "does not work" in t
                            for t in texts), texts)

    def test_cut_too_short_for_its_transitions(self):
        lst = cl.CutList([cut("a", 100, 300), cut("b", 100, 115),
                          cut("c", 100, 300)],
                         [cl.Join(CROSS, 20), cl.Join(CROSS, 20)])
        texts = [p.text for p in cl.problems(lst, LIMITS, WORKING)]
        self.assertTrue(any("Cut 2" in t and "too short" in t for t in texts),
                        texts)

    def test_nothing_is_changed_by_checking(self):
        lst = sample_list()
        before = (list(lst.cuts), list(lst.joins))
        cl.problems(lst, cl.Limits(1, 500, 10, 20), set())
        self.assertEqual((lst.cuts, lst.joins), before)


if __name__ == "__main__":
    unittest.main()
