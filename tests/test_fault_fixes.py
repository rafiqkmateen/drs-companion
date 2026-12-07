"""Faults 5d-5h: title and finishing faults, previews, web stalls."""

import datetime
import threading
import unittest

from drs_companion import startup
from drs_companion.__main__ import build_web
from drs_companion.adapter.photos import PhotoWork
from drs_companion.logic import finishing as fl
from tests.fake_world import (calls_named, fake_previews, make_adapter,
                              make_world)
from tests.helpers import TempDir, choose_demo
from tests.test_finishing import FinishCase

NOW = datetime.datetime(2026, 11, 29, 20, 30, 15)


# ----- 5d, 5e, 5f: title and finishing ---------------------------------------

class TitleFaultTests(FinishCase):
    def test_title_refused_when_the_cards_playhead_reads_elsewhere(self):
        self.resolve.failures["Timeline.GetCurrentTimecode"] = "01:00:10:00"
        result = self.run_finish(title="Coast")
        self.assertEqual(self.outcome(result, "title"), fl.FAILED)
        self.assertIn("playhead", result.step("title").detail)
        self.assertEqual(calls_named(self.resolve, "Timeline",
                                     "InsertFusionTitleIntoTimeline"), [])

    def test_unreadable_playhead_keeps_the_live_checked_path(self):
        for value in ("", None, "not a timecode"):
            with self.subTest(value=value):
                self.setUp()
                self.resolve.failures["Timeline.GetCurrentTimecode"] = value
                result = self.run_finish(title="Coast")
                self.assertEqual(self.outcome(result, "title"), fl.DONE)

    def test_retry_after_a_failed_lay_adds_no_second_empty_track(self):
        self.resolve.failures["MediaPool.AppendToTimeline"] = []
        first = self.run_finish(title="Coast")
        self.assertEqual(self.outcome(first, "title"), fl.FAILED)
        self.assertEqual(self.timeline.GetTrackCount("video"), 2)
        del self.resolve.failures["MediaPool.AppendToTimeline"]
        again = self.run_finish(title="Coast")
        self.assertEqual(self.outcome(again, "title"), fl.DONE,
                         again.step("title").detail)
        self.assertEqual(self.timeline.GetTrackCount("video"), 2)
        self.assertEqual(len(self.timeline.tracks["video"][1]), 1)

    def test_any_error_in_one_step_leaves_the_others_running(self):
        def boom(fake):
            raise RuntimeError("bridge hiccup")
        self.resolve.failures["TimelineItem.Stabilize"] = boom
        result = self.run_finish(steady=True, auto_color=True)
        self.assertEqual(self.outcome(result, "steady"), fl.FAILED)
        # Plain words; the raw error goes to the log file only.
        self.assertNotIn("bridge hiccup", result.step("steady").detail)
        self.assertIn("DRS_Companion.log", result.step("steady").detail)
        self.assertNotEqual(self.outcome(result, "auto_color"), fl.FAILED)


# ----- 0.4.6: photo pictures come from the files, never from DRS ------------

@fake_previews
class PhotoPicturesNeverAskDrsTests(unittest.TestCase):
    def test_no_picture_call_goes_to_drs(self):
        resolve, project, _ = make_world()
        resolve.import_any_photo = True
        adapter, _ = make_adapter(resolve)
        work = PhotoWork(now=lambda: NOW)
        adapter.photo_job(work.import_photos,
                          ["X:\\P\\A.JPG", "X:\\P\\B.JPG", "X:\\P\\C.JPG"])
        self.assertEqual(len(adapter.photo_job(work.thumbnails)), 3)
        self.assertEqual(len(calls_named(resolve, "PhotoAlbumItem",
                                         "ExportFrame")), 0)
        self.assertEqual(len(calls_named(resolve, "MediaPoolItem",
                                         "ExportFrame")), 0)


# ----- 5h: behind the screens ------------------------------------------------

class WebStallTests(unittest.TestCase):
    PHOTOS = ["X:\\Shots\\SHOT_0201.JPG", "X:\\Shots\\SHOT_0202.JPG"]

    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.places = startup.Places.sandbox(self.root)
        self.c = build_web(self.places, demo=True, start_worker=False)
        self.addCleanup(self.c.shutdown)
        self.addCleanup(self.c.wait_idle)
        self.c.first_start = False
        choose_demo(self.c)
        self.c.begin()
        self.assertTrue(self.c.wait_idle())

    def test_quick_second_photo_click_is_not_refused(self):
        ok, error = self.c.action("photo_import", {"paths": self.PHOTOS})
        self.assertTrue(ok, error)
        ok, error = self.c.action("photo_tick_all", {})
        self.assertTrue(ok, error)

    def test_pickers_run_without_holding_the_page_lock(self):
        free = []

        def pick(start=None):
            got = []

            def try_lock():
                got.append(self.c.lock.acquire(timeout=2))
                if got[-1]:
                    self.c.lock.release()
            other = threading.Thread(target=try_lock)
            other.start()
            other.join(5)
            free.append(bool(got and got[0]))
            return None
        self.c.pick_folder = pick
        self.assertEqual(self.c.action("import_folder", {}), (True, None))
        self.assertEqual(self.c.action("browse_export_folder", {}),
                         (True, None))
        self.assertEqual(free, [True, True])

    def test_render_asked_with_finishing_but_none_ran_is_not_done(self):
        if not self.c.finishing_available():
            self.skipTest("finishing module absent")
        state = self.c.state()
        for clip in state["clips"][:2]:
            self.c.action("set_clip", {"id": clip["id"], "picked": True})
        self.c.action("plan_cuts", {})
        self.assertTrue(self.c.wait_idle())
        self.c.action("set_finishing", {"key": "steady", "value": True})
        ok, error = self.c.action("build", {"render": True})
        self.assertTrue(ok, error)
        self.c.wait_idle(30)
        result = self.c.state()["result"]
        # Now the finished timeline is rendered; with no
        # export folder chosen the render is refused and says why.
        self.assertEqual(result["kind"], "stopped", result)
        self.assertIn("No export folder", result["text"])


if __name__ == "__main__":
    unittest.main()
