"""Building the drone timeline and rendering it.

On the fake Resolve.
"""

import os
import unittest

from drs_companion.adapter.resolve_adapter import AdapterError, BuildOptions
from drs_companion.logic import cutlist as cl
from drs_companion.logic import transitions as tr
from drs_companion.logic.transitions import BUILT_INS, TransitionRef
from tests.fake_world import (LUT, calls_named, clip_props, make_adapter,
                              make_world, settings)
from tests.helpers import TempDir

CROSS = BUILT_INS[0]
NAME = "DRS Drone Edit 2026-11-27 0914"


class BuildCase(unittest.TestCase):
    def setUp(self):
        self.resolve, self.project, self.clips = make_world(extra_clips=[
            clip_props("FAST.MP4", 3000, fps=50.0)])
        self.adapter, self.log = make_adapter(self.resolve)
        self.facts = {f.name: f for f in self.adapter.list_clips()}

    def tearDown(self):
        self.assertEqual(self.resolve.refusals, [])

    def cut(self, name, start, end):
        f = self.facts[name]
        return cl.Cut(f.uid, f.name, start, end, f.fps, f.frames)

    def three_cuts(self, transition=CROSS, frames=12):
        return cl.CutList(
            [self.cut("SHOT_0041.MP4", 75, 285),
             self.cut("SHOT_0041.MP4", 480, 685),
             self.cut("SHOT_0044.MP4", 150, 355)],
            [cl.Join(transition, frames), cl.Join(transition, frames)])

    def options(self, **changes):
        values = dict(limits=self.adapter.limits_for(self.three_cuts(),
                                                     settings()),
                      lut=LUT, render=False)
        values.update(changes)
        return BuildOptions(**values)

    def timeline(self, name=NAME):
        return [t for t in self.project.timelines if t.name == name][0]


