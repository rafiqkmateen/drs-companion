"""Render range, page order, color retry limit and frame rate after a restart.

1. The still render sets the project's render range back to all frames on
   the app's own copy once its job is added.
2. When the Edit page will not open after the still render, the person's
   timeline is never made current on the Deliver page, and nothing renders.
3. After a photo export the Edit page opens before the person's timeline is
   made current again.
4. Automatic color retries share one wait limit across the whole edit.
5. (Its test went with the voice build, which was removed.)
6. After an app restart, a build sets the frame rate on the empty project
   the app made, and never on another project of the same name.
"""

import os
import unittest

from drs_companion import startup
from drs_companion.__main__ import build_web
from drs_companion.adapter import finishing
from drs_companion.adapter.resolve_adapter import AdapterError, BuildOptions
from drs_companion.logic import cutlist as cl
from drs_companion.logic.finishing import FAILED
from drs_companion.testing import fake_resolve as fk
from tests.fake_world import (LUT, calls_named, clip_props, make_adapter,
                              settings)
from tests.helpers import TempDir
from tests.test_adapter_talking import TalkingCase
from tests.test_photo_album_export import AlbumCase

MARKS = {"video": {"in": 5, "out": 200}, "audio": {"in": 5, "out": 200}}


# The still render's preset, as the person would choose it.
STILL = {"render_photo": True, "preset": "Sample Still"}


class StillCase(TalkingCase):
    """Their timeline (with In/Out marks) and a second one of theirs."""

    def setUp(self):
        super().setUp()
        pool = self.project.media_pool
        self.other = pool.CreateEmptyTimeline("Their other timeline")
        pool.AppendToTimeline([{"mediaPoolItem": self.interview}])
        self.theirs = pool.CreateEmptyTimeline("Their timeline")
        pool.AppendToTimeline([{"mediaPoolItem": self.interview}])
        self.project.current_timeline = self.theirs
        self.theirs.mark_in_out = {k: dict(v) for k, v in MARKS.items()}
        self.other.mark_in_out = {}
        self._tmp = TempDir()
        self.out = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)

    def render_still(self):
        return self.adapter.export_photo(self.out, **STILL)

    def watch_settings(self):
        """Record (settings, current timeline, album) of every send."""
        real = fk.FakeProject.SetRenderSettings.__wrapped__
        seen = []

        def record(fake, settings):
            seen.append((dict(settings), fake.current_timeline,
                         fake.current_album))
            return real(fake, settings)
        self.resolve.failures["Project.SetRenderSettings"] = record
        return seen

    def all_frames_sends(self, seen):
        return [s for s in seen if s[0] == {"SelectAllFrames": True}]


class StillRangeResetTests(StillCase):
    def test_render_range_is_all_frames_again_after_the_still_render(self):
        result = self.render_still()
        self.assertTrue(result.job_id)
        self.assertIs(self.project.render_settings.get("SelectAllFrames"),
                      True)
        self.assertEqual(self.theirs.GetMarkInOut(), MARKS)

    def test_fake_models_the_deliver_switch_seen_live(self):
        # Seen on real DRS: any timeline switch on the
        # Deliver page dropped the newly current timeline's Out mark, with
        # or without render settings; on the Edit page the marks stayed.
        self.resolve.OpenPage("edit")
        self.project.SetCurrentTimeline(self.other)
        self.project.SetCurrentTimeline(self.theirs)
        self.assertEqual(self.theirs.GetMarkInOut(), MARKS)
        self.resolve.OpenPage("deliver")
        self.project.SetCurrentTimeline(self.other)
        self.project.SetCurrentTimeline(self.theirs)
        self.assertEqual(self.theirs.GetMarkInOut(),
                         {"video": {"in": 5}, "audio": {"in": 5}})

    def test_all_frames_is_sent_once_with_the_copy_current(self):
        seen = self.watch_settings()
        self.render_still()
        sends = self.all_frames_sends(seen)
        self.assertEqual(len(sends), 1)
        _, current, album = sends[0]
        self.assertIsNot(current, self.theirs)
        self.assertIn(current.GetUniqueId(), self.adapter._own_timelines)
        self.assertIsNone(album)
        # Never anything while their own timeline is current.
        self.assertEqual([s for s in seen if s[1] is self.theirs], [])

    def test_all_frames_also_sent_when_the_job_is_not_added(self):
        self.resolve.failures["Project.AddRenderJob"] = ""
        with self.assertRaises(AdapterError):
            self.render_still()
        self.assertIs(self.project.render_settings.get("SelectAllFrames"),
                      True)
        self.assertEqual(self.theirs.GetMarkInOut(), MARKS)

    def test_refused_reset_still_renders_and_says_so_plainly(self):
        real = fk.FakeProject.SetRenderSettings.__wrapped__
        self.resolve.failures["Project.SetRenderSettings"] = \
            lambda fake, settings: False if settings == \
            {"SelectAllFrames": True} else real(fake, settings)
        result = self.render_still()
        self.assertTrue(result.job_id)
        warnings = " ".join(self.log.texts("warning"))
        self.assertIn("render range", warnings)
        self.assertIn("Deliver", warnings)


