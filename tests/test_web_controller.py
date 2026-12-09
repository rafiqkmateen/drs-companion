"""The web controller on the fake Resolve: state, actions, safety rules."""

import os
import unittest

from drs_companion import startup
from drs_companion.__main__ import build_web
from drs_companion.testing import demo
from drs_companion.testing import fake_resolve as fk
from tests.fake_world import fake_previews
from tests.helpers import TempDir, choose_demo


class WebControllerTest(unittest.TestCase):

    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        # Cleanups run even when setUp fails, so no folder is left behind.
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.places = startup.Places.sandbox(self.root)
        self.c = build_web(self.places, demo=True, start_worker=False)
        self.addCleanup(self.c.shutdown)
        self.addCleanup(self.c.wait_idle)
        self.c.first_start = False
        choose_demo(self.c)
        self.c.begin()
        self.assertTrue(self.c.wait_idle())

    def act(self, name, **args):
        ok, error = self.c.action(name, args)
        self.c.wait_idle()
        return ok, error

    def plan(self):
        state = self.c.state()
        for clip in state["clips"][:2]:
            self.assertEqual(self.act("set_clip", id=clip["id"],
                                      picked=True), (True, None))
        self.assertEqual(self.act("plan_cuts"), (True, None))
        return self.c.state()["plan"]

    def test_state_has_contract_keys(self):
        state = self.c.state()
        for key in ("connected", "busy", "project", "timeline", "clipCount",
                    "clips", "timing", "transitions", "export", "finishing",
                    "plan", "talk", "photos", "log", "job", "result",
                    "firstStart", "nameInUse", "notice"):
            self.assertIn(key, state)
        self.assertTrue(state["connected"])
        self.assertEqual(state["project"], "Sample Trip")
        self.assertIn("available", state["finishing"])
        self.assertIn("available", state["photos"])

    def test_unknown_action_refused(self):
        self.assertFalse(self.c.action("_secret", {})[0])
        self.assertFalse(self.c.action("nope", {})[0])

    def test_plan_edit_and_build(self):
        plan = self.plan()
        self.assertTrue(plan["cuts"])
        self.assertTrue(plan["cuts"][0]["thumb"].startswith("/api/thumb/"))
        self.assertIsNotNone(self.c.thumb(plan["cuts"][0]["thumb"]
                                          .split("/")[-1]))
        before = self.c.cut_list.cuts[0]
        ok, error = self.act("slide_cut", index=0, direction=1)
        after = self.c.cut_list.cuts[0]
        if ok:
            self.assertEqual(after.length, before.length)
            self.assertEqual(after.start, before.start + 10)
        ok, error = self.act("build", render=False)
        self.assertTrue(ok, error)
        self.assertEqual(self.c.state()["result"]["kind"], "done")

    def test_cut_list_locked_during_build_and_quit_refused(self):
        self.plan()
        timelines = self.c.cut_list
        ok, _ = self.c.action("build", {"render": False})
        self.assertTrue(ok)
        self.assertTrue(timelines.locked)
        ok, error = self.c.action("remove_cut", {"index": 0})
        self.assertFalse(ok)
        self.assertIn("busy", error)
        ok, error = self.c.action("quit", {})
        self.assertFalse(ok)
        self.c.wait_idle()
        self.assertFalse(timelines.locked)
        self.assertEqual(self.c.action("quit", {}), (True, None))
        self.assertTrue(self.c.stopping.is_set())

    def test_cut_length_agrees_with_its_shown_start_and_end(self):
        import dataclasses
        self.plan()
        cut = self.c.cut_list.cuts[0]
        self.c.cut_list.cuts[0] = dataclasses.replace(
            cut, start=0, end=364, fps=25.0)  # 0 to 14.56 s
        row = self.c.state()["plan"]["cuts"][0]
        self.assertEqual((row["start"], row["end"]), ("00:00.0", "00:14.5"))
        self.assertEqual(row["length"], "14.5 s")

    def test_replan_asks_after_hand_edit(self):
        self.plan()
        self.act("remove_cut", index=0)
        ok, error = self.act("plan_cuts")
        self.assertFalse(ok)
        self.assertIn("by hand", error)
        self.assertEqual(self.act("plan_cuts", confirm=True), (True, None))

    def test_settings_actions(self):
        self.assertEqual(self.act("set_timing", total=40, cuts=5, spare=20),
                         (True, None))
        timing = self.c.state()["timing"]
        self.assertEqual((timing["total"], timing["cuts"], timing["spare"]),
                         (40, 5, 20))
        self.assertFalse(self.act("set_transition_range", min=30, max=10)[0])
        self.assertEqual(self.act("set_source", source="marked"),
                         (True, None))
        self.assertEqual(self.c.state()["plan"]["source"], "marked")

    def test_photos_unavailable_is_truthful(self):
        if self.c.photos is None:
            ok, error = self.c.action("photo_import", {})
            self.assertFalse(ok)
            self.assertFalse(self.c.state()["photos"]["available"])

    def test_photo_submit_counts_as_busy_and_blocks_quit(self):
        future = self.c._photo_submit("status")
        self.assertFalse(self.c.action("quit", {})[0])
        second = self.c._photo_submit("status")  # two-step photo actions
        future.result(5)
        second.result(5)
        self.c.wait_idle()
        self.assertEqual(self.c.action("quit", {}), (True, None))

    def test_failed_build_clears_job_and_says_stopped(self):
        self.plan()
        self.c.adapter.build = None  # instance attribute breaks the call
        ok, _ = self.c.action("build", {"render": True})
        self.assertTrue(ok)
        self.c.wait_idle()
        state = self.c.state()
        self.assertIsNone(state["job"])
        self.assertEqual(state["result"]["kind"], "stopped")
        self.assertFalse(self.c.cut_list.locked)
        self.assertTrue(self.c.can_quit())

    def test_typed_edits_applied_before_build(self):
        self.plan()
        cut = self.c.cut_list.cuts[0]
        ok, error = self.act("build", render=False, edits=[
            {"name": "trim_cut", "args": {"index": 0, "end": cut.end - 5}}])
        self.assertTrue(ok, error)
        self.assertEqual(self.c.cut_list.cuts[0].end, cut.end - 5)
        ok, error = self.act("build", render=False, edits=[
            {"name": "trim_cut", "args": {"index": 0, "end": "rubbish"}}])
        self.assertFalse(ok)
        self.assertIn("nothing was built", error)

    def test_finishing_runs_after_build_and_is_truthful(self):
        if not self.c.finishing_available():
            self.skipTest("finishing module absent")
        self.plan()
        self.act("set_finishing", key="title_on", value=True)
        self.act("set_finishing", key="title", value="Coast")
        ok, error = self.act("build", render=True)
        self.assertTrue(ok, error)
        self.c.wait_idle(30)
        result = self.c.state()["result"]
        self.assertIn("Opening title: done", result["text"])
        self.assertIn("Coast", result["text"])
        self.assertNotIn("does not type its words", result["text"])
        # Rendered after finishing; no folder here.
        self.assertIn("No export folder", result["text"])
        self.assertTrue(self.c.can_quit())

    # ----- practice-run gaps ----------------------------------------------

    PHOTOS = ["X:\\Shots\\SHOT_0201.JPG", "X:\\Shots\\SHOT_0202.JPG"]

    @fake_previews
    def test_photo_import_fills_thumbnails(self):
        ok, error = self.act("photo_import", paths=self.PHOTOS)
        self.assertTrue(ok, error)
        photos = self.c.state()["photos"]
        self.assertEqual([i["name"] for i in photos["items"]],
                         ["SHOT_0201.JPG", "SHOT_0202.JPG"])
        for item in photos["items"]:
            self.assertTrue(item["thumb"].startswith("/api/thumb/p-"))
            data = self.c.thumb(item["thumb"].split("/")[-1])
            self.assertTrue(data.startswith(b"\xff\xd8"), data[:8])  # JPEG
        self.assertNotIn("luts", photos)

    def test_photo_export_is_tracked_like_a_render(self):
        self.assertEqual(self.act("photo_import", paths=self.PHOTOS)[0],
                         True)
        folder = self.places.downloads
        self.assertEqual(self.act("photo_browse_folder", folder=folder),
                         (True, None))
        ok, error = self.c.action("photo_export", {})
        self.assertFalse(ok)  # nothing ticked
        self.assertIn("Select", error)
        self.assertEqual(self.act("photo_tick", id="p2", ticked=True),
                         (True, None))
        ok, error = self.c.action("photo_export", {})
        self.assertTrue(ok, error)
        self.assertFalse(self.c.can_quit())
        self.assertTrue(self.c.state()["busy"])  # buttons stay off
        # App-side ticks still work while the render is followed.
        self.assertEqual(self.c.action("photo_tick", {"id": "p1",
                                                      "ticked": False}),
                         (True, None))
        refused, why = self.c.action("photo_export", {})
        self.assertFalse(refused)
        self.assertTrue(self.c.wait_idle(20))
        result = self.c.state()["result"]
        self.assertEqual(result["kind"], "done", result)
        self.assertIn("Photos exported: 1 PNG file in", result["text"])
        logged = " ".join(line["text"] for line in self.c.state()["log"])
        self.assertIn("SHOT_0202 DRS", logged)
        self.assertNotIn("SHOT_0201 DRS", logged)
        self.assertNotIn("Sample Still", result["text"])
        self.assertNotIn("timeline", result["text"].lower())
        self.assertEqual(result["path"], folder)
        self.assertTrue(self.c.can_quit())

    def test_resolve_not_answering_is_shown(self):
        from drs_companion.web import controller as wc
        self.c.worker.current_job = "export_photos"
        self.c.worker.job_started = wc._clock() - 120
        self.c._photo_active = True
        try:
            job = self.c.state()["job"]
            self.assertIn("not answered", job["detail"])
            self.assertIn("not answered", self.c.state()["photos"]["note"])
            self.c.worker.current_job = "build"  # not a photo job
            self.assertEqual(self.c.state()["job"]["detail"], "")
        finally:
            self.c._photo_active = False
            self.c.worker.current_job = None
            self.c.worker.job_started = None

    def test_not_answering_note_gives_the_ten_minute_sentence(self):
        from drs_companion.web import controller as wc
        self.c.worker.current_job = "export_photos"
        self.c.worker.job_started = wc._clock() - 650
        try:
            text = self.c.silent_text()
            from drs_companion.web import photos
            self.assertEqual(wc.PHOTO_STEP_LIMIT, photos._WAIT)
            self.assertIn("10 minutes", text)
            self.assertIn("may still start", text)
            self.assertIn("app follows it", text)
            self.c.worker.job_started = wc._clock() - 120
            early = self.c.silent_text()
            self.assertIn("120 seconds", early)
            self.assertNotIn("may still start", early)
        finally:
            self.c.worker.current_job = None
            self.c.worker.job_started = None

    def test_demo_preload_is_not_part_of_build_web(self):
        self.assertEqual(self.c.state()["photos"]["items"], [])

    @fake_previews
    def test_demo_preload_brings_in_ticked_photos_with_thumbnails(self):
        self.assertTrue(demo.preload_photos(self.c, timeout=20))
        photos = self.c.state()["photos"]
        self.assertGreaterEqual(len(photos["items"]), 4)
        self.assertTrue(all(i["ticked"] for i in photos["items"]))
        self.assertTrue(all(i["thumb"] for i in photos["items"]))

    def test_voice_clean_up_is_gone(self):
        # Removed with the Build voice timeline button.
        ok, _ = self.act("set_finishing", key="clean_voice", value=True)
        self.assertFalse(ok)
        self.assertNotIn("clean_voice", self.c.state()["finishing"])
        self.assertEqual(self.c.state()["talk"], {"alsoRender": False})

    def test_removed_actions_are_unknown(self):
        for name in ("build_talk", "line_up", "open_sound_page",
                     "browse_music",
                     "photo_set", "photo_apply_to_ticked", "photo_reset",
                     "transcribe", "toggle_part"):
            ok, error = self.c.action(name, {})
            self.assertFalse(ok, name)
            self.assertIn("Unknown", error)
        for key in ("phone_copy", "music_on", "music_path", "captions"):
            ok, error = self.act("set_finishing", key=key, value=True)
            self.assertFalse(ok, key)
        self.assertNotIn("screen", self.c.state()["talk"])

    def test_every_page_action_has_a_controller_action(self):
        import re
        from drs_companion.web.photos import PhotoSession
        path = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "drs_companion", "web", "static",
            "app.js")
        with open(path, encoding="utf-8") as handle:
            names = set(re.findall(r"act\('([a-z_]+)'", handle.read()))
        self.assertTrue(names)
        for name in names:
            owner = PhotoSession if name.startswith("photo_") else \
                type(self.c)
            prefix = "_do_" if name.startswith("photo_") else "do_"
            self.assertTrue(hasattr(owner, prefix + name), name)

    def test_photo_thumbs_served(self):
        import base64

        class Session:
            def state(self):
                return {"available": True, "items": [
                    {"id": "a", "thumb": base64.b64encode(b"PNG").decode()}]}
        self.c.photos = Session()
        url = self.c.state()["photos"]["items"][0]["thumb"]
        self.assertTrue(url.startswith("/api/thumb/p-"))
        self.assertEqual(self.c.thumb(url.split("/")[-1]), b"PNG")

    def test_pickers_are_injected(self):
        folder = self.places.downloads
        self.c.pick_folder = lambda start=None: folder
        self.assertEqual(self.act("browse_export_folder"), (True, None))
        self.assertEqual(self.c.settings.export_folder, folder)


if __name__ == "__main__":
    unittest.main()