class HappyBuildTests(BuildCase):
    def test_new_timeline_with_cuts_transitions_and_lut(self):
        result = self.adapter.build(self.three_cuts(), self.options())
        self.assertEqual(result.timeline_name, NAME)
        self.assertTrue(result.report.render_allowed())
        self.assertIsNone(result.job_id)
        timeline = self.timeline()
        video = timeline.tracks["video"][0]
        self.assertEqual([(i.source_start, i.source_end) for i in video],
                         [(75, 284), (480, 684), (150, 354)])
        self.assertEqual(timeline.GetSettings()["timelineResolutionWidth"],
                         "5120")
        self.assertEqual(timeline.fps, 25.0)
        self.assertEqual([t.properties["TransitionDuration"]
                          for t in timeline.transitions], [12, 12])
        self.assertTrue(all(i.graph.GetLUT(1) == LUT.relative
                            for i in video))
        texts = self.log.texts()
        self.assertTrue(any("Cut 1: SHOT_0041.MP4 frames 75 to 284" in t
                            for t in texts), texts)
        self.assertTrue(any("Color file" in t and "3 clips" in t
                            for t in texts), texts)
        self.assertEqual(self.resolve.started_jobs, [])

    def test_name_is_unique_and_existing_timeline_untouched(self):
        pool = self.project.media_pool
        old = pool.CreateEmptyTimeline(NAME)
        pool.AppendToTimeline([{"mediaPoolItem": self.clips[1]}])
        before = [(i.source_start, i.source_end) for i in old.all_items()]
        result = self.adapter.build(self.three_cuts(), self.options())
        self.assertEqual(result.timeline_name, NAME + " (2)")
        self.assertEqual([(i.source_start, i.source_end)
                          for i in old.all_items()], before)
        self.assertEqual(old.transitions, [])

    def test_new_timeline_made_current_before_anything_is_added(self):
        pool = self.project.media_pool
        users = pool.CreateEmptyTimeline("Timeline 1")
        self.resolve.create_sets_current = False
        self.adapter.build(self.three_cuts(), self.options())
        self.assertEqual(users.all_items(), [])
        self.assertEqual(len(self.timeline().tracks["video"][0]), 3)

    def test_current_timeline_that_will_not_change_stops_the_build(self):
        pool = self.project.media_pool
        users = pool.CreateEmptyTimeline("Timeline 1")
        self.resolve.create_sets_current = False
        self.resolve.failures["Project.SetCurrentTimeline"] = False
        result = self.adapter.build(self.three_cuts(), self.options())
        self.assertFalse(result.report.render_allowed())
        self.assertEqual(users.all_items(), [])
        self.assertEqual(calls_named(self.resolve, "MediaPool",
                                     "AppendToTimeline"), [])

    def test_render_starts_only_its_own_job(self):
        with TempDir() as out:
            result = self.adapter.build(self.three_cuts(), self.options(
                render=True, preset="Sample Video", output_folder=out))
            settings_sent = self.project.render_settings
        self.assertTrue(result.job_id)
        self.assertEqual(self.resolve.started_jobs, [[result.job_id]])
        self.assertEqual(self.project.loaded_preset, "Sample Video")
        self.assertEqual(settings_sent["TargetDir"], out)
        self.assertEqual(settings_sent["CustomName"], NAME)
        # Resolve 21.2.0.6 refuses this key for mp4/mov presets.
        self.assertNotIn("ReplaceExistingFilesInPlace", settings_sent)
        self.assertTrue(any(result.job_id in t for t in self.log.texts()))
        first = self.adapter.render_progress(result.job_id)
        self.assertEqual((first.state, first.percent),
                         ("Ready for background render", 0))
        self.assertFalse(first.done or first.failed)
        second = self.adapter.render_progress(result.job_id)
        self.assertEqual((second.state, second.percent), ("Rendering", 40))
        self.assertFalse(second.done)
        last = self.adapter.render_progress(result.job_id)
        self.assertTrue(last.done)
        self.assertFalse(last.failed)

    def test_cut_list_is_locked_for_the_whole_build(self):
        # Nothing can change the list while it is being built.
        lst = self.three_cuts()
        refused = []

        def graph_lut(item, **kwargs):
            try:
                lst.trim(0, end=280)
            except cl.CutListBusy:
                refused.append(True)
            return item._luts.get(kwargs["nodeIndex"], "")

        self.resolve.failures["Graph.GetLUT"] = graph_lut
        self.adapter.build(lst, self.options())
        self.assertTrue(refused)
        self.assertFalse(lst.locked)
        self.assertEqual(lst.cuts[0].end, 285)

    def test_render_name_is_unique_whatever_the_file_type(self):
        # A photo preset writes stills; any file with the name counts.
        with TempDir() as out:
            with open(os.path.join(out, NAME + ".png"), "w") as handle:
                handle.write("old")
            self.adapter.build(self.three_cuts(), self.options(
                render=True, preset="Sample Still", output_folder=out))
            self.assertEqual(self.project.render_settings["CustomName"],
                             NAME + " (2)")

    def test_render_name_never_replaces_a_file(self):
        with TempDir() as out:
            with open(os.path.join(out, NAME + ".mp4"), "w") as handle:
                handle.write("old")
            self.adapter.build(self.three_cuts(), self.options(
                render=True, preset="Sample Video", output_folder=out))
            self.assertEqual(self.project.render_settings["CustomName"],
                             NAME + " (2)")


