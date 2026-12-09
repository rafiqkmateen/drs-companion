"""Tests for clip facts and Auto-Pick ranking."""

import unittest

from drs_companion.logic import clips


def props(name, res="5120x2880", fps=25.0, codec="H.265", depth="10",
          frames="1200", path=None, kind="Video + Audio", gamma=""):
    return {
        "Clip Name": name, "File Name": name, "Resolution": res, "FPS": fps,
        "Video Codec": codec, "Bit Depth": depth, "Frames": frames,
        "File Path": path or ("X:\\clips\\" + name), "Type": kind,
        "Input Gamma": gamma, "Input Color Space": "",
    }


class FactsTests(unittest.TestCase):
    def test_parse_properties(self):
        f = clips.facts_from_properties("id1", props("SHOT_0041.MP4"),
                                        file_size=150_000_000)
        self.assertEqual((f.width, f.height), (5120, 2880))
        self.assertEqual(f.fps, 25.0)
        self.assertEqual(f.frames, 1200)
        self.assertEqual(f.bit_depth, 10)
        self.assertTrue(f.is_video)
        # 150 MB over 48 s = 25 Mbit/s.
        self.assertAlmostEqual(f.data_rate, 25_000_000)

    def test_frames_from_duration_when_missing(self):
        p = props("a.mp4", frames="")
        p["Duration"] = "00:00:10:00"
        f = clips.facts_from_properties("id", p)
        self.assertEqual(f.frames, 250)

    def test_resolution_with_spaces_and_bad_values(self):
        f = clips.facts_from_properties("id", props("a", res="3840 x 2160"))
        self.assertEqual((f.width, f.height), (3840, 2160))
        f = clips.facts_from_properties("id", props("a", res="", fps="x"))
        self.assertEqual((f.width, f.height), (0, 0))
        self.assertIsNone(f.fps)

    def test_audio_only_and_stills_are_not_video(self):
        f = clips.facts_from_properties("id", props("a.wav", res="", codec="",
                                                    kind="Audio"))
        self.assertFalse(f.is_video)
        f = clips.facts_from_properties("id", props("p.jpg", kind="Still",
                                                    frames="1"))
        self.assertFalse(f.is_video)

    def test_log_detection(self):
        f = clips.facts_from_properties("id", props("a", depth="8",
                                                    gamma="Maker Log"))
        self.assertTrue(f.is_log)
        self.assertTrue(f.ten_bit_or_log)
        f = clips.facts_from_properties("id", props("a", depth="8"))
        self.assertFalse(f.ten_bit_or_log)

    def test_clip_row_text(self):
        f = clips.facts_from_properties("id", props("SHOT_0041.MP4"))
        row = clips.clip_row(f)
        self.assertEqual(row, {"name": "SHOT_0041.MP4", "size": "5120 × 2880",
                               "fps": "25", "format": "H.265 10-bit",
                               "length": "00:48"})
        f = clips.facts_from_properties("id", props("b", fps=23.976, depth=""))
        self.assertEqual(clips.clip_row(f)["fps"], "23.976")
        self.assertEqual(clips.clip_row(f)["format"], "H.265")

    def test_timeline_settings_match_source(self):
        f = clips.facts_from_properties("id", props("a", fps=29.97))
        self.assertEqual(clips.timeline_settings_for(f), {
            "useCustomSettings": "1",
            "timelineResolutionWidth": "5120",
            "timelineResolutionHeight": "2880",
            "timelineFrameRate": "29.97",
        })
        f = clips.facts_from_properties("id", props("a", fps=25.0))
        self.assertEqual(
            clips.timeline_settings_for(f)["timelineFrameRate"], "25")


class RankingTests(unittest.TestCase):
    def make(self, uid, size=100_000_000, **kw):
        return clips.facts_from_properties(uid, props(uid, **kw),
                                           file_size=size)

    def test_resolution_first(self):
        big = self.make("big", res="5120x2880", size=10)
        small = self.make("small", res="3840x2160", size=10**10)
        self.assertEqual([c.uid for c in clips.rank_clips([small, big], 25)],
                         ["big", "small"])

    def test_data_rate_does_not_rank_then_ten_bit_then_duration(self):
        # The data rate is left out; a much higher rate does not
        # beat 10-bit, nor a longer usable length.
        a = self.make("a", size=10**12, depth="8")
        b = self.make("b", size=1, depth="10")
        self.assertEqual(clips.rank_clips([a, b], 25)[0].uid, "b")
        short = self.make("short", size=10**12, frames="1000")
        long = self.make("long", size=1, frames="2000")
        self.assertEqual(clips.rank_clips([short, long], 25)[0].uid, "long")
        c = self.make("c", size=100, depth="8")
        d = self.make("d", size=100, depth="10")
        self.assertEqual(clips.rank_clips([c, d], 25)[0].uid, "d")
        e = self.make("e", size=None, frames="1000")
        g = self.make("g", size=None, frames="2000")
        self.assertEqual(clips.rank_clips([e, g], 25)[0].uid, "g")

    def test_too_short_for_handles_ranks_last(self):
        short = self.make("short", frames="60", size=10**12)
        ok = self.make("ok", res="1920x1080", size=1)
        self.assertEqual(clips.rank_clips([short, ok], 25)[0].uid, "ok")

    def test_auto_pick_top_two_video_only(self):
        items = [self.make("a", res="1920x1080"), self.make("b"),
                 self.make("c", res="3840x2160"),
                 clips.facts_from_properties("w", props("w", res="", codec="",
                                                        kind="Audio"))]
        self.assertEqual(clips.auto_pick(items, 25), ["b", "c"])
        self.assertEqual(clips.auto_pick(items[:1], 25), ["a"])


if __name__ == "__main__":
    unittest.main()
