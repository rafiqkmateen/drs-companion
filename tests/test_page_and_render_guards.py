"""Edit page first, the never-replace guard on every render, own-job clean-up.

Job 2: every path that makes a timeline opens Resolve's Edit page first
(Resolve 21.2.0.6 refuses it on the Deliver page); when it will not open,
nothing is changed.
Job 3: every render path deletes its own new job and tries the next name
when the job's own file already exists.
5a, 5k: never-saved projects with render jobs, own jobs left by an error,
the "other" preset, whole render names.
"""

import os
import unittest

from drs_companion.adapter.finishing import finish
from drs_companion.adapter.resolve_adapter import AdapterError
from drs_companion.logic import cutlist as cl
from drs_companion.logic import finishing as fl
from drs_companion.logic import naming
from drs_companion.testing import fake_resolve as fk
from tests.fake_world import calls_named, clip_props
from tests.helpers import TempDir, write_file
from tests.test_adapter_fixes import FixCase
from tests.test_adapter_talking import TalkingCase
from tests.test_finishing import FinishCase


# The still render's preset, as the person would choose it.
STILL = {"render_photo": True, "preset": "Sample Still"}


def opened(resolve):
    return [c[2][0] for c in calls_named(resolve, "Resolve", "OpenPage")]


def names(resolve):
    return [c[1] for c in resolve.calls]


def stuck_on_deliver(fake, pageName):
    return True  # says yes, never switches


# ----- Job 2: the Edit page first --------------------------------------------

class DroneEditPageTests(FixCase):
    def build(self):
        lst = self.plain_cuts()
        return self.adapter.build(lst, self.options(lst))

    def test_build_on_the_deliver_page_opens_the_edit_page_first(self):
        self.resolve.page = "deliver"
        result = self.build()
        self.assertEqual(opened(self.resolve), ["edit"])
        calls = names(self.resolve)
        self.assertLess(calls.index("OpenPage"),
                        calls.index("CreateEmptyTimeline"))
        self.assertTrue(result.report.render_allowed(),
                        result.report.incomplete_message())

    def test_build_already_on_the_edit_page_switches_nothing(self):
        self.build()
        self.assertEqual(opened(self.resolve), [])

    def test_edit_page_that_will_not_open_changes_nothing(self):
        for failure in (False, stuck_on_deliver):
            with self.subTest(failure=failure):
                self.setUp()
                self.resolve.page = "deliver"
                self.resolve.failures["Resolve.OpenPage"] = failure
                with self.assertRaises(AdapterError) as caught:
                    self.build()
                text = str(caught.exception)
                self.assertIn("Edit page", text)
                self.assertIn("Nothing was changed", text)
                self.assertEqual(self.project.timelines, [])
                self.assertEqual(self.set_setting_calls(), [])

    def test_no_page_switch_while_resolve_renders(self):
        self.resolve.page = "deliver"
        self.resolve.rendering_elsewhere = True
        with self.assertRaises(AdapterError) as caught:
            self.build()
        self.assertIn("rendering", str(caught.exception))
        self.assertEqual(opened(self.resolve), [])
        self.assertEqual(self.project.timelines, [])


class TalkingEditPageTests(TalkingCase):
    def test_photo_render_refused_before_the_photo_is_saved(self):
        self.project.media_pool.CreateEmptyTimeline("Timeline 1")
        self.project.media_pool.AppendToTimeline(
            [{"mediaPoolItem": self.interview}])
        self.resolve.page = "deliver"
        self.resolve.failures["Resolve.OpenPage"] = False
        with TempDir() as out:
            with self.assertRaises(AdapterError) as caught:
                self.adapter.export_photo(out, **STILL)
            self.assertEqual(os.listdir(out), [])
        self.assertIn("Edit page", str(caught.exception))
        self.assertEqual(calls_named(self.resolve, "Timeline",
                                     "DuplicateTimeline"), [])
        self.assertEqual(self.project.jobs, {})