class RefusedBeforeResolveTests(BuildCase):
    def test_cut_list_with_problems_changes_nothing(self):
        bad = self.three_cuts(frames=25)
        with self.assertRaises(AdapterError) as caught:
            self.adapter.build(bad, self.options())
        self.assertIn("between 10 and 20", str(caught.exception))
        self.assertEqual(self.project.timelines, [])

    def test_missing_preset_or_folder_refused_before_building(self):
        with self.assertRaises(AdapterError):
            self.adapter.build(self.three_cuts(), self.options(
                render=True, preset="Missing", output_folder="X:\\out"))
        with self.assertRaises(AdapterError):
            self.adapter.build(self.three_cuts(), self.options(
                render=True, preset="Sample Video", output_folder=None))
        self.assertEqual(self.project.timelines, [])

    def test_no_preset_chosen_says_so_plainly(self):
        # No "The render preset None ..." message.
        with TempDir() as out:
            with self.assertRaises(AdapterError) as caught:
                self.adapter.build(self.three_cuts(), self.options(
                    render=True, preset=None, output_folder=out))
        self.assertIn("Choose a render preset", str(caught.exception))
        self.assertNotIn("None", str(caught.exception))

    def test_render_running_elsewhere_refused_before_building(self):
        self.resolve.rendering_elsewhere = True
        with TempDir() as out:
            with self.assertRaises(AdapterError) as caught:
                self.adapter.build(self.three_cuts(), self.options(
                    render=True, preset="Sample Video", output_folder=out))
        self.assertIn("already rendering", str(caught.exception))
        self.assertEqual(self.project.timelines, [])


class TransitionFailureTests(BuildCase):
    def test_unknown_transition_marked_not_working_and_no_render(self):
        broken = TransitionRef("Invented Whip", "fusion")
        self.adapter.installed = [broken]
        with TempDir() as out:
            result = self.adapter.build(
                self.three_cuts(transition=broken),
                self.options(render=True, preset="Sample Video",
                             output_folder=out))
        self.assertFalse(result.report.render_allowed())
        self.assertIsNone(result.job_id)
        self.assertEqual(self.resolve.started_jobs, [])
        self.assertFalse(self.adapter.registry.is_working(broken))
        self.assertNotIn(broken, self.adapter.available_transitions())
        warnings = " ".join(self.log.texts("warning"))
        self.assertIn("Invented Whip", warnings)
        self.assertIn(NAME, warnings)
        self.assertIn("incomplete", warnings)

    def test_wrong_read_back_is_removed_and_marked(self):
        slide = TransitionRef("Slide", "fusion")
        self.adapter.installed = [slide]
        self.resolve.readback_override["Slide"] = "Cross Dissolve"
        result = self.adapter.build(self.three_cuts(transition=slide),
                                    self.options())
        self.assertFalse(result.report.render_allowed())
        self.assertEqual(self.timeline().transitions, [])
        self.assertFalse(self.adapter.registry.is_working(slide))

    def test_second_candidate_name_is_tried_and_remembered(self):
        slide = TransitionRef("Invented Slide", "fusion",
                              candidates=("Invented Slide", "Slide"))
        self.adapter.installed = [slide]
        result = self.adapter.build(self.three_cuts(transition=slide),
                                    self.options())
        self.assertTrue(result.report.render_allowed())
        self.assertEqual(self.adapter.working_name(slide), "Slide")
        types = [c[2][0]["type"] for c in calls_named(
            self.resolve, "TimelineItem", "AddTransition")]
        self.assertEqual(types, ["Invented Slide", "Slide", "Slide"])


class DipToColorTests(BuildCase):
    """Resolve's type name is "Dip To Color Dissolve" (case sensitive)."""

    def test_untouched_default_settings_build_with_dip_to_color(self):
        defaults = settings(ticked_builtins=list(tr.DEFAULT_TICKED))
        self.assertIn("Dip To Color Dissolve", defaults.ticked_builtins)
        uids = [self.facts[name].uid
                for name in ("SHOT_0041.MP4", "SHOT_0044.MP4")]
        made = self.adapter.plan_cuts(defaults.cut_mode, uids, defaults)
        names = [j.transition.name for j in made.cut_list.joins
                 if j.transition]
        self.assertIn("Dip To Color Dissolve", names)
        result = self.adapter.build(made.cut_list, BuildOptions(
            limits=made.limits, lut=LUT))
        self.assertTrue(result.report.render_allowed(),
                        [(s.name, s.ok, s.detail)
                         for s in result.report.steps])
        types = [c[2][0]["type"] for c in calls_named(
            self.resolve, "TimelineItem", "AddTransition")]
        self.assertIn("Dip To Color Dissolve", types)
        self.assertNotIn("Dip to Color Dissolve", types)
        dip = [r for r in BUILT_INS if r.name == "Dip To Color Dissolve"]
        self.assertEqual(len(dip), 1)
        self.assertTrue(self.adapter.registry.is_working(dip[0]))


