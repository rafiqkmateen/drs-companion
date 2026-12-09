"""The four fixes from the Resolve 21.2.0.6 trial.

1. Bring in a folder: ImportMedia gets a plain list of paths.
2. 59.94 drone footage builds a 59.94 timeline, and the project frame rate
   is only ever set on a project this app made, with no timelines yet.
3. Cuts come out at the asked length (endFrame excluded); the check reads
   GetLeftOffset and GetDuration, not GetSourceStartFrame.
4. An export never replaces a file and only its own checked job starts.
"""

import os
import unittest

from drs_companion.adapter.resolve_adapter import AdapterError, BuildOptions
from drs_companion.logic import cutlist as cl
from drs_companion.logic import naming
from drs_companion.testing import fake_resolve as fk
from tests.fake_world import (LUT, calls_named, clip_props, make_adapter,
                              make_world, settings)
from tests.helpers import TempDir, write_file

NAME = "DRS Drone Edit 2026-11-27 0914"
OUTPUT = NAME + "_V1-0001.mp4"


class FixCase(unittest.TestCase):
    def setUp(self):
        self.resolve, self.project, self.clips = make_world(extra_clips=[
            clip_props("FAST.MP4", 3000, fps=50.0),
            clip_props("SMOOTH.MP4", 3000, fps=59.94, res="3840x2160")])
        self.adapter, self.log = make_adapter(self.resolve)
        self.facts = {f.name: f for f in self.adapter.list_clips()}

    def tearDown(self):
        self.assertEqual(self.resolve.refusals, [])

    def cut(self, name, start, end, facts=None):
        f = (facts or self.facts)[name]
        return cl.Cut(f.uid, f.name, start, end, f.fps, f.frames)

    def plain_cuts(self):
        return cl.CutList([self.cut("SHOT_0041.MP4", 75, 285),
                           self.cut("SHOT_0044.MP4", 150, 355)])

    def options(self, lst, **changes):
        values = dict(limits=self.adapter.limits_for(lst, settings()),
                      lut=LUT, render=False)
        values.update(changes)
        return BuildOptions(**values)

    def built(self, name=NAME):
        return [t for t in self.project.timelines if t.name == name][0]

    def set_setting_calls(self):
        return calls_named(self.resolve, "Project", "SetSetting")


class ImportFolderTests(FixCase):
    def test_folder_import_sends_plain_paths_and_brings_files_in(self):
        with TempDir() as folder:
            a = write_file(os.path.join(folder, "SHOT_0100.MP4"), "v")
            b = write_file(os.path.join(folder, "SHOT_0101.JPG"), "p")
            self.resolve.importable.update({a, b})
            made = self.adapter.import_folder(folder).count
        self.assertEqual(made, 2)
        sent = calls_named(self.resolve, "MediaPool", "ImportMedia")
        self.assertEqual(sent[-1][2], ([a, b],))
        self.assertFalse(any("could not be imported" in t
                             for t in self.log.texts()))


