"""Talking-head tools on the fake Resolve."""

import os
import unittest

from drs_companion.adapter.resolve_adapter import AdapterError
from tests.fake_world import (calls_named, clip_props, make_adapter,
                              make_world)
from tests.helpers import TempDir


# The still render's preset, as the person would choose it.
STILL = {"render_photo": True, "preset": "Sample Still"}


class TalkingCase(unittest.TestCase):
    def setUp(self):
        self.resolve, self.project, self.clips = make_world(extra_clips=[
            clip_props("Interview.mp4", 250, kind="Video + Audio",
                       res="1920x1080"),
            clip_props("Screen.mp4", 500, kind="Video + Audio",
                       res="1920x1080")])
        self.interview, self.screen = self.clips[2], self.clips[3]
        self.adapter, self.log = make_adapter(self.resolve)
        self.facts = {f.name: f for f in self.adapter.list_clips()}

    def tearDown(self):
        self.assertEqual(self.resolve.refusals, [])


class RemovedToolsTests(TalkingCase):
    def test_line_up_and_sound_page_are_gone(self):
        for name in ("build_voice_timeline", "line_up", "_silence_overlay",
                     "open_sound_page",
                     "transcribe", "build_dead_air"):
            self.assertFalse(hasattr(self.adapter, name), name)


class PhotoTests(TalkingCase):
    def setUp(self):
        super().setUp()
        self.project.media_pool.CreateEmptyTimeline("Timeline 1")
        self.project.media_pool.AppendToTimeline(
            [{"mediaPoolItem": self.interview}])

    def test_grab_still(self):
        self.adapter.grab_still()
        self.assertTrue(calls_named(self.resolve, "Timeline", "GrabStill"))

    def test_grab_still_without_a_timeline(self):
        self.project.current_timeline = None
        with self.assertRaises(AdapterError):
            self.adapter.grab_still()

    def test_export_photo_never_overwrites(self):
        with TempDir() as out:
            first = self.adapter.export_photo(out)
            second = self.adapter.export_photo(out)
            self.assertNotEqual(first.path, second.path)
            self.assertTrue(os.path.isfile(first.path))
            self.assertTrue(os.path.isfile(second.path))
        self.assertIsNone(first.job_id)

    def test_export_photo_and_render_with_photo_preset(self):
        with TempDir() as out:
            result = self.adapter.export_photo(out, **STILL)
        self.assertEqual(self.project.loaded_preset, "Sample Still")
        sends = [c[2][0] for c in calls_named(self.resolve, "Project",
                                              "SetRenderSettings")]
        job = [s for s in sends if "MarkIn" in s][0]
        self.assertEqual((job["MarkIn"], job["MarkOut"]), (90000, 90000))
        self.assertFalse(job["SelectAllFrames"])
        # Afterwards the project's range is all frames again.
        self.assertEqual(sends[-1], {"SelectAllFrames": True})
        self.assertEqual(self.resolve.started_jobs, [[result.job_id]])

    def test_photo_render_never_changes_the_persons_timeline(self):
        # The render range goes on the app's own copy.
        timeline = [t for t in self.project.timelines
                    if t.name == "Timeline 1"][0]
        timeline.mark_in_out = {"video": {"in": 5, "out": 200}}
        items = [(i.uid, i.source_start, i.source_end)
                 for i in timeline.all_items()]
        with TempDir() as out:
            result = self.adapter.export_photo(out, **STILL)
        self.assertEqual(timeline.mark_in_out, {"video": {"in": 5,
                                                          "out": 200}})
        self.assertEqual([(i.uid, i.source_start, i.source_end)
                          for i in timeline.all_items()], items)
        copies = [t for t in self.project.timelines
                  if t.name.startswith("DRS Photo Copy")]
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0].mark_in_out["video"],
                         {"in": 90000, "out": 90000})
        self.assertIs(self.project.current_timeline, timeline)
        self.assertEqual(self.resolve.started_jobs, [[result.job_id]])
        self.assertTrue(any(copies[0].name in t and "added" in t
                            for t in self.log.texts()))

    def test_no_switch_back_means_no_render_and_a_clear_message(self):
        # Recheck: left on the copy with only a warning.
        timeline = [t for t in self.project.timelines
                    if t.name == "Timeline 1"][0]

        def refuse_the_persons(fake, **bound):
            wanted = bound["timeline"]
            if wanted.GetUniqueId() == timeline.GetUniqueId():
                return False
            fake.current_timeline = wanted
            return True
        self.resolve.failures["Project.SetCurrentTimeline"] = \
            refuse_the_persons
        with TempDir() as out:
            with self.assertRaises(AdapterError) as caught:
                self.adapter.export_photo(out, **STILL)
        self.assertEqual(self.resolve.started_jobs, [])
        text = str(caught.exception)
        self.assertIn("Timeline 1", text)
        self.assertIn("DRS Photo Copy", text)
        self.assertIn("not rendered", text)

    def test_no_photo_copy_means_no_render_and_no_change(self):
        timeline = [t for t in self.project.timelines
                    if t.name == "Timeline 1"][0]
        self.resolve.failures["Timeline.DuplicateTimeline"] = None
        with TempDir() as out:
            with self.assertRaises(AdapterError):
                self.adapter.export_photo(out, **STILL)
        self.assertEqual(timeline.mark_in_out, {})
        self.assertEqual(self.resolve.started_jobs, [])

    def test_still_that_is_not_written_is_failure(self):
        self.resolve.failures["Project.ExportCurrentFrameAsStill"] = True
        with TempDir() as out:
            with self.assertRaises(AdapterError):
                self.adapter.export_photo(out)


if __name__ == "__main__":
    unittest.main()