class LinkedSoundTests(BuildCase):
    """AppendToTimeline returns only the video item (21.2.0.6)."""

    def setUp(self):
        super().setUp()
        self.resolve, self.project, self.clips = make_world(extra_clips=[
            clip_props("TALK.MP4", 3000, kind="Video + Audio",
                       res="1920x1080")])
        self.adapter, self.log = make_adapter(self.resolve)
        self.facts = {f.name: f for f in self.adapter.list_clips()}

    def talk_cuts(self):
        return cl.CutList([self.cut("TALK.MP4", 100, 600),
                           self.cut("TALK.MP4", 900, 1400)],
                          [cl.Join(CROSS, 12)])

    def test_sound_of_the_placed_cuts_is_recorded_as_added(self):
        cuts = self.talk_cuts()
        result = self.adapter.build(cuts, BuildOptions(
            limits=self.adapter.limits_for(cuts, settings()), lut=LUT))
        timeline = self.timeline(result.timeline_name)
        audio = timeline.tracks["audio"][0]
        self.assertEqual(len(audio), 2)
        self.assertTrue(all(i.uid in self.adapter.added_ids for i in audio))

    def test_linked_items_that_were_already_there_are_not_recorded(self):
        old = self.project.media_pool.CreateEmptyTimeline("Theirs")
        theirs = self.project.media_pool.AppendToTimeline(
            [{"mediaPoolItem": self.clips[2]}])[0].GetLinkedItems()[0]
        self.resolve.failures["TimelineItem.GetLinkedItems"] = \
            lambda item: list(item.linked) + [theirs]
        cuts = self.talk_cuts()
        self.adapter.build(cuts, BuildOptions(
            limits=self.adapter.limits_for(cuts, settings()), lut=LUT))
        self.assertNotIn(theirs.GetUniqueId(), self.adapter.added_ids)
        self.assertTrue(old.all_items())