class ProjectRateTests(FixCase):
    def fresh_project_with(self, fps=59.94, frames=3000):
        """Make a project with the app and put one clip in its bin."""
        self.adapter.create_project("Drone Day")
        project = self.resolve.project_manager.projects["Drone Day"]
        project.media_pool.current_folder.add_clip(fk.FakeMediaPoolItem(
            self.resolve, clip_props("SHOT_0200.MP4", frames, fps=fps,
                                     res="3840x2160")))
        facts = {f.name: f for f in self.adapter.list_clips()}
        return project, facts

    def test_59_94_build_in_app_made_project_gives_59_94_timeline(self):
        project, facts = self.fresh_project_with()
        # 154 is a start Resolve's GetSourceStartFrame reads one low.
        lst = cl.CutList([self.cut("SHOT_0200.MP4", 154, 454, facts),
                          self.cut("SHOT_0200.MP4", 900, 1200, facts)])
        result = self.adapter.build(lst, self.options(lst))
        self.assertTrue(result.report.render_allowed(),
                        result.report.incomplete_message())
        self.assertEqual(self.set_setting_calls()[0][2],
                         ("timelineFrameRate", "59.94"))
        self.assertEqual(len(self.set_setting_calls()), 1)
        timeline = [t for t in project.timelines if t.name == NAME][0]
        self.assertAlmostEqual(timeline.fps, 59.94)
        sent = calls_named(self.resolve, "Timeline", "SetSettings")
        self.assertEqual(set(sent[-1][2][0]), {
            "useCustomSettings", "timelineResolutionWidth",
            "timelineResolutionHeight"})
        self.assertEqual(timeline.GetSettings()["timelineResolutionWidth"],
                         "3840")
        self.assertEqual([i.GetDuration() for i in
                          timeline.tracks["video"][0]], [300, 300])

    def test_rate_never_set_on_a_project_the_app_did_not_make(self):
        lst = cl.CutList([self.cut("SMOOTH.MP4", 154, 454)])
        with self.assertRaises(AdapterError) as caught:
            self.adapter.build(lst, self.options(lst))
        text = str(caught.exception)
        self.assertIn("Nothing was made", text)
        self.assertIn("new project", text)
        self.assertEqual(self.set_setting_calls(), [])
        self.assertEqual(self.project.timelines, [])
        self.assertEqual(self.project.frame_rate, 25.0)

    def test_rate_never_set_on_an_app_project_that_has_timelines(self):
        project, facts = self.fresh_project_with()
        project.media_pool.CreateEmptyTimeline("Timeline 1")
        lst = cl.CutList([self.cut("SHOT_0200.MP4", 154, 454, facts)])
        with self.assertRaises(AdapterError):
            self.adapter.build(lst, self.options(lst))
        self.assertEqual(self.set_setting_calls(), [])
        self.assertEqual([t.name for t in project.timelines],
                         ["Timeline 1"])
        self.assertEqual(project.frame_rate, 24.0)

    def test_rate_that_does_not_read_back_refuses_the_build(self):
        project, facts = self.fresh_project_with()
        self.resolve.failures["Project.SetSetting"] = True  # no change
        lst = cl.CutList([self.cut("SHOT_0200.MP4", 154, 454, facts)])
        with self.assertRaises(AdapterError) as caught:
            self.adapter.build(lst, self.options(lst))
        self.assertIn("Nothing was made", str(caught.exception))
        self.assertEqual(project.timelines, [])

    def test_refused_cut_list_changes_no_rate(self):
        project, facts = self.fresh_project_with()
        bad = cl.CutList([self.cut("SHOT_0200.MP4", 0, 300, facts)])
        with self.assertRaises(AdapterError):
            self.adapter.build(bad, self.options(bad))  # no handle frames
        self.assertEqual(self.set_setting_calls(), [])
        self.assertEqual(project.frame_rate, 24.0)
        self.assertEqual(project.timelines, [])

    def test_refused_render_check_changes_no_rate(self):
        project, facts = self.fresh_project_with()
        lst = cl.CutList([self.cut("SHOT_0200.MP4", 154, 454, facts)])
        with self.assertRaises(AdapterError):
            self.adapter.build(lst, self.options(
                lst, render=True, preset="Missing", output_folder="X:\\o"))
        self.assertEqual(self.set_setting_calls(), [])
        self.assertEqual(project.timelines, [])

    def test_whole_rate_mismatch_carries_on_without_project_change(self):
        lst = cl.CutList([self.cut("FAST.MP4", 300, 600)])
        result = self.adapter.build(lst, self.options(lst))
        self.assertTrue(result.report.render_allowed(),
                        result.report.incomplete_message())
        self.assertEqual(self.set_setting_calls(), [])
        self.assertEqual(self.built().fps, 50.0)
        sent = calls_named(self.resolve, "Timeline", "SetSettings")
        self.assertEqual(sent[-1][2][0]["timelineFrameRate"], "50")

    def test_matching_rate_changes_nothing_and_sends_size_only(self):
        lst = self.plain_cuts()
        self.adapter.build(lst, self.options(lst))
        self.assertEqual(self.set_setting_calls(), [])
        sent = calls_named(self.resolve, "Timeline", "SetSettings")
        self.assertNotIn("timelineFrameRate", sent[-1][2][0])

    def test_format_judged_by_read_back_not_return_value(self):
        def applied_but_false(timeline, settings):
            timeline.settings.update(settings)
            return False

        self.resolve.failures["Timeline.SetSettings"] = applied_but_false
        lst = self.plain_cuts()
        result = self.adapter.build(lst, self.options(lst))
        self.assertTrue(result.report.render_allowed(),
                        result.report.incomplete_message())


