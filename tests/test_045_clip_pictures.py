"""0.4.5: small pictures in the clip list (fake DRS only).

DRS makes each picture (as it makes the cut pictures), asked only in the
worker's idle slot, so nothing is ever shown busy: buttons stay on, Plan
cuts is accepted and Close Companion works while pictures are pending.
Each idle turn asks for a short time only, and a listing stops asking
after a time limit. A clip DRS gives no picture for keeps a plain box and
is not asked again.
"""

import base64
import time
import unittest
from unittest import mock

from drs_companion.adapter import worker as worker_module
from drs_companion.testing import demo
from drs_companion.web import controller as controller_module
from tests.fake_world import make_adapter, make_world
from tests.test_left_alone_faults import WorldCase
from tests.test_connect_notice import read_js


class AdapterPictureTests(unittest.TestCase):
    def setUp(self):
        self.resolve, self.project, self.clips = make_world()
        self.time = [100.0]
        self.adapter, self.log = make_adapter(
            self.resolve, clock=lambda: self.time[0])
        self.adapter.list_clips()
        self.uids = [c.GetUniqueId() for c in self.clips]
        self.log.clear()

    def test_pictures_come_back_as_text_and_each_request_is_logged(self):
        got = self.adapter.clip_pictures_now(self.uids)
        self.assertEqual(set(got), set(self.uids))
        for data in got.values():
            self.assertTrue(base64.b64decode(data))
        self.assertEqual(len(self.log), len(self.uids))  # 0.4.6: logged

    def test_the_middle_frame_is_asked_small(self):
        self.adapter.clip_pictures_now(self.uids[:1], size=160)
        call = [c for c in self.resolve.calls
                if c[0] == "MediaPoolItem" and c[1] == "ExportFrame"][-1]
        self.assertEqual(call[2][0], 600)  # 1200 frames
        self.assertEqual(call[2][1]["maxDimension"], 160)

    def test_unknown_clip_is_skipped_not_blank(self):
        got = self.adapter.clip_pictures_now(["nope"] + self.uids[:1])
        self.assertNotIn("nope", got)
        self.assertIn(self.uids[0], got)

    def test_a_clip_with_no_picture_comes_back_none(self):
        self.clips[0].export_picture = lambda frame, options: {
            "success": False, "error": "offline media"}
        got = self.adapter.clip_pictures_now(self.uids[:1])
        self.assertEqual(got, {self.uids[0]: None})

    def test_time_limit_stops_asking(self):
        original = self.clips[0].export_picture

        def slow(frame, options):
            self.time[0] += 3.0
            return original(frame, options)
        self.clips[0].export_picture = slow
        got = self.adapter.clip_pictures_now(self.uids, seconds=2.5)
        self.assertEqual(list(got), [self.uids[0]])

    def test_a_failing_call_never_raises(self):
        def broken(frame, options):
            raise RuntimeError("DRS went away")
        self.clips[0].export_picture = broken
        self.resolve.has_quit = True  # DRS no longer answers at all
        try:
            self.assertEqual(self.adapter.clip_pictures_now(self.uids), {})
        finally:
            self.resolve.has_quit = False

    def test_one_clip_that_fails_does_not_stop_later_pictures(self):
        def broken(frame, options):
            raise RuntimeError("cannot decode this clip")
        self.clips[0].export_picture = broken
        first = self.adapter.clip_pictures_now(self.uids)
        self.assertEqual(first, {self.uids[0]: None})  # marked: none
        rest = [u for u in self.uids if u not in first]
        later = self.adapter.clip_pictures_now(rest)
        self.assertEqual(set(later), set(rest))
        self.assertTrue(all(later.values()))

    def test_nothing_is_asked_while_drs_renders_anything(self):
        self.resolve.rendering_elsewhere = True  # the person's own render
        self.resolve.calls.clear()
        self.assertEqual(self.adapter.clip_pictures_now(self.uids), {})
        self.assertEqual([c for c in self.resolve.calls
                          if c[1] == "ExportFrame"], [])

    def test_allowed_only_in_two_places(self):
        from tests import test_adapter_safety
        self.assertEqual(test_adapter_safety.ALLOWED_CHANGES["ExportFrame"],
                         ("cut_pictures", "clip_pictures_now"))


