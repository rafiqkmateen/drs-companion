"""Seven fixes for photo export, progress reads and screens (fake DRS only).

First: every failure after the color file was put on photos names them.
Second: one failed progress read does not lock the app until a restart.
Then: Plan cuts after a hand edit can be confirmed from the new screens;
Build and render with a Finishing switch on renders; the still-photo tick
box names the preset the render uses; a late export failure is shown; a
connect while a photo album is current does not report "Sample Video"
missing or offer the photo presets for video.
"""

import datetime
import os
import unittest

from drs_companion import startup
from drs_companion.__main__ import build_web
from drs_companion.adapter.resolve_adapter import AdapterError
from drs_companion.logic import luts as lut_logic
from tests.fake_world import LUT
from tests.helpers import TempDir, choose_demo
from tests.test_photo_album_export import AlbumCase

APP_JS = os.path.join(os.path.dirname(os.path.dirname(__file__)),
                      "drs_companion", "web", "static", "app.js")
CARRY = "now carry the color file"


class ColorFileNamedOnFailureTests(AlbumCase):
    """A failure after the color file was set names those photos."""

    def assert_named(self, text):
        self.assertIn(CARRY, text)
        for name in ("SHOT_0004.DNG", "SHOT_0023.DNG", "SHOT_0099.DNG"):
            self.assertIn(name, text)

    def test_photo_render_settings_refused(self):
        self.resolve.failures["Project.SetPhotoRenderSettings"] = \
            lambda fake, settings: False
        text = self.refused()
        self.assert_named(text)
        self.assertEqual(text.count(CARRY), 1)

    def test_render_job_not_added(self):
        self.resolve.failures["Project.AddRenderJob"] = lambda fake: None
        self.assert_named(self.refused())

    def test_unexpected_error_after_the_color_file(self):
        def boom(fake):
            raise RuntimeError("lost the link")
        self.resolve.failures["Project.AddRenderJob"] = boom
        with self.assertRaises(Exception) as caught:
            self.export()
        self.assert_named(str(caught.exception))
        # Plain words; the raw error goes to the log file only.
        self.assertNotIn("lost the link", str(caught.exception))
        self.assertIn("DRS_Companion.log", str(caught.exception))

    def test_failed_render_job(self):
        run = self.export()
        self.resolve.failures["Project.GetRenderJobStatus"] = {
            "JobStatus": "Failed", "Error": "no card"}
        progress = self.finish(run)
        self.assertTrue(progress.failed)
        self.assert_named(progress.text)

    def test_success_does_not_say_so(self):
        progress = self.finish(self.export())
        self.assertTrue(progress.done, progress.text)
        self.assertNotIn(CARRY, progress.text)


class LockAfterFailedReadTests(AlbumCase):
    """The photo export lock clears once Resolve is not rendering."""

    def raise_once(self):
        def broken(fake, jobId):
            raise RuntimeError("no answer")
        self.resolve.failures["Project.GetRenderJobStatus"] = broken

    def again(self):
        self.now[0] += datetime.timedelta(minutes=1)
        with TempDir() as other:
            return self.adapter.export_photos(self.work, other, ["p1"], LUT)

    def test_lock_clears_when_the_job_has_ended(self):
        run = self.export()
        self.raise_once()
        with self.assertRaises(Exception):
            self.adapter.photo_export_progress(run)
        self.resolve.failures["Project.GetRenderJobStatus"] = {
            "JobStatus": "Complete", "CompletionPercentage": 100}
        self.again()  # not refused as "still rendering"

    def test_lock_stays_while_the_job_still_waits(self):
        run = self.export()
        self.raise_once()
        with self.assertRaises(Exception):
            self.adapter.photo_export_progress(run)
        self.resolve.failures["Project.GetRenderJobStatus"] = {
            "JobStatus": "Ready for background render",
            "CompletionPercentage": 0}
        with self.assertRaises(AdapterError) as caught:
            self.again()
        self.assertIn("still rendering", str(caught.exception))

    def test_lock_stays_while_resolve_renders(self):
        run = self.export()
        self.raise_once()
        with self.assertRaises(Exception):
            self.adapter.photo_export_progress(run)
        self.resolve.failures["Project.GetRenderJobStatus"] = {
            "JobStatus": "Complete", "CompletionPercentage": 100}
        self.resolve.rendering_elsewhere = True
        with self.assertRaises(AdapterError) as caught:
            self.again()
        self.assertIn("still rendering", str(caught.exception))