class CutLengthTests(FixCase):
    def test_cuts_are_placed_at_the_asked_length(self):
        lst = self.plain_cuts()
        result = self.adapter.build(lst, self.options(lst))
        self.assertTrue(result.report.render_allowed(),
                        result.report.incomplete_message())
        video = self.built().tracks["video"][0]
        self.assertEqual([i.GetDuration() for i in video], [210, 205])
        self.assertEqual([(i.source_start, i.source_end + 1)
                          for i in video], [(75, 285), (150, 355)])

    def test_start_that_reads_one_low_still_passes(self):
        def one_low(item, **kwargs):
            return item.source_start - 1

        self.resolve.failures["TimelineItem.GetSourceStartFrame"] = one_low
        self.resolve.failures["TimelineItem.GetSourceEndFrame"] = -1
        lst = self.plain_cuts()
        result = self.adapter.build(lst, self.options(lst))
        self.assertTrue(result.report.render_allowed(),
                        result.report.incomplete_message())

    def test_wrong_length_still_fails(self):
        def short(item, **kwargs):
            return item.duration - 1

        self.resolve.failures["TimelineItem.GetDuration"] = short
        with TempDir() as out:
            lst = self.plain_cuts()
            result = self.adapter.build(lst, self.options(
                lst, render=True, preset="Sample Video", output_folder=out))
        self.assertFalse(result.report.render_allowed())
        self.assertIsNone(result.job_id)
        self.assertEqual(self.resolve.started_jobs, [])

    def test_wrong_start_still_fails(self):
        def late(item, **kwargs):
            return item.source_start + 1

        self.resolve.failures["TimelineItem.GetLeftOffset"] = late
        lst = self.plain_cuts()
        result = self.adapter.build(lst, self.options(lst))
        self.assertFalse(result.report.render_allowed())

    def test_other_rate_cut_allows_one_frame_off_but_not_two(self):
        lst = cl.CutList([self.cut("SHOT_0041.MP4", 75, 285),
                          self.cut("FAST.MP4", 301, 602)])
        for off, ok in ((1, True), (2, False)):
            with self.subTest(off=off):
                self.setUp()

                def drift(item, off=off, **kwargs):
                    extra = off if item.clip.fps == 50.0 else 0
                    return item.duration + extra

                self.resolve.failures["TimelineItem.GetDuration"] = drift
                lst = cl.CutList([self.cut("SHOT_0041.MP4", 75, 285),
                                  self.cut("FAST.MP4", 301, 602)])
                result = self.adapter.build(lst, self.options(lst))
                self.assertEqual(result.report.render_allowed(), ok)


class RenderNameTests(unittest.TestCase):
    def test_name_inside_any_file_name_is_taken_ignoring_case(self):
        with TempDir() as root:
            write_file(os.path.join(root, "coast_v1-0001.MP4"))
            write_file(os.path.join(root, "V1-0001_Harbour_00000000.tif"))
            self.assertEqual(naming.unique_render_name(root, "Coast"),
                             "Coast (2)")
            self.assertEqual(naming.unique_render_name(root, "Harbour"),
                             "Harbour (2)")
            self.assertEqual(naming.unique_render_name(root, "Other"),
                             "Other")

    def test_extensions_filter_still_applies(self):
        with TempDir() as root:
            write_file(os.path.join(root, "Coast_V1-0001.txt"))
            self.assertEqual(naming.unique_render_name(
                root, "Coast", (".mp4", ".mov")), "Coast")
            self.assertEqual(naming.unique_render_name(
                root, "Coast", (".txt",)), "Coast (2)")

    def test_names_already_tried_count_as_taken(self):
        with TempDir() as root:
            self.assertEqual(naming.unique_render_name(
                root, "Coast", also_taken=["Coast", "Coast (2)"]),
                "Coast (3)")


