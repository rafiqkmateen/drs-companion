"""Projects, import, the clip list, marks, pictures, presets, transitions.

The Resolve side, on the fake Resolve.
"""

import os
import unittest

from drs_companion.adapter.resolve_adapter import AdapterError
from drs_companion.logic import cutlist as cl
from drs_companion.logic.transitions import TransitionRef
from drs_companion.testing import fake_resolve as fk
from tests.fake_world import (calls_named, clip_props, make_adapter,
                              make_world, settings)
from tests.helpers import TempDir, make_pack, setting_text, write_file


class ProjectTests(unittest.TestCase):
    def test_saves_open_project_before_creating(self):
        resolve, _, _ = make_world()
        adapter, log = make_adapter(resolve)
        self.assertEqual(adapter.create_project("  Harbour  "), "Harbour")
        names = [c[1] for c in resolve.calls
                 if c[1] in ("SaveProject", "CreateProject")]
        self.assertEqual(names, ["SaveProject", "CreateProject",
                                 "SaveProject"])
        self.assertEqual(adapter.status().project, "Harbour")
        self.assertTrue(any("Harbour" in t for t in log.texts()))

    def test_failed_save_stops_before_creating(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        resolve.failures["ProjectManager.SaveProject"] = False
        with self.assertRaises(AdapterError) as caught:
            adapter.create_project("Harbour")
        self.assertIn("could not be saved", str(caught.exception))
        self.assertEqual(calls_named(resolve, "ProjectManager",
                                     "CreateProject"), [])

    def test_existing_name_is_refused_without_touching_it(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        with self.assertRaises(AdapterError) as caught:
            adapter.create_project("City Weekend")
        self.assertIn("already exists", str(caught.exception))
        self.assertEqual(calls_named(resolve, "ProjectManager",
                                     "CreateProject"), [])

    def test_bad_name_is_refused(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        with self.assertRaises(AdapterError):
            adapter.create_project("   ")

    def test_create_that_returns_nothing_is_failure(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        resolve.failures["ProjectManager.CreateProject"] = None
        with self.assertRaises(AdapterError):
            adapter.create_project("Harbour")


class NeverSavedProjectTests(unittest.TestCase):
    """Live: SaveProject on "Untitled Project" opens a box and blocks."""

    def setUp(self):
        self.resolve, _, _ = make_world()
        self.adapter, self.log = make_adapter(self.resolve)

    def tearDown(self):
        self.assertEqual(self.resolve.refusals, [])

    def saves(self):
        return calls_named(self.resolve, "ProjectManager", "SaveProject")

    def creates(self):
        return calls_named(self.resolve, "ProjectManager", "CreateProject")

    def test_empty_never_saved_project_is_left_unsaved(self):
        for name in ("Untitled Project", "Untitled Project 2"):
            with self.subTest(name=name):
                self.resolve.add_unsaved_project(name)
                new = "Harbour " + name[-1]
                self.assertEqual(self.adapter.create_project(new), new)
                # Only the new project is saved, never the untitled one.
                self.assertEqual(len(self.saves()), len(self.creates()))
                self.assertEqual(self.adapter.status().project, new)
                self.assertTrue(any("not saved" in t and name in t
                                    for t in self.log.texts()))

    def test_never_saved_project_with_work_is_refused(self):
        def timeline(project):
            project.media_pool.CreateEmptyTimeline("Timeline 1")

        def clip(project):
            project.media_pool.root.add_clip(fk.FakeMediaPoolItem(
                self.resolve, {"Clip Name": "A.mp4"}))

        def bin_(project):
            project.media_pool.root.subfolders.append(
                fk.FakeFolder(self.resolve, "Bin"))

        def album(project):
            project.photo_albums.append(fk.FakePhotoAlbum(
                self.resolve, project, "Album 1", []))
        for add in (timeline, clip, bin_, album):
            with self.subTest(work=add.__name__):
                add(self.resolve.add_unsaved_project())
                with self.assertRaises(AdapterError) as caught:
                    self.adapter.create_project("Harbour")
                self.assertIn("never been saved", str(caught.exception))
                self.assertIn("Nothing was changed", str(caught.exception))
                self.assertEqual(self.saves(), [])
                self.assertEqual(self.creates(), [])

    def test_dated_never_saved_name_with_work_is_refused(self):
        """Live: with work in it Resolve renames the project with a date."""
        name = "Untitled Project 2026-11-29_200636"
        project = self.resolve.add_unsaved_project(name)
        project.media_pool.CreateEmptyTimeline("work")
        with self.assertRaises(AdapterError) as caught:
            self.adapter.create_project("Harbour")
        self.assertIn("never been saved", str(caught.exception))
        self.assertEqual(self.saves(), [])
        self.assertEqual(self.creates(), [])

    def test_dated_never_saved_name_that_is_empty_is_left_unsaved(self):
        self.resolve.add_unsaved_project(
            "Untitled Project 2026-11-29_200636")
        self.assertEqual(self.adapter.create_project("Harbour"), "Harbour")
        self.assertEqual(len(self.saves()), 1)  # the new project only

    def blank_whose_save_fails(self, name):
        project = self.resolve.add_project(name)
        self.resolve.failures["ProjectManager.SaveProject"] = False
        return project

    def test_empty_untitled_whose_save_fails_is_left(self):
        """Live: a blank project sharing a listed name; save returned False."""
        self.blank_whose_save_fails("Untitled Project")
        self.assertEqual(self.adapter.create_project("Harbour"), "Harbour")
        self.assertEqual(len(self.creates()), 1)

    def test_failed_save_is_refused_with_work_or_another_name(self):
        for name, work in (("Untitled Project", True), ("Old Harbour", False)):
            with self.subTest(name=name):
                project = self.blank_whose_save_fails(name)
                if work:
                    project.media_pool.CreateEmptyTimeline("work")
                with self.assertRaises(AdapterError) as caught:
                    self.adapter.create_project("Harbour")
                self.assertIn("could not be saved", str(caught.exception))
                self.assertEqual(self.creates(), [])

    def test_unreadable_contents_are_refused(self):
        def boom(fake, **bound):
            raise RuntimeError("no answer")
        for key, value in (("Project.GetTimelineCount", None),
                           ("Folder.GetClipList", None),
                           ("Folder.GetSubFolderList", "x"),
                           ("Project.GetPhotoAlbumCount", boom),
                           ("MediaPool.GetRootFolder", None)):
            with self.subTest(call=key):
                self.resolve.add_unsaved_project()
                self.resolve.failures[key] = value
                with self.assertRaises(AdapterError) as caught:
                    self.adapter.create_project("Harbour")
                del self.resolve.failures[key]
                self.assertIn("never been saved", str(caught.exception))
                self.assertEqual(self.saves(), [])
                self.assertEqual(self.creates(), [])

    def test_saved_project_named_untitled_is_saved_as_before(self):
        self.resolve.add_project("Untitled Project")
        self.adapter.create_project("Harbour")
        self.assertEqual(len(self.saves()), 2)  # it, then the new one
        self.assertEqual(len(self.creates()), 1)


class ImportTests(unittest.TestCase):
    def test_imports_video_and_photo_files_into_current_bin(self):
        resolve, project, _ = make_world()
        adapter, log = make_adapter(resolve)
        with TempDir() as root:
            for name in ("a.mp4", "b.jpg", "c.txt", "d.mov"):
                write_file(os.path.join(root, name))
            resolve.importable.update(os.path.join(root, n)
                                      for n in ("a.mp4", "b.jpg"))
            count = adapter.import_folder(root).count
        self.assertEqual(count, 2)
        self.assertEqual(len(project.media_pool.current_folder.clips), 4)
        self.assertTrue(any("1 file" in t for t in log.texts("warning")))

    def test_folder_without_media_imports_nothing(self):
        resolve, _, _ = make_world()
        adapter, log = make_adapter(resolve)
        with TempDir() as root:
            write_file(os.path.join(root, "notes.txt"))
            self.assertEqual(adapter.import_folder(root).count, 0)
        self.assertEqual(calls_named(resolve, "MediaPool", "ImportMedia"), [])

    def test_missing_folder(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        with self.assertRaises(AdapterError):
            adapter.import_folder(r"Q:\no such folder")


class ClipTests(unittest.TestCase):
    def test_lists_video_clips_with_facts(self):
        resolve, _, _ = make_world(extra_clips=[
            clip_props("voice.wav", 500, kind="Audio", res="")])
        adapter, log = make_adapter(resolve)
        found = adapter.list_clips()
        self.assertEqual([f.name for f in found],
                         ["SHOT_0041.MP4", "SHOT_0044.MP4"])
        self.assertEqual((found[0].width, found[0].frames), (5120, 1200))
        self.assertTrue(any("2 video clips" in t for t in log.texts()))

    def test_reads_markers_and_in_out(self):
        resolve, _, clips = make_world()
        adapter, _ = make_adapter(resolve)
        found = adapter.list_clips()
        marks = adapter.read_marks([found[0].uid])
        self.assertEqual(marks[found[0].uid].markers,
                         {300: {"duration": 50}, 900: {"duration": 100}})
        self.assertEqual(marks[found[0].uid].in_out,
                         {"video": {"in": 10, "out": 99}})

    def test_clip_gone_from_bin(self):
        resolve, project, _ = make_world()
        adapter, _ = make_adapter(resolve)
        with self.assertRaises(AdapterError) as caught:
            adapter.read_marks(["clip-does-not-exist"])
        self.assertIn("Refresh", str(caught.exception))


class PlanTests(unittest.TestCase):
    def test_automatic_plan_with_starting_transitions(self):
        resolve, _, _ = make_world()
        adapter, log = make_adapter(resolve)
        uids = [f.uid for f in adapter.list_clips()]
        ticked = settings(ticked_builtins=["Cross Dissolve"])
        plan = adapter.plan_cuts("automatic", uids, ticked, ffmpeg=None)
        self.assertEqual(len(plan.cut_list.cuts), 7)
        self.assertEqual(plan.limits.timeline_fps, 25.0)
        self.assertEqual(len(plan.cut_list.joins), 6)
        self.assertTrue(all(j.transition for j in plan.cut_list.joins))
        self.assertTrue(any("evenly spaced" in t for t in log.texts()))
        self.assertTrue(any("7 cuts planned" in t for t in log.texts()))

    def test_no_transitions_ticked_plans_straight_cuts(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        uids = [f.uid for f in adapter.list_clips()]
        plan = adapter.plan_cuts("automatic", uids, settings(), ffmpeg=None)
        self.assertEqual(len(plan.cut_list.joins), 6)
        self.assertFalse(any(j.transition for j in plan.cut_list.joins))

    def test_marked_plan(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        uids = [f.uid for f in adapter.list_clips()]
        plan = adapter.plan_cuts("marked", uids, settings())
        self.assertEqual([(c.start, c.end) for c in plan.cut_list.cuts],
                         [(300, 350), (900, 1000)])

    def test_nothing_ticked(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        with self.assertRaises(AdapterError):
            adapter.plan_cuts("automatic", [], settings())

    def test_motion_runner_is_used_when_ffmpeg_given(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        uids = [f.uid for f in adapter.list_clips()]
        seen = []

        def popen(cmd, **kwargs):
            from tests.test_motion import FakeProcess
            seen.append(cmd)
            return FakeProcess("", "unreadable", code=1)

        adapter.plan_cuts("automatic", uids, settings(), ffmpeg="ff.exe",
                          popen=popen)
        self.assertEqual(len(seen), 2)
        self.assertIsNone(adapter.plan_progress)  # cleared afterwards

    def test_plan_progress_weights_clips_by_length(self):
        from drs_companion.adapter.resolve_adapter import _plan_progress
        from tests.test_motion import FakeProcess
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        uids = [f.uid for f in adapter.list_clips()]  # 48 s and 72 s
        heard = []
        out = "frame:0 pts:0 pts_time:24\nlavfi.scene_score=0.1\n"

        def popen(cmd, **kwargs):
            heard.append(adapter.plan_progress)
            return FakeProcess(out)
        adapter.plan_cuts("automatic", uids, settings(), ffmpeg="ff.exe",
                          popen=popen)
        self.assertEqual([p["percent"] for p in heard], [0, 40])
        self.assertIn("Reading clip 2 of 2. Long videos can take several "
                      "minutes.", heard[1]["detail"])
        self.assertEqual(_plan_progress(0, 2, 0.5, 60)["detail"],
                         "Reading clip 1 of 2. Long videos can take "
                         "several minutes. About 1 minute left.")
        self.assertIn("About 30 seconds left.",
                      _plan_progress(0, 1, 0.5, 30)["detail"])
        self.assertIsNone(adapter.plan_progress)


class PictureTests(unittest.TestCase):
    def test_pictures_filled_from_export_frame(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        uids = [f.uid for f in adapter.list_clips()]
        plan = adapter.plan_cuts("marked", uids, settings())
        adapter.cut_pictures(plan.cut_list)
        self.assertTrue(all(c.picture for c in plan.cut_list.cuts))
        call = calls_named(resolve, "MediaPoolItem", "ExportFrame")[0]
        self.assertEqual(call[2][0], 300)
        self.assertEqual(call[2][1]["outputType"], "encodedString")

    def test_cut_list_is_locked_while_pictures_load(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        uids = [f.uid for f in adapter.list_clips()]
        plan = adapter.plan_cuts("marked", uids, settings())
        refused = []

        def export(item, **kwargs):
            try:
                plan.cut_list.move(0, +1)
            except cl.CutListBusy:
                refused.append(True)
            return {"success": True, "data": "AAAA"}

        resolve.failures["MediaPoolItem.ExportFrame"] = export
        adapter.cut_pictures(plan.cut_list)
        self.assertEqual(refused, [True, True])
        self.assertFalse(plan.cut_list.locked)
        plan.cut_list.move(0, +1)  # editable again afterwards

    def test_missing_pictures_stay_blank_and_log_once(self):
        resolve, _, _ = make_world()
        adapter, log = make_adapter(resolve)
        uids = [f.uid for f in adapter.list_clips()]
        plan = adapter.plan_cuts("marked", uids, settings())
        resolve.failures["MediaPoolItem.ExportFrame"] = {"success": False}
        adapter.cut_pictures(plan.cut_list)
        self.assertTrue(all(c.picture is None for c in plan.cut_list.cuts))
        self.assertEqual(len([t for t in log.texts("warning")
                              if "picture" in t]), 1)


class ChoiceTests(unittest.TestCase):
    def test_render_presets(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        self.assertIn("Sample Video", adapter.render_presets())

    def test_installed_transitions_found_and_checked(self):
        resolve, _, _ = make_world()
        adapter, log = make_adapter(resolve)
        with TempDir() as root:
            make_pack(os.path.join(root, "Invented.drfx"), {
                "Edit/Transitions/Invented Slide.setting":
                    setting_text("Slide"),
                "Edit/Transitions/Invented Turn.setting":
                    setting_text("Turn")})
            found = adapter.installed_transitions([root])
        self.assertEqual([t.name for t in found],
                         ["Invented Slide", "Invented Turn"])
        self.assertIn("Found 2 installed transitions.", log.texts())
        names = [t.name for t in adapter.available_transitions()]
        self.assertIn("Invented Turn", names)
        self.assertEqual(names[0], "Cross Dissolve")

    def test_not_working_transition_leaves_the_choice(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        ref = TransitionRef("Cross Dissolve", "simple")
        adapter.registry.mark_not_working(ref, "test")
        self.assertNotIn(ref, adapter.available_transitions())

    def test_limits_follow_the_first_cut(self):
        resolve, _, _ = make_world(extra_clips=[
            clip_props("FAST.MP4", 3000, fps=50.0)])
        adapter, _ = make_adapter(resolve)
        found = {f.name: f for f in adapter.list_clips()}
        cut = cl.Cut(found["FAST.MP4"].uid, "FAST.MP4", 100, 400, 50.0, 3000)
        limits = adapter.limits_for(cl.CutList([cut]), settings())
        self.assertEqual(limits.timeline_fps, 50.0)


if __name__ == "__main__":
    unittest.main()
