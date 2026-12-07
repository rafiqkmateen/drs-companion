"""Fixes for 0.4.2, from the 0.4.1 test on a PC, on the fake DRS.

A: each project keeps its own transition ticks, also after a restart; an
older settings file's ticks stay with their project.
B: after Build and render (done, failed or stopped) DRS goes back to the
Edit page with the new timeline current, only once DRS no longer renders.
D: a quiet check, connect or status read that DRS never answers shows DRS
as not answering, and it recovers by itself when the call returns; renders
and other long work do not count.
F: the top line's photo count is read again after Import photos.
G: "Untitled Project" is refused as a new project name, before anything.
H: a refused page says to look for a box in DRS.
I1: a build is refused when DRS holds another project than the planned
one (DRS's project list open); nothing is made.
The fake now hangs, gives None-style errors after a crash, refuses
"Untitled Project" and can refuse every page, as real DRS did.
"""

import threading
import unittest

from drs_companion.adapter import worker as worker_module
from drs_companion.adapter.resolve_adapter import (AdapterError,
                                                   RenderProgress, Status)
from drs_companion.logic import naming
from drs_companion.logic import settings as st
from drs_companion.web import controller as wc
from tests.helpers import TempDir
from tests.test_adapter_fixes import FixCase
from tests.test_auto_connect import AutoCase
from tests.test_hang_screens import WorldCase


# ----- A: ticks per project -------------------------------------------

class TickSettingsTests(unittest.TestCase):
    def test_saved_map_is_read_and_checked(self):
        s, warnings = st.Settings.from_dict({"ticks_by_project": {
            "p1": {"builtins": ["cross dissolve"], "extra": ["Whip"]},
            "": {"builtins": []}, "p2": "not a dict"}})
        self.assertEqual(s.ticks_by_project, {
            "p1": {"builtins": ["Cross Dissolve"], "extra": ["Whip"]}})
        self.assertEqual(warnings, [])

    def test_bad_map_falls_back_with_a_warning(self):
        s, warnings = st.Settings.from_dict({"ticks_by_project": [1]})
        self.assertEqual(s.ticks_by_project, {})
        self.assertTrue(warnings)

    def test_other_projects_pack_ticks_move_to_built_ins_too(self):
        name = st.BUILT_IN_NAMES[0]
        s, _ = st.Settings.from_dict({"ticks_by_project": {
            "p1": {"builtins": [], "extra": [name.upper(), "Whip"]}}})
        self.assertEqual(s.ticks_by_project["p1"],
                         {"builtins": [name], "extra": ["Whip"]})

    def test_unknown_built_in_names_are_kept_not_dropped(self):
        s, warnings = st.Settings.from_dict({
            "ticked_builtins": ["Cross Dissolve", "Made Up"],
            "ticks_by_project": {"p1": {"builtins": ["Made Up Too"]}}})
        self.assertEqual(s.ticked_builtins, ["Cross Dissolve"])
        self.assertIn("Made Up", s.ticked_extra)
        self.assertEqual(s.ticks_by_project["p1"],
                         {"builtins": [], "extra": ["Made Up Too"]})
        self.assertTrue(any("kept" in w for w in warnings))

    def test_older_file_ticks_become_that_projects_own(self):
        s, _ = st.Settings.from_dict({"ticks_project": "old",
                                      "ticked_builtins": ["Cross Dissolve"],
                                      "ticked_extra": ["Whip"]})
        self.assertEqual(s.ticks_by_project, {
            "old": {"builtins": ["Cross Dissolve"], "extra": ["Whip"]}})