class TitleEditPageTests(FinishCase):
    def test_title_on_the_deliver_page_opens_the_edit_page(self):
        self.resolve.page = "deliver"
        result = self.run_finish(title="Coast")
        self.assertEqual(self.outcome(result, "title"), fl.DONE)
        self.assertEqual(opened(self.resolve), ["edit"])

    def test_title_refused_when_the_edit_page_will_not_open(self):
        self.resolve.page = "deliver"
        self.resolve.failures["Resolve.OpenPage"] = False
        count = len(self.resolve.calls)
        with self.assertRaises(AdapterError) as caught:
            self.run_finish(title="Coast", steady=True)
        self.assertIn("Edit page", str(caught.exception))
        made = [c for c in self.resolve.calls[count:]
                if c[1] in ("CreateEmptyTimeline", "Stabilize", "AddTrack")]
        self.assertEqual(made, [])
        self.assertEqual({t.uid for t in self.project.timelines},
                         self.before)


# ----- Job 3: the never-replace guard on every render path -------------------

class StillPhotoGuardTests(TalkingCase):
    def setUp(self):
        super().setUp()
        self.project.media_pool.CreateEmptyTimeline("Timeline 1")
        self.project.media_pool.AppendToTimeline(
            [{"mediaPoolItem": self.interview}])

    def clash(self, times):
        real = fk.FakeProject.GetRenderJobList.__wrapped__
        reads = []

        def report(fake):
            jobs = real(fake)
            reads.append(1)
            if len(reads) <= times:
                for job in jobs:
                    job["OutputFilename"] = "taken.png"
            return jobs
        self.resolve.failures["Project.GetRenderJobList"] = report

    def test_job_writing_over_a_file_is_deleted_and_next_name_tried(self):
        self.clash(1)
        with TempDir() as out:
            write_file(os.path.join(out, "taken.png"), "keep")
            result = self.adapter.export_photo(out, **STILL)
        self.assertTrue(result.job_id)
        self.assertEqual(len(self.resolve.deleted_jobs), 1)
        self.assertEqual(self.resolve.started_jobs, [[result.job_id]])
        self.assertEqual(list(self.project.jobs), [result.job_id])

    def test_gives_up_after_five_names_with_nothing_queued(self):
        self.clash(99)
        with TempDir() as out:
            write_file(os.path.join(out, "taken.png"), "keep")
            with self.assertRaises(AdapterError) as caught:
                self.adapter.export_photo(out, **STILL)
        self.assertIn("taken.png", str(caught.exception))
        self.assertEqual(len(self.resolve.deleted_jobs), 5)
        self.assertEqual(self.project.jobs, {})
        self.assertEqual(self.resolve.started_jobs, [])

    def test_persons_timeline_keeps_its_marks_after_the_still_render(self):
        # Seen on real DRS: switching back to the person's
        # timeline on the Deliver page gave it the copy's Out mark. The app
        # switches back from the Edit page instead.
        theirs = self.project.current_timeline
        before = theirs.GetMarkInOut()
        with TempDir() as out:
            result = self.adapter.export_photo(out, **STILL)
        self.assertTrue(result.job_id)
        self.assertIs(self.project.current_timeline, theirs)
        self.assertEqual(theirs.GetMarkInOut(), before)
        self.assertFalse(any("marks" in t for t in self.log.texts(
            "warning")), self.log.texts())

    def test_photo_start_refused_removes_the_own_job(self):
        self.resolve.failures["Project.StartRendering"] = False
        with TempDir() as out:
            with self.assertRaises(AdapterError):
                self.adapter.export_photo(out, **STILL)
        self.assertEqual(self.project.jobs, {})
        self.assertEqual(len(self.resolve.deleted_jobs), 1)

    def test_photo_not_switched_back_removes_the_own_job(self):
        theirs = self.project.current_timeline
        real = fk.FakeProject.SetCurrentTimeline.__wrapped__

        def refuse(fake, timeline):
            return False if timeline is theirs else real(fake, timeline)
        self.resolve.failures["Project.SetCurrentTimeline"] = refuse
        with TempDir() as out:
            with self.assertRaises(AdapterError):
                self.adapter.export_photo(out, **STILL)
        self.assertEqual(self.project.jobs, {})
        self.assertEqual(self.resolve.started_jobs, [])


# ----- 5a: a never-saved project holding render jobs is not empty ------------