class FailedStepBlocksRenderTests(BuildCase):
    FAILURES = {
        "Timeline.SetSettings": False,
        "Timeline.GetSettings": {"timelineResolutionWidth": "1920",
                                 "timelineResolutionHeight": "1080",
                                 "timelineFrameRate": 25.0},
        "MediaPool.AppendToTimeline": [],
        "Project.GetCurrentTimeline": None,
        "Timeline.GetItemListInTrack": None,
        "TimelineItem.GetLeftOffset": -1,
        "TimelineItem.GetDuration": -1,
        "Project.GetRenderJobList": [],
        "TimelineItem.AddTransition": None,
        "TimelineItem.GetProperties": {},
        "Project.RefreshLUTList": False,
        "Graph.SetLUT": False,
        "Graph.GetLUT": "",
        "TimelineItem.GetNodeGraph": None,
        "Project.LoadRenderPreset": False,
        "Project.SetRenderSettings": False,
        "Project.AddRenderJob": "",
        "Project.GetRenderJobStatus": {},
        "Project.StartRendering": False,
    }

    def test_no_render_after_any_failed_step(self):
        for key, value in self.FAILURES.items():
            with self.subTest(failing=key):
                self.setUp()
                self.resolve.failures[key] = value
                with TempDir() as out:
                    result = self.adapter.build(
                        self.three_cuts(),
                        self.options(render=True, preset="Sample Video",
                                     output_folder=out))
                self.assertIsNone(result.job_id)
                started = [j for j in self.resolve.started_jobs]
                if key != "Project.StartRendering":
                    self.assertEqual(started, [], key)
                self.assertTrue(self.log.texts("warning"), key)

    def test_transition_length_that_reads_back_wrong_blocks_render(self):
        self.resolve.failures["TimelineItem.GetProperties"] = {
            "TransitionType": "Cross Dissolve", "TransitionDuration": 99}
        with TempDir() as out:
            result = self.adapter.build(self.three_cuts(), self.options(
                render=True, preset="Sample Video", output_folder=out))
        self.assertIsNone(result.job_id)
        self.assertFalse(result.report.render_allowed())
        self.assertEqual(self.resolve.started_jobs, [])
        # The working check keys on the type only: the transition stays
        # choosable.
        self.assertTrue(self.adapter.registry.is_working(CROSS))
        self.assertTrue(any("99" in t for t in self.log.texts("warning")))

    def test_resolve_dropping_mid_build_names_the_timeline(self):
        def gone(item, **kwargs):
            raise RuntimeError("connection reset")

        self.resolve.failures["Graph.GetLUT"] = gone
        with TempDir() as out:
            with self.assertRaises(AdapterError):
                self.adapter.build(self.three_cuts(), self.options(
                    render=True, preset="Sample Video", output_folder=out))
        self.assertEqual(self.resolve.started_jobs, [])
        warnings = " ".join(self.log.texts("warning"))
        self.assertIn(NAME, warnings)
        self.assertIn("incomplete", warnings)

    def test_no_lut_chosen_applies_none_and_renders(self):
        with TempDir() as out:
            result = self.adapter.build(self.three_cuts(), self.options(
                lut=None, render=True, preset="Sample Video",
                output_folder=out))
        self.assertTrue(result.report.render_allowed())
        self.assertIsNotNone(result.job_id)
        self.assertTrue(any("no color file" in t.lower() and
                            "applied" in t.lower()
                            for t in self.log.texts()))
        self.assertFalse(any("color file" in t.lower()
                             for t in self.log.texts("warning")))


class MixedRateBuildTests(BuildCase):
    def test_transition_length_in_timeline_frames_on_fast_clip(self):
        # 25 fps timeline (first cut's clip); the 50 fps clip keeps 30
        # source frames after its cut: enough for 15 timeline frames.
        lst = cl.CutList([self.cut("SHOT_0041.MP4", 75, 285),
                          self.cut("FAST.MP4", 2700, 2970),
                          self.cut("SHOT_0044.MP4", 150, 355)],
                         [cl.Join(CROSS, 20), cl.Join(CROSS, 20)])
        limits = self.adapter.limits_for(lst, settings())
        self.assertEqual(limits.timeline_fps, 25.0)
        # 20 timeline frames need 20 source frames of FAST each side: ok.
        result = self.adapter.build(lst, self.options(limits=limits))
        self.assertTrue(result.report.render_allowed())
        fast = self.timeline().tracks["video"][0][1]
        self.assertEqual(fast.GetDuration(), 135)

    def test_too_few_fast_frames_refused_before_resolve(self):
        lst = cl.CutList([self.cut("SHOT_0041.MP4", 75, 285),
                          self.cut("FAST.MP4", 2700, 2985),
                          self.cut("SHOT_0044.MP4", 150, 355)],
                         [cl.Join(CROSS, 20), cl.Join(CROSS, 20)])
        limits = self.adapter.limits_for(lst, settings(handle_frames=10))
        with self.assertRaises(AdapterError):
            self.adapter.build(lst, self.options(limits=limits))
        self.assertEqual(self.project.timelines, [])

    def test_timeline_rate_that_reads_back_wrong_fails_format(self):
        self.resolve.failures["Timeline.GetSettings"] = {
            "timelineResolutionWidth": "5120",
            "timelineResolutionHeight": "2880", "timelineFrameRate": 30.0}
        result = self.adapter.build(self.three_cuts(), self.options())
        self.assertFalse(result.report.render_allowed())
        self.assertEqual(calls_named(self.resolve, "MediaPool",
                                     "AppendToTimeline"), [])


if __name__ == "__main__":
    unittest.main()
