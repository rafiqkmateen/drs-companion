"""Cut list checks when a clip's frame rate differs from the timeline's.

Units (from the .pyi and Example 7): cuts and handles are counted in source
frames of their own clip; a transition's length is counted in timeline
frames. A centred transition of ``d`` timeline frames needs ``ceil(d / 2)``
timeline frames of unused source on each side, which is that many seconds
of the clip, converted at the clip's own rate.
"""

import unittest

from drs_companion.logic import cutlist as cl
from drs_companion.logic.transitions import BUILT_INS

CROSS = BUILT_INS[0]
WORKING = set(BUILT_INS)


def cut(name, start, end, fps, frames=3000):
    return cl.Cut(clip_uid=name, clip_name=name + ".MP4", start=start,
                  end=end, fps=fps, clip_frames=frames)


def limits(timeline_fps, handle=10):
    return cl.Limits(max_seconds=58, handle=handle, trans_min=10,
                     trans_max=20, timeline_fps=timeline_fps)


class ConversionTests(unittest.TestCase):
    def test_source_frames_for_timeline_frames(self):
        # 10 timeline frames at 25 fps are 0.4 s: 20 frames of a 50 fps clip.
        self.assertEqual(cl.source_frames_for(10, 50, 25), 20)
        self.assertEqual(cl.source_frames_for(10, 25, 50), 5)
        self.assertEqual(cl.source_frames_for(10, 25, 25), 10)
        self.assertEqual(cl.source_frames_for(10, 25, None), 10)
        # Rounded up: never fewer source frames than the transition uses.
        self.assertEqual(cl.source_frames_for(5, 25, 50), 3)

    def test_timeline_length_of_a_cut(self):
        self.assertEqual(cl.timeline_length(cut("a", 0, 200, 50), 25), 100)
        self.assertEqual(cl.timeline_length(cut("a", 0, 200, 25), 50), 400)
        self.assertEqual(cl.timeline_length(cut("a", 0, 200, 25), None), 200)


class MixedRateLimitTests(unittest.TestCase):
    def test_fast_clip_on_slow_timeline_needs_more_source_frames(self):
        # 20-frame transition on a 25 fps timeline uses 10 timeline frames
        # each side: 20 source frames of the 50 fps clip, which has 15.
        lst = cl.CutList([cut("a", 2700, 2985, 50), cut("b", 100, 300, 25)],
                         [cl.Join(CROSS, 20)])
        texts = [p.text for p in cl.problems(lst, limits(25), WORKING)]
        self.assertTrue(any("Transition 1" in t and "20" in t and
                            "15 after cut 1" in t for t in texts), texts)

    def test_same_spare_frames_are_enough_at_equal_rates(self):
        lst = cl.CutList([cut("a", 2700, 2985, 25), cut("b", 100, 300, 25)],
                         [cl.Join(CROSS, 20)])
        self.assertEqual(cl.problems(lst, limits(25), WORKING), [])

    def test_slow_clip_on_fast_timeline_needs_fewer(self):
        # 20 timeline frames at 50 fps: 10 each side = 5 frames at 25 fps.
        lst = cl.CutList([cut("a", 2700, 2994, 25), cut("b", 100, 300, 50)],
                         [cl.Join(CROSS, 20)])
        self.assertEqual(cl.problems(lst, limits(50, handle=5), WORKING), [])

    def test_cut_too_short_counted_on_the_timeline(self):
        # 30 frames of a 50 fps clip last 15 frames on a 25 fps timeline,
        # shorter than the 10 + 10 frames its two transitions use there.
        lst = cl.CutList([cut("a", 100, 400, 25), cut("b", 100, 130, 50),
                          cut("c", 100, 400, 25)],
                         [cl.Join(CROSS, 20), cl.Join(CROSS, 20)])
        texts = [p.text for p in cl.problems(lst, limits(25), WORKING)]
        self.assertTrue(any("Cut 2" in t and "too short" in t
                            for t in texts), texts)

    def test_gap_spare_in_timeline_frames(self):
        lst = cl.CutList([cut("a", 100, 2960, 50), cut("b", 30, 300, 25)])
        # After cut 1: 40 source frames at 50 fps = 20 timeline frames at
        # 25 fps; before cut 2: 30 frames at 25 fps = 30. The tighter is 20.
        self.assertEqual(cl.gap_spare_timeline_frames(lst, 25), [20])
        self.assertEqual(cl.gap_spare_timeline_frames(lst, None), [30])


if __name__ == "__main__":
    unittest.main()