class NeverSavedJobsTests(FixCase):
    def test_never_saved_project_with_only_a_render_job_is_refused(self):
        project = self.resolve.add_unsaved_project()
        project.jobs["their-job"] = {"JobStatus": "Ready"}
        project.job_info["their-job"] = {"JobId": "their-job"}
        with self.assertRaises(AdapterError) as caught:
            self.adapter.create_project("Harbour")
        self.assertIn("never been saved", str(caught.exception))
        self.assertEqual(calls_named(self.resolve, "ProjectManager",
                                     "CreateProject"), [])

    def test_unreadable_job_list_counts_as_not_empty(self):
        self.resolve.add_unsaved_project()
        self.resolve.failures["Project.GetRenderJobList"] = None
        with self.assertRaises(AdapterError):
            self.adapter.create_project("Harbour")


# ----- 5k: own jobs after an error, the other preset, whole names ------------

class RenderCleanUpTests(FixCase):
    def render(self, out):
        lst = self.plain_cuts()
        return self.adapter.build(lst, self.options(
            lst, render=True, preset="Sample Video", output_folder=out))

    def test_error_after_the_job_was_added_removes_the_own_job(self):
        def boom(fake, jobId):
            raise RuntimeError("bridge hiccup")
        self.resolve.failures["Project.GetRenderJobStatus"] = boom
        with TempDir() as out:
            with self.assertRaises(AdapterError):
                self.render(out)
        self.assertEqual(self.project.jobs, {})
        self.assertEqual(len(self.resolve.deleted_jobs), 1)
        self.assertEqual(self.resolve.started_jobs, [])

    def test_refused_start_removes_the_own_job(self):
        self.resolve.failures["Project.StartRendering"] = False
        with TempDir() as out:
            result = self.render(out)
        self.assertIsNone(result.job_id)
        self.assertEqual(self.project.jobs, {})
        self.assertEqual(len(self.resolve.deleted_jobs), 1)

    def test_other_preset_not_loading_starts_nothing_and_says_why(self):
        def only_chosen(project, presetName):
            if presetName != "Sample Video":
                return False
            project.loaded_preset = presetName
            return True
        self.resolve.failures["Project.LoadRenderPreset"] = only_chosen
        with TempDir() as out:
            result = self.render(out)
        self.assertIsNone(result.job_id)
        self.assertFalse(result.report.render_allowed())
        self.assertEqual(calls_named(self.resolve, "Project",
                                     "AddRenderJob"), [])
        self.assertTrue(any("H.264 Master" in t
                            for t in self.log.texts("warning")),
                        self.log.texts("warning"))

    def test_no_other_preset_starts_nothing_and_says_why(self):
        self.resolve.render_presets[:] = ["Sample Video"]
        with TempDir() as out:
            result = self.render(out)
        self.assertIsNone(result.job_id)
        self.assertEqual(calls_named(self.resolve, "Project",
                                     "AddRenderJob"), [])
        self.assertTrue(any("other render preset" in t
                            for t in self.log.texts("warning")),
                        self.log.texts("warning"))


class WholeRenderNameTests(unittest.TestCase):
    def test_a_name_inside_another_name_is_not_taken(self):
        with TempDir() as root:
            write_file(os.path.join(root, "Film (2)_V1-0001.mp4"))
            write_file(os.path.join(root, "Filmmaker_V1-0001.mp4"))
            write_file(os.path.join(root, "My Film_V1-0001.mp4"))
            self.assertEqual(naming.unique_render_name(root, "Film"), "Film")

    def test_resolves_own_file_forms_still_count_as_taken(self):
        for name in ("film_V1-0001.mp4", "V1-0001_Film_00000000.png",
                     "Film_00000000.png", "Film.mov",
                     # Seen live: a still render with no "_" before the frame.
                     "V1-0007_Film00000986.png", "Film00000986.png"):
            with self.subTest(name=name):
                with TempDir() as root:
                    write_file(os.path.join(root, name))
                    self.assertEqual(naming.unique_render_name(root, "Film"),
                                     "Film (2)")


if __name__ == "__main__":
    unittest.main()