class StillEditPageRefusedTests(StillCase):
    def refuse_second_edit(self, really_switch=False):
        real = fk.FakeResolve.OpenPage.__wrapped__
        count = [0]

        def page(fake, pageName):
            if pageName == "edit":
                count[0] += 1
                if count[0] == 2:
                    if really_switch:
                        real(fake, pageName)
                    return False
            return real(fake, pageName)
        self.resolve.failures["Resolve.OpenPage"] = page

    def watch_switches(self):
        real = fk.FakeProject.SetCurrentTimeline.__wrapped__
        seen = []

        def record(fake, timeline):
            seen.append((timeline, fake._world.page))
            return real(fake, timeline)
        self.resolve.failures["Project.SetCurrentTimeline"] = record
        return seen

    def test_his_timeline_is_never_made_current_on_deliver(self):
        self.refuse_second_edit()
        switches = self.watch_switches()
        with self.assertRaises(AdapterError) as caught:
            self.render_still()
        text = str(caught.exception)
        on_deliver = [s for s in switches
                      if s[0] is self.theirs and s[1] == "deliver"]
        self.assertEqual(on_deliver, [])
        self.assertEqual(self.theirs.GetMarkInOut(), MARKS)
        self.assertEqual(self.resolve.started_jobs, [])
        self.assertEqual(self.project.jobs, {})
        self.assertIn("not rendered", text)
        self.assertIn("Their timeline", text)
        self.assertIn("Edit page", text)

    def test_edit_page_shown_anyway_lets_it_switch_back(self):
        self.refuse_second_edit(really_switch=True)
        result = self.render_still()
        self.assertTrue(result.job_id)
        self.assertIs(self.project.current_timeline, self.theirs)
        self.assertEqual(self.theirs.GetMarkInOut(), MARKS)


class StillSwitchBackErrorTests(StillCase):
    def test_error_while_switching_back_removes_only_the_own_job(self):
        # Before: a non-Resolve error during the switch back left the
        # app's own unstarted job in the queue. Another job must stay.
        theirs_job = "their-own-job"
        self.project.jobs[theirs_job] = {"JobStatus": "Ready",
                                         "CompletionPercentage": 0}
        real = fk.FakeProject.SetCurrentTimeline.__wrapped__

        def explode(fake, timeline):
            if timeline is self.theirs and fake.current_timeline is not \
                    self.theirs:
                raise ValueError("not a Resolve error")
            return real(fake, timeline)
        self.resolve.failures["Project.SetCurrentTimeline"] = explode
        with self.assertRaises(Exception):
            self.render_still()
        self.assertEqual(list(self.project.jobs), [theirs_job])
        self.assertEqual(self.resolve.started_jobs, [])
        self.assertEqual(self.theirs.GetMarkInOut(), MARKS)


class AfterPhotoExportOrderTests(AlbumCase):
    def test_edit_page_opens_before_his_timeline_is_made_current(self):
        theirs = self.theirs()
        run = self.export()
        self.assertTrue(self.finish(run).done)
        self.resolve.calls.clear()
        self.adapter.after_photo_export(run)
        names = [(c[1], c[2][0] if c[2] else None)
                 for c in self.resolve.calls
                 if c[1] in ("OpenPage", "SetCurrentTimeline")]
        self.assertEqual(names[0], ("OpenPage", "edit"))
        self.assertIn("SetCurrentTimeline", [n[0] for n in names])
        self.assertIs(self.project.current_timeline, theirs)
        self.assertIsNone(self.project.GetCurrentPhotoAlbum())
        self.assertEqual(self.resolve.page, "edit")

    def test_edit_page_refused_switches_nothing_and_says_so(self):
        self.theirs()
        run = self.export()
        self.assertTrue(self.finish(run).done)
        self.resolve.failures["Resolve.OpenPage"] = False
        self.resolve.calls.clear()
        text = self.adapter.after_photo_export(run)
        self.assertEqual(calls_named(self.resolve, "Project",
                                     "SetCurrentTimeline"), [])
        self.assertIn("could not", text)
        self.assertIn("Edit page", text)
        self.assertIn("Timeline 1", text)
        self.assertEqual(calls_named(self.resolve, "Project",
                                     "SetRenderSettings"), [])


