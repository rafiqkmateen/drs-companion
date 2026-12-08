"""Proof that the adapter removes or overwrites nothing but its own items.

Inside a project the only items the app may remove are ones it has just
added to its own new timeline and its own render jobs; existing timelines,
clips, other render jobs and files are never overwritten, changed or
deleted. The one exception (changed on purpose in 0.4.5) is the Projects
list's Delete, which the person confirms: DeleteProject and CloseProject
each sit in one guarded helper, and only listed names are deleted.
"""

import ast
import os
import unittest

from drs_companion.adapter import api_table as api
from drs_companion.adapter.resolve_adapter import BuildOptions
from drs_companion.logic import cutlist as cl
from drs_companion.logic.transitions import TransitionRef
from tests.fake_world import (LUT, calls_named, clip_props, make_adapter,
                              make_world, settings)
from tests.helpers import PROJECT_DIR

ADAPTER_DIR = os.path.join(PROJECT_DIR, "drs_companion", "adapter")
ADAPTER_FILES = ("resolve_adapter.py", "connection.py", "worker.py")
PYTHON_MODULES = {"subprocess", "threading", "queue", "datetime", "os",
                  "time", "importlib", "sys"}
CHANGING = ("Set", "Add", "Append", "Auto", "Create", "Import", "Load",
            "Start", "Save", "Transcribe", "Grab", "Export", "Open",
            "Refresh", "Delete", "Duplicate", "Stop")
ALLOWED_CHANGES = {
    "SetSettings": ("_set_format",),
    "SetCurrentTimeline": ("_make_current",),
    # The photo export's default color file, only on a photo with none.
    "SetLUT": ("_apply_lut", "_photo_color_file"),
    # Every timeline render job is added in one place, behind the
    # never-replace guard and the photo album crash guard.
    # _all_frames_again only sets the range back to all frames, on the
    # app's own copy, behind the same album check.
    "SetRenderSettings": ("_add_new_job", "_all_frames_again"),
    "AddTransition": ("_add_transition",),
    # The album jobs (photo export) are added in _queue_one_album (changed
    # on purpose in 0.4.12: one album and job per group of same names).
    "AddRenderJob": ("_add_new_job", "_queue_one_album"),
    "SetCurrentPhotoAlbum": ("_queue_album",),
    "SetPhotoRenderSettings": ("_queue_one_album",),
    "CreatePhotoAlbumFromPhotos": ("_make_export_albums",),
    # Stops every render: only a stalled or overdue photo export.
    "StopRendering": ("_album_progress",),
    "AppendToTimeline": ("_place_cuts",),
    "CreateEmptyTimeline": ("_new_timeline",),
    "DuplicateTimeline": ("_render_photo",),
    "CreateProject": ("create_project",),
    "ImportMedia": ("import_folder",),
    "LoadRenderPreset": ("_render", "_photo_job"),
    "StartRendering": ("_render", "_render_photo", "_queue_album"),
    # Saved before the photo export's first color file call.
    "SaveProject": ("_save_open_project", "_queue_album", "create_project"),
    "GrabStill": ("grab_still",),
    # Pictures only (nothing written): the cuts, and the clip list's small
    # pictures in the worker's idle slot (0.4.5).
    "ExportFrame": ("cut_pictures", "clip_pictures_now"),
    "ExportCurrentFrameAsStill": ("export_photo",),
    "OpenPage": ("_open_page",),
    "RefreshLUTList": ("_apply_lut", "_photo_color_file"),
    "DeleteClips": ("_remove_own_items",),
    "SetSetting": ("_match_project_rate",),
    "DeleteRenderJob": ("_delete_own_job",),
    # The Projects list (0.4.5): open a listed project; delete one.
    "LoadProject": ("open_project",),
    "DeleteProject": ("_delete_listed_project",),
}
# The only removing calls, each in its one guarded helper.
REMOVING = {("DeleteClips", "_remove_own_items"),
            ("DeleteRenderJob", "_delete_own_job"),
            ("Quit", "close_resolve"),
            ("DeleteProject", "_delete_listed_project"),
            ("CloseProject", "_close_for_delete")}
DESTRUCTIVE = ("Delete", "Clear", "Remove", "Replace", "Quit", "Unlink",
               "Relink", "Move", "Archive", "Restore", "Close")


def resolve_calls_in(path):
    """Return (call name, enclosing function) for CamelCase method calls."""
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read())
    found = []
    for func in ast.walk(tree):
        if not isinstance(func, ast.FunctionDef):
            continue
        for node in ast.walk(func):
            if isinstance(node, ast.Call) and \
                    isinstance(node.func, ast.Attribute) and \
                    node.func.attr[:1].isupper() and \
                    not (isinstance(node.func.value, ast.Name) and
                         node.func.value.id in PYTHON_MODULES):
                found.append((node.func.attr, func.name))
    return found


class StaticTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        for name in ADAPTER_FILES:
            self.calls += resolve_calls_in(os.path.join(ADAPTER_DIR, name))

    def test_every_resolve_call_is_in_the_api_table(self):
        known = {m for table in (api.CALLS, api.DEPRECATED_CALLS)
                 for methods in table.values() for m in methods}
        unknown = {name for name, _ in self.calls if name not in known}
        self.assertEqual(unknown, set())

    def test_removing_calls_only_in_their_guarded_helpers(self):
        removing = [(name, where) for name, where in self.calls
                    if name.startswith(DESTRUCTIVE)]
        self.assertTrue(removing)
        for name, where in removing:
            self.assertIn((name, where), REMOVING)

    def test_every_changing_call_is_in_its_allowed_place(self):
        # A new call that changes Resolve must be added here on purpose.
        changing = [(name, where) for name, where in self.calls
                    if name.startswith(CHANGING)]
        self.assertTrue(changing)
        for name, where in changing:
            self.assertIn(where, ALLOWED_CHANGES.get(name, ()),
                          "%s in %s" % (name, where))

    def test_no_overwriting_settings_calls(self):
        names = {name for name, _ in self.calls}
        self.assertNotIn("SetClipProperty", names)
        self.assertNotIn("SetName", names)
        self.assertFalse({n for n in names if n.startswith("SetMark")})


class RuntimeTests(unittest.TestCase):
    def test_removed_items_were_all_added_to_the_apps_own_timeline(self):
        resolve, project, clips = make_world()
        pool = project.media_pool
        users = pool.CreateEmptyTimeline("Timeline 1")
        pool.AppendToTimeline([{"mediaPoolItem": clips[1]}])
        user_items = list(users.all_items())
        adapter, _ = make_adapter(resolve)
        facts = {f.name: f for f in adapter.list_clips()}
        slide = TransitionRef("Slide", "fusion")
        adapter.installed = [slide]
        resolve.readback_override["Slide"] = "Cross Dissolve"
        a, b = facts["SHOT_0041.MP4"], facts["SHOT_0044.MP4"]
        lst = cl.CutList([cl.Cut(a.uid, a.name, 75, 285, 25.0, 1200),
                          cl.Cut(b.uid, b.name, 150, 355, 25.0, 1800)],
                         [cl.Join(slide, 12)])
        adapter.build(lst, BuildOptions(
            limits=adapter.limits_for(lst, settings()), lut=LUT))
        deletes = calls_named(resolve, "Timeline", "DeleteClips")
        self.assertEqual(len(deletes), 1)
        for call in deletes:
            for item in call[2][0]:
                self.assertIn(item.uid, adapter.added_ids)
                self.assertIsNot(item.timeline, users)
        self.assertEqual(users.all_items(), user_items)
        self.assertEqual(len(project.media_pool.current_folder.clips), 2)

    def test_refuses_to_change_a_timeline_it_did_not_make(self):
        resolve, project, clips = make_world()
        users = project.media_pool.CreateEmptyTimeline("Timeline 1")
        adapter, _ = make_adapter(resolve)
        facts = adapter.list_clips()[0]
        with self.assertRaises(Exception):
            adapter._set_format(users, facts)
        self.assertEqual(calls_named(resolve, "Timeline", "SetSettings"), [])
        self.assertEqual(users.settings["useCustomSettings"], "0")

    def test_refuses_to_delete_a_render_job_it_did_not_add(self):
        resolve, project, clips = make_world()
        project.media_pool.CreateEmptyTimeline("Timeline 1")
        theirs = project.AddRenderJob()
        adapter, _ = make_adapter(resolve)
        with self.assertRaises(Exception):
            adapter._delete_own_job(project, theirs)
        self.assertEqual(calls_named(resolve, "Project", "DeleteRenderJob"),
                         [])
        self.assertIn(theirs, project.jobs)

    def test_project_delete_touches_only_listed_names_asked_for(self):
        resolve, project, clips = make_world()
        resolve.add_project("Other", open=False)
        resolve.add_project("Kept", open=False)
        adapter, _ = make_adapter(resolve)
        # Changed on purpose in 0.4.12: the listed creation dates go too.
        result = adapter.delete_projects(["Other", "Not There"], "", {},
                                         adapter.list_projects()["created"])
        deleted = [c[2][0] for c in calls_named(resolve, "ProjectManager",
                                               "DeleteProject")]
        self.assertEqual(deleted, ["Other"])
        self.assertEqual(result["missing"], ["Not There"])
        self.assertEqual(calls_named(resolve, "ProjectManager",
                                     "CloseProject"), [])
        self.assertIn("Kept", resolve.project_manager.projects)
        self.assertIs(resolve.project_manager.current, project)

    def test_refuses_to_remove_anything_it_did_not_add(self):
        resolve, project, clips = make_world()
        pool = project.media_pool
        users = pool.CreateEmptyTimeline("Timeline 1")
        items = pool.AppendToTimeline([{"mediaPoolItem": clips[0]}])
        adapter, _ = make_adapter(resolve)
        with self.assertRaises(Exception):
            adapter._remove_own_items(users, items)
        self.assertEqual(calls_named(resolve, "Timeline", "DeleteClips"), [])
        self.assertEqual(len(users.all_items()), len(items))


if __name__ == "__main__":
    unittest.main()
