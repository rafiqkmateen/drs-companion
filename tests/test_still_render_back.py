"""After the extra still render, DRS is back on the person's timeline.

DRS shows the app's copy once its render starts (seen in a trial, a moment
after the start). Companion switches back after the start, through the Edit
page only (a switch on the Deliver page can change In and Out marks), and
again when the render ends if the copy is still shown. Once the render has
started nothing raises: a failed switch back only warns.
"""

import unittest

from drs_companion.testing import fake_resolve as fk
from tests.fake_world import calls_named
from tests.helpers import TempDir
from tests.test_adapter_talking import TalkingCase

STILL = {"render_photo": True, "preset": "Sample Still"}


class BackCase(TalkingCase):
    def setUp(self):
        super().setUp()
        self.project.media_pool.CreateEmptyTimeline("Timeline 1")
        self.project.media_pool.AppendToTimeline(
            [{"mediaPoolItem": self.interview}])
        self.theirs = self.project.current_timeline
        self.marks = self.theirs.GetMarkInOut()

    def export(self):
        with TempDir() as out:
            return self.adapter.export_photo(out, **STILL)

    def follow(self, job):
        for _ in range(6):
            progress = self.adapter.render_progress(job)
            if progress.done or progress.failed:
                return progress
        self.fail("the render did not end")


