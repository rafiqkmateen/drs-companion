"""Tests for motion measurement through ffmpeg."""

import io
import os
import subprocess
import threading
import unittest

from drs_companion.logic import motion
from tests.helpers import TempDir, find_ffmpeg_for_tests

SAMPLE_OUTPUT = """frame:0    pts:0       pts_time:0
lavfi.scene_score=0.000000
frame:1    pts:1       pts_time:0.5
lavfi.scene_score=0.125000
frame:2    pts:2       pts_time:1
lavfi.scene_score=0.731000
garbage line
"""


class ParseTests(unittest.TestCase):
    def test_parse_scene_scores(self):
        self.assertEqual(motion.parse_scene_scores(SAMPLE_OUTPUT),
                         [(0.0, 0.0), (0.5, 0.125), (1.0, 0.731)])

    def test_parse_empty(self):
        self.assertEqual(motion.parse_scene_scores(""), [])


class FakeProcess:
    """Stands in for subprocess.Popen: given output, optional hang."""

    def __init__(self, out="", err="", code=0, hang=None):
        self._out, self._err, self._code, self._hang = out, err, code, hang
        self.returncode = None
        self.killed = False
        self.stdout = self._lines()
        self.stderr = io.StringIO(err)

    def _lines(self):
        for line in io.StringIO(self._out):
            yield line
        if self._hang is not None:
            self._hang.wait(5)  # until killed

    def __call__(self, cmd, **kwargs):
        self.cmd, self.kwargs = cmd, kwargs
        return self

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if self.returncode is None:
            self.returncode = -9 if self.killed else self._code
        return self.returncode

    def kill(self):
        self.killed = True
        if self._hang is not None:
            self._hang.set()


class MeasureTests(unittest.TestCase):
    def test_no_ffmpeg_means_no_samples_and_a_message(self):
        result = motion.measure_motion("X:\\a.mp4", None)
        self.assertIsNone(result.samples)
        self.assertIn("FFmpeg", result.message)

    def test_output_is_parsed(self):
        fake = FakeProcess(SAMPLE_OUTPUT)
        result = motion.measure_motion("X:\\clip one.mp4", "ffmpeg.exe",
                                       popen=fake)
        self.assertEqual(len(result.samples), 3)
        self.assertEqual(fake.cmd[0], "ffmpeg.exe")
        self.assertIn("X:\\clip one.mp4", fake.cmd)
        self.assertFalse(fake.kwargs.get("shell", False))
        self.assertIn("direct=1", " ".join(fake.cmd))

    def test_progress_hears_each_sample_time(self):
        heard = []
        motion.measure_motion("X:\\a.mp4", "ffmpeg.exe",
                              popen=FakeProcess(SAMPLE_OUTPUT),
                              progress=heard.append)
        self.assertEqual(heard, [0.0, 0.5, 1.0])

    def test_failure_exit_gives_no_samples(self):
        result = motion.measure_motion(
            "X:\\a.mp4", "ffmpeg.exe",
            popen=FakeProcess("", "No such file", code=1))
        self.assertIsNone(result.samples)
        self.assertIn("a.mp4", result.message)
        self.assertIn("No such file", result.message)

    def test_start_error_gives_no_samples(self):
        def popen(cmd, **kwargs):
            raise OSError("cannot start")
        result = motion.measure_motion("X:\\a.mp4", "ffmpeg.exe",
                                       popen=popen)
        self.assertIsNone(result.samples)

    def test_missing_source_file_path(self):
        result = motion.measure_motion("", "ffmpeg.exe",
                                       popen=FakeProcess())
        self.assertIsNone(result.samples)

    def test_both_pipes_are_closed_afterwards(self):
        fake = FakeProcess(SAMPLE_OUTPUT)
        fake.stdout = io.StringIO(SAMPLE_OUTPUT)
        motion.measure_motion("X:\\a.mp4", "ffmpeg.exe", popen=fake)
        self.assertTrue(fake.stdout.closed)
        self.assertTrue(fake.stderr.closed)

    def test_too_long_is_killed(self):
        fake = FakeProcess("frame:0 pts:0 pts_time:0\n",
                           hang=threading.Event())
        result = motion.measure_motion("X:\\a.mp4", "ffmpeg.exe",
                                       popen=fake, timeout=0.05)
        self.assertTrue(fake.killed)
        self.assertIsNone(result.samples)
        self.assertIn("longer than", result.message)

    def test_a_failing_progress_does_not_stop_it(self):
        def progress(seconds):
            raise RuntimeError("screen gone")
        result = motion.measure_motion("X:\\a.mp4", "ffmpeg.exe",
                                       popen=FakeProcess(SAMPLE_OUTPUT),
                                       progress=progress)
        self.assertEqual(len(result.samples), 3)

    def test_limit_grows_with_length_never_under_600(self):
        self.assertEqual(motion.time_limit(None), 600)
        self.assertEqual(motion.time_limit(0), 600)
        self.assertEqual(motion.time_limit(float("nan")), 600)
        self.assertEqual(motion.time_limit(100), 600)
        self.assertEqual(motion.time_limit(200), 600)
        self.assertEqual(motion.time_limit(400), 1200)

    def test_default_limit_follows_the_duration(self):
        seen = []
        real = motion.threading.Timer

        def timer(seconds, action):
            seen.append(seconds)
            return real(seconds, action)
        motion.threading.Timer = timer
        try:
            motion.measure_motion("X:\\a.mp4", "ffmpeg.exe",
                                  popen=FakeProcess(SAMPLE_OUTPUT),
                                  duration=1000)
        finally:
            motion.threading.Timer = real
        self.assertEqual(seen, [3000])


@unittest.skipUnless(find_ffmpeg_for_tests(), "ffmpeg not available")
class RealFfmpegTests(unittest.TestCase):
    def test_moving_half_scores_higher_than_still_half(self):
        ffmpeg = find_ffmpeg_for_tests()
        with TempDir() as root:
            clip = os.path.join(root, "test clip.mp4")
            # Two seconds of a still grey picture, then two seconds of a
            # moving test pattern.
            subprocess.run(
                [ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                 "-f", "lavfi", "-i", "color=c=gray:s=160x90:r=25:d=2",
                 "-f", "lavfi", "-i", "testsrc2=s=160x90:r=25:d=2",
                 "-filter_complex", "[0:v][1:v]concat=n=2:v=1[v]",
                 "-map", "[v]", "-pix_fmt", "yuv420p", clip],
                check=True, capture_output=True, timeout=120)
            heard = []
            result = motion.measure_motion(clip, ffmpeg,
                                           progress=heard.append)
            self.assertIsNotNone(result.samples, result.message)
            self.assertEqual(heard, [t for t, _ in result.samples])
            still = [s for t, s in result.samples if t < 1.8]
            moving = [s for t, s in result.samples if t > 2.2]
            self.assertTrue(still and moving)
            self.assertGreater(sum(moving) / len(moving),
                               sum(still) / len(still))


if __name__ == "__main__":
    unittest.main()