class TicksPerProjectTests(WorldCase):
    def tick(self, c, name="Cross Dissolve", on=True):
        self.assertEqual(c.action("set_transition", {"name": name, "on": on}),
                         (True, None))

    def go(self, c, key, name):
        with c.lock:
            c._connected(Status(True, project=name, project_id=key,
                                timeline="Timeline 1"))
        c.wait_idle()

    def test_going_back_to_a_project_brings_its_ticks_back(self):
        c = self.start()
        first = self.resolve.project_manager.current.uid
        self.tick(c)
        self.go(c, "other", "Other")
        self.assertEqual(c.settings.ticked_builtins, [])
        self.go(c, first, "Sample Trip")
        self.assertEqual(c.settings.ticked_builtins, ["Cross Dissolve"])
        self.assertEqual(self.saved()["ticks_by_project"][first],
                         {"builtins": ["Cross Dissolve"], "extra": []})

    def test_ticks_of_two_projects_after_a_restart(self):
        c = self.start()
        first = self.resolve.project_manager.current.uid
        self.tick(c)
        self.go(c, "other", "Other")
        self.assertEqual(c.settings.ticked_builtins, [])
        c.shutdown()
        again = self.start(resolve=self.resolve)  # same file, same project
        self.assertEqual(again.settings.ticked_builtins, ["Cross Dissolve"])
        self.assertEqual(again.settings.ticks_project, first)

    def test_unticking_all_leaves_none_saved(self):
        c = self.start()
        first = self.resolve.project_manager.current.uid
        self.tick(c)
        self.tick(c, on=False)
        self.assertNotIn(first, self.saved()["ticks_by_project"])

    def test_older_file_keeps_its_ticks_for_its_project(self):
        c = self.start({"first_start_done": True, "ticks_project": "old-id",
                        "ticked_builtins": ["Cross Dissolve"]})
        self.assertEqual(c.settings.ticked_builtins, [])  # another project
        self.go(c, "old-id", "Old")
        self.assertEqual(c.settings.ticked_builtins, ["Cross Dissolve"])

    def test_blank_project_neither_saves_nor_loads(self):
        c = self.start()
        self.tick(c)
        before = self.saved()["ticks_by_project"]
        with c.lock:
            c._connected(Status(True, project="Untitled Project",
                                project_id="blank-id"))
        c.wait_idle()
        self.assertEqual(c.settings.ticked_builtins, ["Cross Dissolve"])
        self.assertEqual(self.saved()["ticks_by_project"], before)
        self.assertNotIn("blank-id", before)


# ----- B: back to the Edit page after the render ----------------------

class AfterRenderAdapterTests(FixCase):
    def build_render(self):
        lst = self.plain_cuts()
        with TempDir() as out:
            result = self.adapter.build(lst, self.options(
                lst, render=True, preset="Sample Video", output_folder=out))
        self.assertTrue(result.job_id)
        self.assertEqual(self.resolve.page, "deliver")
        return result

    def test_edit_page_with_the_new_timeline_current(self):
        result = self.build_render()
        other = self.project.timelines[0] if self.project.timelines[0].name \
            != result.timeline_name else None
        if other is not None:
            self.project.SetCurrentTimeline(other)
        text = self.adapter.after_render(result.timeline_name)
        self.assertEqual(self.resolve.page, "edit")
        self.assertEqual(self.project.GetCurrentTimeline().GetName(),
                         result.timeline_name)
        self.assertIn("Edit page", text)

    def test_nothing_switched_while_drs_still_renders(self):
        result = self.build_render()
        self.resolve.rendering_elsewhere = True
        text = self.adapter.after_render(result.timeline_name)
        self.assertEqual(self.resolve.page, "deliver")
        self.assertIn("still rendering", text)


class AfterRenderControllerTests(WorldCase):
    def follow(self, progress=None, error=None):
        c = self.start()
        asked = []

        def render_progress(job_id):
            if error is not None:
                raise AdapterError(error)
            return progress
        c.adapter.render_progress = render_progress
        c.adapter.after_render = lambda name: asked.append(name) or "ok"
        with c.lock:
            c._poll_render("job-1", "DRS Drone Edit")
        self.assertTrue(c.wait_idle())
        return asked

    def test_done_render_goes_back(self):
        self.assertEqual(self.follow(RenderProgress(
            "Complete", 100, True, False, "done")), ["DRS Drone Edit"])

    def test_failed_render_goes_back_too(self):
        self.assertEqual(self.follow(RenderProgress(
            "Failed", 0, False, True, "failed")), ["DRS Drone Edit"])

    def test_render_that_could_not_be_read_switches_nothing(self):
        self.assertEqual(self.follow(error="DRS stopped answering."), [])


# ----- D: a DRS that does not answer --------------------------------------

class NotAnsweringTests(AutoCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, wc, "NOT_ANSWERING_SECONDS",
                        wc.NOT_ANSWERING_SECONDS)
        wc.NOT_ANSWERING_SECONDS = 0.2

    def test_hung_check_shows_not_answering_then_recovers(self):
        hold = threading.Event()
        self.addCleanup(hold.set)
        self.resolve.hold = hold
        self.assertTrue(self.wait_for(
            lambda: not self.c.state()["connected"]))
        self.assertEqual(self.c.state()["notice"], wc.NOT_ANSWERING_TEXT)
        self.assertIn(wc.NOT_ANSWERING_TEXT, self.texts())
        before = len(self.connects)
        self.resolve.hold = None
        hold.set()
        self.assertTrue(self.wait_for(lambda: self.c.state()["connected"]))
        self.assertGreater(len(self.connects), before)

    def test_long_render_read_is_not_counted(self):
        self.c.worker.idle_check = None
        self.c.worker.current_job = "render_progress"
        self.c.worker.job_started = wc._clock() - 100
        try:
            self.c.pump()
            self.assertTrue(self.c.state()["connected"])
        finally:
            self.c.worker.current_job = self.c.worker.job_started = None

    def test_hung_connect_is_counted(self):
        self.c.worker.idle_check = None
        self.c.worker.current_job = "connect"
        self.c.worker.job_started = wc._clock() - 100
        try:
            self.c.pump()
            self.assertFalse(self.c.state()["connected"])
        finally:
            self.c.worker.current_job = self.c.worker.job_started = None


