"""Tests for frame and timecode arithmetic."""

import unittest
from fractions import Fraction

from drs_companion.logic import timecode as tc


class FrameRateTests(unittest.TestCase):
    def test_parse_fps_accepts_numbers_and_strings(self):
        self.assertEqual(tc.parse_fps(25), 25.0)
        self.assertEqual(tc.parse_fps("23.976"), 23.976)
        self.assertEqual(tc.parse_fps("29.97 DF"), 29.97)
        self.assertIsNone(tc.parse_fps(""))
        self.assertIsNone(tc.parse_fps("abc"))
        self.assertIsNone(tc.parse_fps(0))

    def test_fractional_rates_are_exact(self):
        self.assertEqual(tc.fps_fraction(23.976), Fraction(24000, 1001))
        self.assertEqual(tc.fps_fraction(29.97), Fraction(30000, 1001))
        self.assertEqual(tc.fps_fraction(59.94), Fraction(60000, 1001))
        self.assertEqual(tc.fps_fraction(25.0), Fraction(25))
        self.assertEqual(tc.fps_fraction(50), Fraction(50))

    def test_frames_in_seconds_floor(self):
        # 58 s at 25 fps is exactly 1450 frames.
        self.assertEqual(tc.frames_in(58, 25), 1450)
        # 58 s at 23.976 fps: floor(58 * 24000 / 1001) = 1390.
        self.assertEqual(tc.frames_in(58, 23.976), 1390)
        self.assertLessEqual(Fraction(1390) / tc.fps_fraction(23.976), 58)

    def test_seconds_of_frames(self):
        self.assertEqual(tc.seconds(1449, 25), Fraction(1449, 25))


class TimecodeTests(unittest.TestCase):
    def test_non_drop_round_trip(self):
        self.assertEqual(tc.timecode_to_frames("01:00:00:00", 25), 90000)
        self.assertEqual(tc.timecode_to_frames("00:00:02:05", 25), 55)
        self.assertEqual(tc.frames_to_timecode(55, 25), "00:00:02:05")

    def test_drop_frame(self):
        # 00:01:00;02 is frame 1800 in 29.97 drop frame.
        self.assertEqual(tc.timecode_to_frames("00:01:00;02", 29.97), 1800)
        self.assertEqual(tc.frames_to_timecode(1800, 29.97, drop_frame=True),
                         "00:01:00;02")
        self.assertEqual(tc.timecode_to_frames("00:10:00;00", 29.97), 17982)

    def test_bad_timecode_raises(self):
        with self.assertRaises(ValueError):
            tc.timecode_to_frames("1:2", 25)
        with self.assertRaises(ValueError):
            tc.timecode_to_frames("00:00:00:30", 25)


class LabelTests(unittest.TestCase):
    def test_position_label(self):
        self.assertEqual(tc.position_label(75, 25), "00:03.0")
        self.assertEqual(tc.position_label(480, 25), "00:19.2")
        self.assertEqual(tc.position_label(25 * 75, 25), "01:15.0")

    def test_length_label(self):
        self.assertEqual(tc.length_label(210, 25), "8.4 s")

    def test_span_label_agrees_with_the_shown_positions(self):
        # 0 to 350 frames at 24 fps shows 00:00.0 to 00:14.5.
        self.assertEqual(tc.position_label(350, 24), "00:14.5")
        self.assertEqual(tc.span_label(0, 350, 24), "14.5 s")
        self.assertEqual(tc.span_label(75, 285, 25), "8.4 s")
        self.assertEqual(tc.span_label(37, 94, 24), "2.4 s")

    def test_duration_label(self):
        self.assertEqual(tc.duration_label(1200, 25), "00:48")
        self.assertEqual(tc.duration_label(1800, 25), "01:12")
        self.assertEqual(tc.duration_label(25 * 3723, 25), "1:02:03")

    def test_seconds_text(self):
        self.assertEqual(tc.seconds_text(Fraction(1449, 25)), "57.96")
        self.assertEqual(tc.seconds_text(58), "58")


if __name__ == "__main__":
    unittest.main()