class AlbumPresetListTests(unittest.TestCase):
    def test_album_only_list_is_recognised(self):
        self.assertTrue(lut_logic.album_presets_only(
            list(lut_logic.ALBUM_RENDER_PRESETS)))
        self.assertFalse(lut_logic.album_presets_only([]))
        self.assertFalse(lut_logic.album_presets_only(
            list(lut_logic.ALBUM_RENDER_PRESETS) + ["Sample Video"]))


class ScreenFaultTests(unittest.TestCase):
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

    def plan(self):
        for clip in self.c.state()["clips"][:2]:
            self.c.action("set_clip", {"id": clip["id"], "picked": True})
        self.assertEqual(self.c.action("plan_cuts", {}), (True, None))
        self.assertTrue(self.c.wait_idle())

    def test_hand_edit_is_flagged_and_page_can_confirm(self):
        self.plan()
        self.assertFalse(self.c.state()["plan"]["hand_edited"])
        self.c.action("move_cut", {"index": 0, "delta": 1})
        self.assertTrue(self.c.state()["plan"]["hand_edited"])
        ok, _ = self.c.action("plan_cuts", {})
        self.assertFalse(ok)
        self.assertEqual(self.c.action("plan_cuts", {"confirm": True}),
                         (True, None))
        with open(APP_JS, encoding="utf-8") as f:
            page = f.read()
        self.assertIn("hand_edited", page)
        self.assertIn("act('plan_cuts', { confirm: true })", page)

    def test_build_and_render_with_finishing_renders(self):
        if not self.c.finishing_available():
            self.skipTest("finishing module absent")
        self.plan()
        out = os.path.join(self.root, "renders")
        os.makedirs(out)
        self.c.settings.export_folder = out
        self.c.action("set_finishing", {"key": "steady", "value": True})
        ok, error = self.c.action("build", {"render": True})
        self.assertTrue(ok, error)
        for _ in range(20):
            self.c.wait_idle(30)
            result = self.c.state()["result"]
            if result and result.get("title") != "Rendering":
                break
        self.assertEqual(result["kind"], "done", result)
        self.assertNotIn("Nothing was rendered", result["text"])
        self.assertIn("steadier shots", result["text"].lower())

    def test_still_tick_box_names_the_photo_preset(self):
        with open(APP_JS, encoding="utf-8") as f:
            page = f.read()
        self.assertNotIn("' photo'))", page)
        self.assertIn("Also render with this render preset", page)

    def test_album_only_preset_list_keeps_the_video_preset(self):
        self.c.settings.render_preset = "Sample Video"
        self.c.presets = ["Sample Video", "H.264 Master"]
        self.c._presets_listed(list(lut_logic.ALBUM_RENDER_PRESETS))
        self.assertEqual(self.c.settings.render_preset, "Sample Video")
        self.assertNotIn("PNG - High-Res", self.c.presets)
        said = " ".join(e["text"] for e in self.c.log)
        self.assertNotIn("is not in Resolve", said)
        self.assertIn("photo album", said)


class LateExportFailureTests(unittest.TestCase):
    def test_late_failure_reason_reaches_the_photos_note(self):
        from concurrent.futures import Future
        from unittest import mock
        from drs_companion.web.photos import PhotoSession
        future = Future()

        def submit(job, *args):
            if job == "photo_job":
                done = Future()
                done.set_result([{"id": "p1", "name": "a.dng"}])
                return done
            return future
        session = PhotoSession(submit=submit, lut=LUT)
        session.handle("photo_import", {"paths": ["C:\\a.dng"]})
        session.handle("photo_tick_all", {})
        with TempDir() as folder:
            session.folder = folder
            with mock.patch("drs_companion.web.photos._WAIT", 0.01):
                ok, _ = session.handle("photo_export", {})
        self.assertFalse(ok)
        future.set_exception(AdapterError("Nothing was exported: Resolve "
                                          "did not add the job."))
        self.assertIn("did not add the job", session.state()["note"])
        self.assertIsNone(session.late_run())
        self.assertIn("did not add the job", session.state()["note"])


if __name__ == "__main__":
    unittest.main()