class RenderTests(FixCase):
    def render(self, out):
        lst = self.plain_cuts()
        return self.adapter.build(lst, self.options(
            lst, render=True, preset="Sample Video", output_folder=out))

    def finish(self, job):
        for _ in range(5):
            if self.adapter.render_progress(job).done:
                return True
        return False

    def test_render_never_replaces_an_existing_file(self):
        with TempDir() as out:
            old = write_file(os.path.join(out, OUTPUT),
                             binary=b"the person's own film")
            result = self.render(out)
            self.assertTrue(result.job_id, self.log.texts())
            self.assertTrue(self.finish(result.job_id))
            with open(old, "rb") as handle:
                self.assertEqual(handle.read(), b"the person's own film")
            self.assertEqual(sorted(os.listdir(out)), sorted(
                [OUTPUT, NAME + " (2)_V1-0001.mp4"]))
        self.assertTrue(any(NAME + " (2)_V1-0001.mp4" in t
                            for t in self.log.texts("good")),
                        self.log.texts())

    def test_video_render_settings_leave_out_the_replace_key(self):
        with TempDir() as out:
            result = self.render(out)
        self.assertTrue(result.job_id)
        sent = calls_named(self.resolve, "Project", "SetRenderSettings")
        self.assertNotIn("ReplaceExistingFilesInPlace", sent[-1][2][0])

    def jobs_reported_as(self, change):
        """Make GetRenderJobList report jobs through ``change``."""
        real = fk.FakeProject.GetRenderJobList.__wrapped__
        self.reads = 0

        def report(project, **kwargs):
            self.reads += 1
            return [change(dict(j), self.reads)
                    for j in real(project)]

        self.resolve.failures["Project.GetRenderJobList"] = report

    def test_job_writing_over_a_file_is_deleted_and_next_name_tried(self):
        with TempDir() as out:
            write_file(os.path.join(out, "Surprise.mp4"), "keep")
            self.project.media_pool.CreateEmptyTimeline("Timeline 1")
            others = self.project.AddRenderJob()  # not the app's job
            # The person goes back to the Edit page (Deliver page builds
            # wait for their own job).
            self.resolve.page = "edit"

            def first_clashes(job, reads):
                if reads == 1 and job["JobId"] != others:
                    job["OutputFilename"] = "Surprise.mp4"
                return job

            self.jobs_reported_as(first_clashes)
            result = self.render(out)
            added = calls_named(self.resolve, "Project", "AddRenderJob")
            self.assertTrue(result.job_id)
            self.assertEqual(len(self.resolve.deleted_jobs), 1)
            self.assertNotIn(others, self.resolve.deleted_jobs)
            self.assertNotIn(result.job_id, self.resolve.deleted_jobs)
            self.assertEqual(self.resolve.started_jobs, [[result.job_id]])
            self.assertIn(others, self.project.jobs)
            self.assertEqual(len(added), 3)  # others + two tries
            names = [c[2][0]["CustomName"] for c in calls_named(
                self.resolve, "Project", "SetRenderSettings")]
            self.assertEqual(names, [NAME, NAME + " (2)"])

    def test_gives_up_after_five_tries(self):
        with TempDir() as out:
            write_file(os.path.join(out, "Surprise.mp4"), "keep")

            def always(job, reads):
                job["OutputFilename"] = "Surprise.mp4"
                return job

            self.jobs_reported_as(always)
            result = self.render(out)
        self.assertIsNone(result.job_id)
        self.assertEqual(len(self.resolve.deleted_jobs), 5)
        self.assertEqual(self.resolve.started_jobs, [])
        self.assertEqual(self.project.jobs, {})
        self.assertFalse(result.report.render_allowed())

    def test_wrong_folder_deletes_only_that_job_and_stops(self):
        with TempDir() as out:
            self.project.media_pool.CreateEmptyTimeline("Timeline 1")
            others = self.project.AddRenderJob()  # not the app's job
            self.resolve.page = "edit"  # as above

            def elsewhere(job, reads):
                if job["JobId"] != others:
                    job["TargetDir"] = "X:\\somewhere else"
                return job

            self.jobs_reported_as(elsewhere)
            result = self.render(out)
        self.assertIsNone(result.job_id)
        self.assertEqual(len(self.resolve.deleted_jobs), 1)
        self.assertNotIn(others, self.resolve.deleted_jobs)
        self.assertIn(others, self.project.jobs)
        self.assertEqual(self.resolve.started_jobs, [])
        self.assertTrue(any("folder" in t
                            for t in self.log.texts("warning")))

    def test_unlisted_job_is_deleted_and_nothing_starts(self):
        self.resolve.failures["Project.GetRenderJobList"] = []
        with TempDir() as out:
            result = self.render(out)
        self.assertIsNone(result.job_id)
        self.assertEqual(len(self.resolve.deleted_jobs), 1)
        self.assertEqual(self.resolve.started_jobs, [])

    def test_job_without_file_name_is_deleted_and_nothing_starts(self):
        def nameless(job, reads):
            job.pop("OutputFilename")
            return job

        self.jobs_reported_as(nameless)
        with TempDir() as out:
            result = self.render(out)
        self.assertIsNone(result.job_id)
        self.assertEqual(len(self.resolve.deleted_jobs), 1)
        self.assertEqual(self.resolve.started_jobs, [])

    def test_refused_delete_stops_and_says_so(self):
        self.resolve.failures["Project.DeleteRenderJob"] = False

        def elsewhere(job, reads):
            job["TargetDir"] = "X:\\somewhere else"
            return job

        self.jobs_reported_as(elsewhere)
        with TempDir() as out:
            result = self.render(out)
        self.assertIsNone(result.job_id)
        self.assertEqual(self.resolve.started_jobs, [])
        self.assertEqual(len(calls_named(self.resolve, "Project",
                                         "AddRenderJob")), 1)
        self.assertTrue(any("could not be removed" in t
                            for t in self.log.texts("warning")),
                        self.log.texts("warning"))