class AutoColorBudgetTests(unittest.TestCase):
    class Item:
        def __init__(self, uid, answers=None):
            self.uid, self.answers, self.asks = uid, answers, 0

        def GetUniqueId(self):
            return self.uid

        def GetMediaPoolItem(self):
            return object()

        def ApplyAutoColor(self):
            self.asks += 1
            if self.answers is None:
                return False
            return self.answers.pop(0) if self.answers else True

    class Timeline:
        def __init__(self, items):
            self.items = items

        def GetTrackCount(self, kind):
            return 1 if kind == "video" else 0

        def GetItemListInTrack(self, kind, index):
            return list(self.items)

    def run_step(self, items):
        waits = []

        class Adapter:
            added_ids = {i.uid for i in items}
            _sleep = staticmethod(waits.append)
        outcome, detail = finishing._auto_color(Adapter(),
                                                self.Timeline(items), {})
        return outcome, detail, waits

    def test_twenty_refusing_clips_wait_15_seconds_at_most_in_all(self):
        items = [self.Item("c%d" % n) for n in range(20)]
        outcome, detail, waits = self.run_step(items)
        self.assertEqual(outcome, FAILED)
        self.assertIn("20 of 20", detail)
        self.assertLessEqual(sum(waits), 15)
        self.assertTrue(all(i.asks >= 2 for i in items))

    def test_a_slow_clip_among_good_ones_still_counts_as_done(self):
        slow = self.Item("slow", [False, False, False, True])
        items = [self.Item("a", []), slow, self.Item("b", [])]
        outcome, detail, waits = self.run_step(items)
        self.assertNotEqual(outcome, FAILED, detail)
        self.assertLessEqual(sum(waits), 15)

    def test_no_waiting_when_every_clip_says_yes(self):
        outcome, _, waits = self.run_step([self.Item("a", []),
                                           self.Item("b", [])])
        self.assertNotEqual(outcome, FAILED)
        self.assertEqual(waits, [])


class RateAfterRestartTests(unittest.TestCase):
    """A build after the app is opened again (a new adapter, same file)."""

    def setUp(self):
        self._tmp = TempDir()
        root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.file = os.path.join(root, "own_projects.json")
        self.resolve = fk.FakeResolve(render_presets=["Sample Video"])
        self.resolve.add_project("Start", frame_rate=25.0)

    def adapter(self):
        adapter, _ = make_adapter(self.resolve, own_projects_file=self.file)
        return adapter

    def talk_clip(self, project):
        project.media_pool.current_folder.add_clip(
            fk.FakeMediaPoolItem(self.resolve, clip_props(
                "Talk.mov", 3000, fps=59.94, kind="Video + Audio",
                res="3840x2160")))

    def build_after_restart(self):
        again = self.adapter()  # the app opened again
        f = {x.name: x for x in again.list_clips()}["Talk.mov"]
        lst = cl.CutList([cl.Cut(f.uid, f.name, 100, 400, f.fps, f.frames)])
        result = again.build(lst, BuildOptions(
            limits=again.limits_for(lst, settings()), lut=LUT, render=False))
        return again, result.timeline_name

    def rate_sets(self):
        return [c[2] for c in calls_named(self.resolve, "Project",
                                          "SetSetting")]

    def test_build_after_restart_sets_the_rate_on_the_app_made_project(self):
        self.adapter().create_project("Talk Day")
        project = self.resolve.project_manager.projects["Talk Day"]
        self.talk_clip(project)
        _, name = self.build_after_restart()
        self.assertEqual(self.rate_sets(), [("timelineFrameRate", "59.94")])
        built = [t for t in project.timelines if t.name == name][0]
        self.assertAlmostEqual(built.fps, 59.94)

    def test_his_project_with_the_same_name_is_never_touched(self):
        self.adapter().create_project("Talk Day")
        manager = self.resolve.project_manager
        made = manager.projects.pop("Talk Day")
        other = self.resolve.add_project("Talk Day", frame_rate=25.0)
        self.assertNotEqual(other.GetUniqueId(), made.GetUniqueId())
        self.talk_clip(other)
        with self.assertRaises(AdapterError) as caught:
            self.build_after_restart()
        self.assertIn("Nothing was made", str(caught.exception))
        self.assertEqual(self.rate_sets(), [])
        self.assertEqual(other.timelines, [])
        self.assertEqual(other.frame_rate, 25.0)


if __name__ == "__main__":
    unittest.main()