class ControllerPictureTests(WorldCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(worker_module, "IDLE_SECONDS", 0.05)
        patcher.start()
        self.addCleanup(patcher.stop)

    def start(self):
        from drs_companion.__main__ import build_web
        c = build_web(self.places, demo=demo.build_resolve(),
                      start_worker=False, auto_watch=True)
        self.addCleanup(c.shutdown)
        c.first_start = False
        c.begin()
        self.assertTrue(c.wait_idle())
        return c

    def wait(self, c, check, seconds=10):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            c.pump()
            if check():
                return True
            time.sleep(0.02)
        return False

    def test_pictures_arrive_in_idle_turns_and_are_served(self):
        c = self.start()
        self.assertTrue(self.wait(c, lambda: all(
            row.get("thumb") for row in c._state()["clips"])))
        row = c._state()["clips"][0]
        self.assertTrue(row["thumb"].startswith("/api/thumb/c-0-"))
        data = c.thumb(row["thumb"][len("/api/thumb/"):])
        self.assertTrue(data.startswith(b"\x89PNG"))

    def test_nothing_is_busy_and_plan_cuts_is_accepted_meanwhile(self):
        c = self.start()
        seen_busy = []
        for _ in range(20):
            c.pump()
            seen_busy.append(c.busy)
            time.sleep(0.02)
        self.assertFalse(any(seen_busy))
        for clip in c.facts[:2]:
            c.action("set_clip", {"id": clip.uid, "picked": True})
        c.ffmpeg = None
        self.assertEqual(c.action("plan_cuts", {}), (True, None))
        self.assertTrue(c.wait_idle())
        self.assertTrue(c.can_quit())

    def test_a_blank_answer_is_not_asked_again(self):
        c = self.start()
        asked = []
        real = c.adapter.clip_pictures_now

        def ask(uids, **kwargs):
            asked.append(tuple(uids))
            got = real(uids, **kwargs)
            return {uid: None for uid in got}
        c.adapter.clip_pictures_now = ask
        self.assertTrue(self.wait(c, lambda: len(asked) >= 1))
        self.assertTrue(self.wait(c, lambda: c._pictures_blank))
        time.sleep(0.3)
        c.pump()
        first = asked[0]
        later = [uid for batch in asked[1:] for uid in batch]
        for uid in c._pictures_blank:
            if uid in first:
                self.assertNotIn(uid, later)
        self.assertTrue(all(row.get("thumb") is None
                            for row in c._state()["clips"]
                            if row["id"] in c._pictures_blank))

    def test_time_limit_for_a_listing_stops_asking(self):
        c = self.start()
        c._pictures_spent = controller_module.PICTURE_BUDGET_SECONDS
        asked = []
        c.adapter.clip_pictures_now = lambda uids, **k: asked.append(1) \
            or {}
        time.sleep(0.4)
        c.pump()
        self.assertEqual(asked, [])

    def test_nothing_is_asked_while_rendering(self):
        c = self.start()
        asked = []
        c.adapter.clip_pictures_now = lambda uids, **k: asked.append(1) \
            or {}
        c.render_percent = 5
        time.sleep(0.4)
        c.render_percent = None
        self.assertEqual(asked, [])

    def test_cleared_for_another_project(self):
        c = self.start()
        self.assertTrue(self.wait(c, lambda: c._clip_pictures))
        c._reset_for_project()
        self.assertEqual(c._clip_pictures, {})
        self.assertEqual(c._pictures_blank, set())


class PagePins(unittest.TestCase):
    def test_each_clip_row_has_a_fixed_size_picture(self):
        js = read_js()
        self.assertTrue("h('div', { class: 'cthumb' }, picture(c.thumb, "
                        in js)


if __name__ == "__main__":
    unittest.main()