class PresetReloadTests(FixCase):
    """Loading the already-selected preset re-applies nothing (21.2.0.6)."""

    def test_fake_same_preset_reload_keeps_timeline_size(self):
        pool = self.project.media_pool
        pool.CreateEmptyTimeline("A")
        self.assertTrue(self.project.LoadRenderPreset("Sample Video"))
        self.assertEqual(self.project.render_size(), (5120, 2880))
        pool.CreateEmptyTimeline("B")  # made current: size follows it
        self.assertTrue(self.project.LoadRenderPreset("Sample Video"))
        self.assertEqual(self.project.render_size(), (1920, 1080))
        self.project.LoadRenderPreset("H.264 Master")
        self.project.LoadRenderPreset("Sample Video")
        self.assertEqual(self.project.render_size(), (5120, 2880))

    def job_size(self, job):
        info = [j for j in self.project.GetRenderJobList()
                if j["JobId"] == job][0]
        return info["FormatWidth"], info["FormatHeight"]

    def test_second_render_on_other_size_gets_the_preset_size(self):
        self.project.media_pool.current_folder.add_clip(
            fk.FakeMediaPoolItem(self.resolve, clip_props(
                "UHD.MP4", 3000, res="3840x2160")))
        facts = {f.name: f for f in self.adapter.list_clips()}
        with TempDir() as out:
            first = self.plain_cuts()
            one = self.adapter.build(first, self.options(
                first, render=True, preset="Sample Video",
                output_folder=out))
            # Back to the Edit page by hand: builds on the Deliver page
            # are a separate job that waits.
            self.resolve.page = "edit"
            second = cl.CutList([self.cut("UHD.MP4", 300, 600, facts)])
            two = self.adapter.build(second, self.options(
                second, render=True, preset="Sample Video",
                output_folder=out))
        self.assertTrue(one.job_id and two.job_id, self.log.texts())
        self.assertEqual(self.job_size(one.job_id), (5120, 2880))
        self.assertEqual(self.job_size(two.job_id), (5120, 2880))
        loads = [c[2][0] for c in calls_named(self.resolve, "Project",
                                              "LoadRenderPreset")]
        self.assertEqual(loads, ["H.264 Master", "Sample Video"] * 2)

    def test_chosen_preset_is_the_last_one_loaded(self):
        with TempDir() as out:
            lst = self.plain_cuts()
            result = self.adapter.build(lst, self.options(
                lst, render=True, preset="H.264 Master",
                output_folder=out))
        self.assertTrue(result.job_id)
        loads = [c[2][0] for c in calls_named(self.resolve, "Project",
                                              "LoadRenderPreset")]
        self.assertEqual(loads, ["Sample Video", "H.264 Master"])
        self.assertEqual(self.project.loaded_preset, "H.264 Master")

    def test_failed_stepping_stone_starts_nothing_and_warns(self):
        # 5k: the render could take the timeline's size, so it never starts.
        def only_chosen(project, presetName):
            if presetName != "Sample Video":
                return False
            project.loaded_preset = presetName
            return True

        self.resolve.failures["Project.LoadRenderPreset"] = only_chosen
        with TempDir() as out:
            lst = self.plain_cuts()
            result = self.adapter.build(lst, self.options(
                lst, render=True, preset="Sample Video",
                output_folder=out))
        self.assertIsNone(result.job_id)
        self.assertEqual(self.resolve.started_jobs, [])
        self.assertTrue(any("H.264 Master" in t
                            for t in self.log.texts("warning")),
                        self.log.texts("warning"))


if __name__ == "__main__":
    unittest.main()