class BackTests(BackCase):
    def test_the_fake_shows_the_copy_after_the_start_as_drs_does(self):
        # Seen: DRS makes the copy current about 0.3 s after the start, so
        # the fake shows it only at the next read, not inside the start.
        self.assertTrue(self.resolve.render_switch_late)
        project = self.project
        job = "x"
        project.jobs[job] = {"JobStatus": "Ready"}
        copy = project.media_pool.CreateEmptyTimeline("Copy")
        project.job_timelines[job] = copy
        project.current_timeline = self.theirs
        self.assertTrue(project.StartRendering([job]))
        self.assertIs(project.current_timeline, self.theirs)
        project.GetRenderJobStatus(job)
        self.assertIs(project.current_timeline, copy)

    def test_switched_back_while_the_render_runs(self):
        result = self.export()
        progress = self.adapter.render_progress(result.job_id)
        self.assertFalse(progress.done or progress.failed)  # still running
        self.assertIs(self.project.current_timeline, self.theirs)
        self.assertEqual(self.resolve.page, "edit")
        self.assertEqual(self.theirs.GetMarkInOut(), self.marks)
        self.assertIn("Your timeline Timeline 1 is current again.",
                      self.log.texts())

    def test_drs_that_keeps_showing_the_copy_is_asked_three_times(self):
        result = self.export()
        job = result.job_id
        copy = self.project.job_timelines[job]
        real = fk.FakeProject.GetRenderJobStatus.__wrapped__
        reads = []

        def flips_back(fake, jobId):
            reads.append(1)
            fake.current_timeline = copy  # DRS shows the copy again
            if len(reads) <= 8:
                return {"JobStatus": "Rendering", "CompletionPercentage": 50}
            return real(fake, jobId)
        self.resolve.failures["Project.GetRenderJobStatus"] = flips_back
        before = len(calls_named(self.resolve, "Project",
                                 "SetCurrentTimeline"))
        for _ in range(8):
            progress = self.adapter.render_progress(job)
            self.assertFalse(progress.done or progress.failed)
        running = len(calls_named(self.resolve, "Project",
                                  "SetCurrentTimeline")) - before
        self.assertEqual(running, 3)
        self.follow(job)
        self.assertEqual(len(calls_named(self.resolve, "Project",
                                         "SetCurrentTimeline")) - before, 4)
        self.assertEqual(sum("is current again" in t
                             for t in self.log.texts()), 1)

    def test_a_render_that_cannot_be_checked_drops_the_switch_back(self):
        result = self.export()

        def broken(fake, jobId):
            raise RuntimeError("bridge hiccup")
        self.resolve.failures["Project.GetRenderJobStatus"] = broken
        with self.assertRaises(Exception):
            self.adapter.render_progress(result.job_id)
        self.assertNotIn(result.job_id, self.adapter._switch_back)
        self.assertTrue(any("will not switch back" in t
                            for t in self.log.texts()))

    def test_the_fake_shows_the_copy_when_the_render_starts(self):
        self.resolve.render_start_switches = True
        self.resolve.render_switch_late = False
        project = self.project
        job = "x"
        project.jobs[job] = {"JobStatus": "Ready"}
        copy = project.media_pool.CreateEmptyTimeline("Copy")
        project.job_timelines[job] = copy
        project.current_timeline = self.theirs
        self.assertTrue(project.StartRendering([job]))
        self.assertIs(project.current_timeline, copy)
        self.assertEqual(self.resolve.page, "deliver")

    def test_back_on_their_timeline_after_the_start(self):
        result = self.export()
        self.assertTrue(result.job_id)
        self.assertIs(self.project.current_timeline, self.theirs)
        self.assertEqual(self.resolve.page, "edit")
        self.assertEqual(self.theirs.GetMarkInOut(), self.marks)

    def test_a_late_switch_is_put_right_when_the_render_ends(self):
        self.resolve.render_switch_late = True
        result = self.export()
        self.assertIs(self.project.current_timeline, self.theirs)
        progress = self.follow(result.job_id)
        self.assertTrue(progress.done)
        self.assertIs(self.project.current_timeline, self.theirs)
        self.assertEqual(self.resolve.page, "edit")
        self.assertEqual(self.theirs.GetMarkInOut(), self.marks)
        self.assertIn("Your timeline Timeline 1 is current again.",
                      self.log.texts())

    def test_edit_page_refused_after_the_start_only_warns(self):
        real = fk.FakeResolve.OpenPage.__wrapped__
        started = []

        def refuse_after_start(fake, pageName):
            if self.resolve.started_jobs:
                started.append(pageName)
                return False
            return real(fake, pageName)
        self.resolve.failures["Resolve.OpenPage"] = refuse_after_start
        self.resolve.render_switch_late = False  # Deliver shown at once
        result = self.export()  # no raise
        self.assertTrue(result.job_id)
        self.assertTrue(started)
        self.assertEqual(self.resolve.started_jobs, [[result.job_id]])
        self.assertIn(result.job_id, self.project.jobs)  # still followed
        # Nothing was switched on the Deliver page, so the marks hold.
        self.assertEqual(self.theirs.GetMarkInOut(), self.marks)
        self.assertTrue(any("tries again when the render ends" in t
                            for t in self.log.texts()))
        # The render ends and DRS takes page changes again.
        del self.resolve.failures["Resolve.OpenPage"]
        self.follow(result.job_id)
        self.assertIs(self.project.current_timeline, self.theirs)
        self.assertEqual(self.theirs.GetMarkInOut(), self.marks)

    def test_an_error_after_the_start_never_raises(self):
        real = fk.FakeProject.GetCurrentTimeline.__wrapped__

        def broken(fake):
            if self.resolve.started_jobs:
                raise RuntimeError("bridge hiccup")
            return real(fake)
        self.resolve.failures["Project.GetCurrentTimeline"] = broken
        result = self.export()
        self.assertTrue(result.job_id)
        self.assertIn(result.job_id, self.project.jobs)
        self.assertEqual(self.resolve.deleted_jobs, [])

    def test_render_end_with_the_person_elsewhere_leaves_it(self):
        self.resolve.render_switch_late = True
        result = self.export()
        self.adapter.render_progress(result.job_id)  # copy shown now
        other = self.project.media_pool.CreateEmptyTimeline("Other")
        self.project.current_timeline = other  # the person moved on
        before = len(calls_named(self.resolve, "Project",
                                 "SetCurrentTimeline"))
        self.follow(result.job_id)
        self.assertIs(self.project.current_timeline, other)
        self.assertEqual(len(calls_named(self.resolve, "Project",
                                         "SetCurrentTimeline")), before)


if __name__ == "__main__":
    unittest.main()
