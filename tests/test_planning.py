"""Tests for cut planning: automatic and marked."""

import unittest
from fractions import Fraction

from drs_companion.logic import clips, planning
from drs_companion.logic.timecode import fps_fraction


def clip(uid, frames, fps=25.0):
    return clips.ClipFacts(uid=uid, name=uid + ".MP4", width=5120, height=2880,
                           fps=fps, codec="H.265", bit_depth=10, frames=frames,
                           file_path="X:\\" + uid + ".MP4", is_video=True)


def total_seconds(cuts):
    return sum(Fraction(c.length) / fps_fraction(c.fps) for c in cuts)


class AutomaticTests(unittest.TestCase):
    def test_mockup_example_seven_cuts_57_96_seconds(self):
        a, b = clip("SHOT_0041", 1200), clip("SHOT_0044", 1800)
        result = planning.plan_automatic([a, b], count=7, max_seconds=58,
                                         handle=25)
        cuts = result.cuts
        self.assertEqual(len(cuts), 7)
        self.assertTrue(all(c.length == 207 for c in cuts))
        self.assertEqual(sum(c.length for c in cuts), 1449)
        self.assertEqual(total_seconds(cuts), Fraction(5796, 100))
        self.assertEqual([c.clip_uid for c in cuts], ["SHOT_0041"] * 3 +
                         ["SHOT_0044"] * 4)
        for c in cuts:
            self.assertGreaterEqual(c.start, 25)
            self.assertLessEqual(c.end, c.clip_frames - 25)
        for first, second in zip(cuts, cuts[1:]):
            if first.clip_uid == second.clip_uid:
                self.assertLessEqual(first.end, second.start)

    def test_total_never_reaches_limit_with_fractional_rate(self):
        result = planning.plan_automatic([clip("a", 5000, 23.976)], count=7,
                                         max_seconds=59.9, handle=25)
        self.assertLessEqual(total_seconds(result.cuts), Fraction("59.9"))
        self.assertLess(total_seconds(result.cuts), 60)

    def test_short_clip_warned_and_left_out(self):
        result = planning.plan_automatic(
            [clip("SHOT_0045", 60), clip("SHOT_0041", 1200)], count=2,
            max_seconds=20, handle=25)
        self.assertTrue(all(c.clip_uid == "SHOT_0041" for c in result.cuts))
        warnings = [m.text for m in result.messages if m.level == "warning"]
        self.assertIn(
            "SHOT_0045.MP4 is too short for 25 spare frames each side",
            warnings)

    def test_no_usable_clip_gives_no_cuts(self):
        result = planning.plan_automatic([clip("a", 40)], count=3,
                                         max_seconds=20, handle=25)
        self.assertEqual(result.cuts, [])
        self.assertTrue(any(m.level == "warning" for m in result.messages))

    def test_strongest_motion_is_chosen(self):
        # 100 s clip; motion is strong between 70 s and 80 s only.
        samples = [(t / 2, 0.9 if 70 <= t / 2 < 80 else 0.01)
                   for t in range(0, 200)]
        result = planning.plan_automatic([clip("a", 2500)], count=1,
                                         max_seconds=10, handle=25,
                                         motion={"a": samples})
        cut = result.cuts[0]
        self.assertEqual(cut.length, 250)
        self.assertGreaterEqual(cut.start, 1700)
        self.assertLessEqual(cut.start, 1800)
        self.assertTrue(result.used_motion)

    def test_two_cuts_take_the_two_strong_regions(self):
        samples = [(t / 2, 0.9 if (10 <= t / 2 < 14 or 60 <= t / 2 < 64)
                    else 0.0) for t in range(0, 200)]
        result = planning.plan_automatic([clip("a", 2500)], count=2,
                                         max_seconds=8, handle=25,
                                         motion={"a": samples})
        starts = [c.start for c in result.cuts]
        self.assertTrue(225 <= starts[0] <= 275, starts)
        self.assertTrue(1475 <= starts[1] <= 1525, starts)

    def test_without_motion_cuts_are_evenly_spaced_and_said_so(self):
        result = planning.plan_automatic([clip("a", 1050)], count=3,
                                         max_seconds=12, handle=25)
        cuts = result.cuts
        self.assertEqual([c.length for c in cuts], [100, 100, 100])
        gaps = [cuts[0].start - 25] + [b.start - a.end for a, b in
                                       zip(cuts, cuts[1:])] + \
               [1025 - cuts[-1].end]
        self.assertLessEqual(max(gaps) - min(gaps), 1)
        self.assertFalse(result.used_motion)
        self.assertTrue(any("evenly spaced" in m.text
                            for m in result.messages))

    def test_clip_missing_from_motion_is_evenly_spaced_and_named(self):
        samples = [(t / 2, 0.5) for t in range(0, 100)]
        result = planning.plan_automatic(
            [clip("a", 1250), clip("b", 1250)], count=2, max_seconds=10,
            handle=25, motion={"a": samples})
        self.assertTrue(any("b.MP4" in m.text and "evenly spaced" in m.text
                            for m in result.messages))

    def test_short_clips_give_shorter_cuts_and_say_so(self):
        result = planning.plan_automatic([clip("a", 400)], count=7,
                                         max_seconds=58, handle=25)
        self.assertEqual(len(result.cuts), 7)
        self.assertEqual({c.length for c in result.cuts}, {50})
        self.assertTrue(any("shorter" in m.text for m in result.messages))

    def test_fewer_cuts_when_even_minimum_does_not_fit(self):
        result = planning.plan_automatic([clip("a", 125)], count=7,
                                         max_seconds=58, handle=25)
        self.assertEqual(len(result.cuts), 3)
        self.assertEqual({c.length for c in result.cuts}, {25})
        self.assertTrue(any("Only 3 cuts fit" in m.text
                            for m in result.messages))

    def test_never_more_cuts_than_asked_or_longer_than_the_limit(self):
        # Asked for 7 cuts in 5 s: each would be under the 1 s minimum.
        result = planning.plan_automatic([clip("a", 1200)], count=7,
                                         max_seconds=5, handle=25)
        self.assertLessEqual(len(result.cuts), 7)
        self.assertLessEqual(total_seconds(result.cuts), 5)
        self.assertEqual(len(result.cuts), 5)
        self.assertTrue(any(m.level == "warning" and
                            "Only 5 cuts fit" in m.text
                            for m in result.messages))

    def test_target_outside_one_second_to_one_hour_is_refused(self):
        for bad in (0, 3601):
            with self.assertRaises(ValueError) as caught:
                planning.plan_automatic([clip("a", 5000)], count=7,
                                        max_seconds=bad, handle=25)
            self.assertEqual(str(caught.exception),
                             "The length must be 1 to 3600 seconds.")

    def test_a_ninety_second_plan_stays_within_ninety(self):
        result = planning.plan_automatic([clip("a", 6000), clip("b", 6000)],
                                         count=7, max_seconds=90, handle=25)
        self.assertTrue(result.cuts)
        self.assertLessEqual(total_seconds(result.cuts), 90)

    def test_mixed_frame_rates_stay_within_limit(self):
        result = planning.plan_automatic([clip("a", 3000, 25.0),
                                          clip("b", 6000, 50.0)],
                                         count=6, max_seconds=30, handle=25)
        self.assertEqual(len(result.cuts), 6)
        self.assertLessEqual(total_seconds(result.cuts), 30)

    def test_fewer_cuts_than_clips(self):
        result = planning.plan_automatic([clip("a", 1000), clip("b", 3000),
                                          clip("c", 1000)],
                                         count=2, max_seconds=10, handle=25)
        self.assertEqual(len(result.cuts), 2)

    def test_every_clip_gets_a_cut_when_there_are_enough(self):
        result = planning.plan_automatic([clip("a", 600), clip("b", 6000)],
                                         count=4, max_seconds=20, handle=25)
        self.assertEqual({c.clip_uid for c in result.cuts}, {"a", "b"})


