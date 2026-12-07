"""Companion removes its own finished photo render job from DRS's queue.

Only its own job (added in this run), only once the job reads Complete and
the person's timeline is current again; failed or stopped jobs stay so the
person can see them. A removal that fails or is refused only warns: the
export's result never changes because of it. Both the album export job and
the still photo's extra render job are covered. (Proven on real DRS on a
video job: DeleteRenderJob on a finished job answers True and the rendered
file stays.)
"""

import os
import unittest

from drs_companion import startup
from drs_companion.__main__ import build_web
from drs_companion.testing import demo
from tests.fake_world import calls_named
from tests.helpers import TempDir, choose_demo
from tests.test_photo_album_export import AlbumCase
from tests.test_still_render_back import BackCase

REMOVED = "Removed Companion's finished render job"


class AlbumJobTests(AlbumCase):
    def test_a_complete_album_job_is_removed_after_the_switch_back(self):
        theirs = self.theirs()
        run = self.export()
        self.assertTrue(self.finish(run).done)
        self.adapter.after_photo_export(run)
        self.assertIs(self.project.current_timeline, theirs)
        self.assertEqual(self.resolve.deleted_jobs, [run.job])
        self.assertNotIn(run.job, self.project.jobs)
        self.assertTrue(any(REMOVED in t for t in self.log.texts()))
        names = [c[1] for c in self.resolve.calls]
        last_switch = len(names) - 1 - names[::-1].index("SetCurrentTimeline")
        self.assertLess(last_switch, names.index("DeleteRenderJob"))

    def test_a_stopped_job_stays_in_the_queue(self):
        self.theirs()
        run = self.export()
        self.resolve.failures["Project.GetRenderJobStatus"] = {
            "JobStatus": "Failed", "Error": "disk full"}
        self.assertTrue(self.finish(run).failed)
        del self.resolve.failures["Project.GetRenderJobStatus"]
        self.adapter.after_photo_export(run)
        self.assertEqual(self.resolve.deleted_jobs, [])
        self.assertIn(run.job, self.project.jobs)

    def test_no_persons_timeline_leaves_the_job(self):
        run = self.export()  # no timeline was current before
        self.assertTrue(self.finish(run).done)
        self.adapter.after_photo_export(run)
        self.assertEqual(self.resolve.deleted_jobs, [])

    def test_switch_back_refused_leaves_the_job(self):
        self.theirs()
        run = self.export()
        self.assertTrue(self.finish(run).done)
        self.resolve.failures["Project.SetCurrentTimeline"] = False
        self.adapter.after_photo_export(run)
        self.assertEqual(self.resolve.deleted_jobs, [])
        self.assertIn(run.job, self.project.jobs)

    def test_rendering_elsewhere_leaves_the_job(self):
        self.theirs()
        run = self.export()
        self.assertTrue(self.finish(run).done)
        self.resolve.rendering_elsewhere = True
        self.adapter.after_photo_export(run)
        self.assertEqual(self.resolve.deleted_jobs, [])

    def test_a_refused_removal_only_warns(self):
        self.theirs()
        run = self.export()
        self.assertTrue(self.finish(run).done)
        self.resolve.failures["Project.DeleteRenderJob"] = False
        text = self.adapter.after_photo_export(run)  # no raise
        self.assertIn("Edit page", text)
        self.assertTrue(any("stays in DRS's render queue" in t
                            for t in self.log.texts()))

    def test_a_job_from_before_a_restart_is_never_removed(self):
        self.theirs()
        run = self.export()
        self.assertTrue(self.finish(run).done)
        self.adapter._own_jobs.clear()  # as after a Companion restart
        self.adapter.after_photo_export(run)  # no raise
        self.assertEqual(calls_named(self.resolve, "Project",
                                     "DeleteRenderJob"), [])
        self.assertIn(run.job, self.project.jobs)


class StillJobTests(BackCase):
    def test_a_complete_still_job_is_removed(self):
        result = self.export()
        self.assertTrue(self.follow(result.job_id).done)
        self.adapter.after_still_render(result.job_id)
        self.assertEqual(self.resolve.deleted_jobs, [result.job_id])
        self.assertTrue(any(REMOVED in t for t in self.log.texts()))
        self.assertIs(self.project.current_timeline, self.theirs)

    def test_an_unfinished_still_job_stays(self):
        result = self.export()
        self.adapter.after_still_render(result.job_id)
        self.assertEqual(self.resolve.deleted_jobs, [])
        self.assertIn(result.job_id, self.project.jobs)

    def test_still_job_kept_while_the_copy_is_shown(self):
        result = self.export()
        self.assertTrue(self.follow(result.job_id).done)
        copy = self.project.job_timelines[result.job_id]
        self.project.current_timeline = copy
        self.adapter.after_still_render(result.job_id)
        self.assertEqual(self.resolve.deleted_jobs, [])

    def test_an_unknown_job_only_warns(self):
        self.adapter.after_still_render("not-ours")  # no raise
        self.assertEqual(calls_named(self.resolve, "Project",
                                     "DeleteRenderJob"), [])


class ControllerStillTests(unittest.TestCase):
    def test_the_still_render_end_removes_the_job_not_a_timeline_switch(self):
        with TempDir() as root:
            places = startup.Places.sandbox(root)
            resolve = demo.build_resolve()
            c = build_web(places, demo=resolve, start_worker=False)
            try:
                c.first_start = False
                choose_demo(c)
                c.settings.export_folder = os.path.join(root, "Exports")
                c.begin()
                self.assertTrue(c.wait_idle())
                self.assertEqual(c.action("set_talk", {"alsoRender": True}),
                                 (True, None))
                self.assertEqual(c.action("export_photo", {}), (True, None))
                self.assertTrue(c.wait_idle(20))
                state = c.state()
                self.assertEqual(state["result"]["kind"], "done")
                self.assertEqual(len(resolve.deleted_jobs), 1)
                texts = [line["text"] for line in state["log"]]
                self.assertFalse(any("timeline photo" in t for t in texts))
            finally:
                c.wait_idle()
                c.shutdown()


if __name__ == "__main__":
    unittest.main()