class WorkerCheckTimeTests(unittest.TestCase):
    def test_idle_check_start_is_known_while_it_runs(self):
        saved = worker_module.IDLE_SECONDS
        worker_module.IDLE_SECONDS = 0.02
        self.addCleanup(setattr, worker_module, "IDLE_SECONDS", saved)

        class Adapter:
            def bind_thread(self, ident):
                pass
        worker = worker_module.ResolveWorker(Adapter())
        inside, release = threading.Event(), threading.Event()

        def check():
            inside.set()
            release.wait(5)
        worker.idle_check = check
        worker.start()
        self.addCleanup(worker.stop)
        self.assertTrue(inside.wait(5))
        self.assertIsNotNone(worker.check_started)
        worker.idle_check = None
        release.set()
        end = wc._clock() + 5
        while worker.check_started is not None and wc._clock() < end:
            threading.Event().wait(0.01)
        self.assertIsNone(worker.check_started)


# ----- F: photo count after Import photos ------------------------------

class PhotoCountTests(WorldCase):
    def test_import_photos_reads_the_status_again(self):
        c = self.start()
        reads = []
        real = c.adapter.status

        def counting():
            reads.append(1)
            return real()
        c.adapter.status = counting
        c.photos.handle = lambda name, args: (True, None)
        self.assertEqual(c.action("photo_import", {}), (True, None))
        self.assertTrue(c.wait_idle())
        self.assertEqual(len(reads), 1)


# ----- G: "Untitled Project" ------------------------------------------

class UntitledNameTests(FixCase):
    def test_name_check_refuses_drs_untitled_names(self):
        for name in ("Untitled Project", "untitled project 3",
                     "  Untitled Project "):
            with self.subTest(name=name):
                clean, problem = naming.check_project_name(name)
                self.assertIsNone(clean)
                self.assertIn("never saved", problem)
        self.assertEqual(naming.check_project_name("Untitled Project Trip"),
                         ("Untitled Project Trip", None))

    def test_create_project_refuses_before_saving(self):
        self.resolve.add_unsaved_project("Untitled Project")
        self.resolve.calls.clear()
        with self.assertRaises(AdapterError) as caught:
            self.adapter.create_project("Untitled Project")
        self.assertIn("never saved", str(caught.exception))
        self.assertEqual(self.resolve.calls, [])

    def test_fake_refuses_it_like_drs(self):
        manager = self.resolve.project_manager
        self.assertIsNone(manager.CreateProject("Untitled Project"))


# ----- H and I1: refused page, other project -----------------------------

class PageAndProjectTests(FixCase):
    def test_refused_page_says_to_look_for_a_box_in_drs(self):
        self.resolve.page = "deliver"
        self.resolve.page_blocked = True
        lst = self.plain_cuts()
        with self.assertRaises(AdapterError) as caught:
            self.adapter.build(lst, self.options(lst))
        text = str(caught.exception)
        self.assertIn("message box", text)
        self.assertIn("Nothing was changed", text)

    def test_build_refused_on_another_project(self):
        lst = self.plain_cuts()
        before = list(self.project.timelines)
        with self.assertRaises(AdapterError) as caught:
            self.adapter.build(lst, self.options(lst, project_id="planned"))
        self.assertIn("not the one these cuts were planned in",
                      str(caught.exception))
        self.assertEqual(self.project.timelines, before)
        self.assertEqual(len(lst.cuts), 2)  # the cuts stay

    def test_build_on_the_planned_project_goes_ahead(self):
        lst = self.plain_cuts()
        result = self.adapter.build(lst, self.options(
            lst, project_id=self.project.uid))
        self.assertTrue(result.report.render_allowed())


class DeadDrsTests(FixCase):
    def test_none_style_error_after_a_crash_counts_as_lost(self):
        self.resolve.dead_calls_are_none = True
        self.resolve.crashed = True
        with self.assertRaises(AdapterError) as caught:
            self.adapter.status()
        self.assertIn("stopped answering", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