class MarkedTests(unittest.TestCase):
    def test_duration_markers_are_parts_in_time_order(self):
        a = clip("a", 2000)
        marks = {"a": planning.ClipMarks(
            markers={900: {"duration": 100, "color": "Blue"},
                     300.0: {"duration": 50},
                     500: {"duration": 1}},
            in_out={"video": {"in": 10, "out": 1500}})}
        result = planning.plan_marked([a], marks)
        self.assertEqual([(c.start, c.end) for c in result.cuts],
                         [(300, 350), (900, 1000)])

    def test_in_out_used_when_no_duration_marker(self):
        result = planning.plan_marked(
            [clip("a", 2000)],
            {"a": planning.ClipMarks(
                markers={40: {"duration": 1}},
                in_out={"video": {"in": 100, "out": 299}})})
        self.assertEqual([(c.start, c.end) for c in result.cuts],
                         [(100, 300)])

    def test_audio_marks_used_when_no_video_marks(self):
        result = planning.plan_marked(
            [clip("a", 2000)],
            {"a": planning.ClipMarks(
                markers={}, in_out={"audio": {"in": 50, "out": 149}})})
        self.assertEqual([(c.start, c.end) for c in result.cuts],
                         [(50, 150)])

    def test_only_in_mark_runs_to_clip_end(self):
        result = planning.plan_marked(
            [clip("a", 2000)],
            {"a": planning.ClipMarks(markers={},
                                     in_out={"video": {"in": 1500}})})
        self.assertEqual([(c.start, c.end) for c in result.cuts],
                         [(1500, 2000)])

    def test_unmarked_clip_named_and_left_out(self):
        result = planning.plan_marked(
            [clip("a", 2000), clip("b", 2000)],
            {"a": planning.ClipMarks(markers={}, in_out={}),
             "b": planning.ClipMarks(markers={100: {"duration": 60}},
                                     in_out={})})
        self.assertEqual([c.clip_uid for c in result.cuts], ["b"])
        self.assertTrue(any(m.level == "warning" and "a.MP4" in m.text and
                            "nothing marked" in m.text
                            for m in result.messages))

    def test_clip_order_then_time(self):
        result = planning.plan_marked(
            [clip("b", 2000), clip("a", 2000)],
            {"a": planning.ClipMarks(markers={100: {"duration": 60}},
                                     in_out={}),
             "b": planning.ClipMarks(markers={900: {"duration": 60},
                                              200: {"duration": 60}},
                                     in_out={})})
        self.assertEqual([(c.clip_uid, c.start) for c in result.cuts],
                         [("b", 200), ("b", 900), ("a", 100)])

    def test_marks_are_not_trimmed_for_handles(self):
        # A part too close to the clip edge is kept as marked and
        # flagged later, never shortened here.
        result = planning.plan_marked(
            [clip("a", 2000)],
            {"a": planning.ClipMarks(markers={0: {"duration": 100}},
                                     in_out={})})
        self.assertEqual((result.cuts[0].start, result.cuts[0].end), (0, 100))

    def test_part_past_clip_end_is_held_to_the_end_with_warning(self):
        result = planning.plan_marked(
            [clip("a", 1000)],
            {"a": planning.ClipMarks(markers={950: {"duration": 100}},
                                     in_out={})})
        self.assertEqual((result.cuts[0].start, result.cuts[0].end),
                         (950, 1000))
        self.assertTrue(any(m.level == "warning" for m in result.messages))

    def test_marks_from_api_are_read(self):
        marks = planning.ClipMarks.from_api(
            {"100.0": {"duration": 30}}, {"video": {"in": 1, "out": 2}})
        self.assertEqual(marks.markers, {100: {"duration": 30}})
        self.assertEqual(planning.ClipMarks.from_api(None, None).markers, {})


if __name__ == "__main__":
    unittest.main()
