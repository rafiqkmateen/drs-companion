"""0.4.5: a Stop button while Plan cuts reads the videos (fake DRS only).

Each Plan cuts gets its own stop event, so a Stop ends only that run: the
video reader is ended, the cut list stays as it was and the next Plan cuts
works. Close Companion still stops reading for good.
"""

import threading
import time
import unittest

from drs_companion.adapter.resolve_adapter import AdapterError
from tests.fake_world import make_adapter, make_world, settings
from tests.test_left_alone_faults import BlockingFfmpeg, WorldCase
from tests.test_connect_notice import read_js

STOPPED = "Plan cuts was stopped; no new cuts were planned. Your cut list " \
    "is as it was."


def wait_for(check, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.02)
    return False


class AdapterStopTests(unittest.TestCase):
    def setUp(self):
        BlockingFfmpeg.started = []
        self.resolve, self.project, self.clips = make_world()
        self.adapter, self.log = make_adapter(self.resolve)
        self.uids = [c.GetUniqueId() for c in self.clips]
        self.adapter.list_clips()

    def plan(self, cancel):
        return self.adapter.plan_cuts("automatic", self.uids, settings(),
                                      ffmpeg="ffmpeg.exe",
                                      popen=BlockingFfmpeg, cancel=cancel)

    def test_stop_set_before_the_job_starts_still_stops_it(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(AdapterError) as caught:
            self.plan(cancel)
        self.assertEqual(str(caught.exception), STOPPED)
        self.assertEqual(BlockingFfmpeg.started, [])

    def test_stop_in_marked_mode_before_start_stops(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(AdapterError):
            self.adapter.plan_cuts("marked", self.uids, settings(),
                                   cancel=cancel)

    def test_stop_while_reading_ends_ffmpeg_and_the_next_run_works(self):
        cancel = threading.Event()
        errors = []

        def run():
            try:
                self.plan(cancel)
            except AdapterError as error:
                errors.append(str(error))
        thread = threading.Thread(target=run)
        thread.start()
        self.assertTrue(wait_for(lambda: BlockingFfmpeg.started))
        cancel.set()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertTrue(BlockingFfmpeg.started[0].killed.is_set())
        self.assertEqual(errors, [STOPPED])
        self.assertEqual(len(BlockingFfmpeg.started), 1)
        plan = self.adapter.plan_cuts("automatic", self.uids, settings(),
                                      cancel=threading.Event())
        self.assertTrue(plan.cut_list.cuts)

    def test_close_still_stops_for_good_with_its_own_words(self):
        self.adapter.stop_planning()
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(AdapterError) as caught:
            self.plan(cancel)
        self.assertIn("as Companion closed", str(caught.exception))
        with self.assertRaises(AdapterError):
            self.plan(threading.Event())


class ControllerStopTests(WorldCase):
    def setUp(self):
        super().setUp()
        BlockingFfmpeg.started = []

    def ready(self):
        c = self.start()
        for clip in c.facts[:2]:
            c.action("set_clip", {"id": clip.uid, "picked": True})
        return c

    def reading(self, c):
        c.ffmpeg = "ffmpeg.exe"
        c.adapter._motion_popen = BlockingFfmpeg
        self.assertEqual(c.action("plan_cuts", {"confirm": True}),
                         (True, None))
        self.assertTrue(wait_for(lambda: BlockingFfmpeg.started))

    def test_stop_keeps_the_old_cut_list_and_the_next_plan_works(self):
        c = self.ready()
        c.ffmpeg = None
        self.assertEqual(c.action("plan_cuts", {}), (True, None))
        self.assertTrue(c.wait_idle())
        old = c.plan
        self.assertIsNotNone(old)
        self.reading(c)
        self.assertTrue(c.busy)
        self.assertTrue(c._state()["job"]["canStop"])
        self.assertEqual(c.action("stop_planning", {}), (True, None))
        self.assertTrue(c.wait_idle())
        self.assertTrue(BlockingFfmpeg.started[0].killed.is_set())
        self.assertIs(c.plan, old)
        self.assertIn(STOPPED, c.notice)
        c.ffmpeg = None
        self.assertEqual(c.action("plan_cuts", {"confirm": True}),
                         (True, None))
        self.assertTrue(c.wait_idle())
        self.assertIsNot(c.plan, old)

    def test_stop_with_nothing_planning_is_refused(self):
        c = self.ready()
        ok, error = c.action("stop_planning", {})
        self.assertFalse(ok)
        self.assertIn("nothing to stop", error)

    def test_can_stop_is_false_during_other_jobs(self):
        c = self.ready()
        gate = threading.Event()
        original = c.adapter.render_presets

        def slow(*args, **kwargs):
            gate.wait(5)
            return original(*args, **kwargs)
        c.adapter.render_presets = slow
        c.run_job("render_presets")
        job = c._state()["job"]
        self.assertFalse(job.get("canStop"))
        gate.set()
        c.adapter.render_presets = original
        c.wait_idle()

    def test_a_plan_landing_after_stop_is_dropped(self):
        c = self.ready()
        cancel = threading.Event()
        cancel.set()
        c._planned(object(), cancel)
        self.assertIsNone(c.plan)

    def test_close_while_reading_still_stops_for_good(self):
        c = self.ready()
        self.reading(c)
        self.assertEqual(c.action("quit", {}), (True, None))
        c.shutdown()
        self.assertTrue(BlockingFfmpeg.started[0].killed.is_set())
        self.assertTrue(c.adapter._plan_stop.is_set())


class PagePins(unittest.TestCase):
    def test_stop_button_shows_while_planning(self):
        js = read_js()
        self.assertTrue("s.job.canStop ? btn('Stop', () => "
                        "act('stop_planning')" in js)
        self.assertTrue("canStop: true" in js)


if __name__ == "__main__":
    unittest.main()
