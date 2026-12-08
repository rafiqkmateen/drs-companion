"""The Projects list: list, open and delete projects in DRS's current folder.

Delete works like DRS: no backup copy. Only exactly the names shown are
deleted, re-checked against the current folder's list at delete time; the
open project is closed first only when it is one of those ticked (on real
DRS a close leaves a blank "Untitled Project" with a new id). Also: the
plain message for a DRS older than 21.2.
"""

import json
import os
import unittest

from drs_companion import startup
from drs_companion.__main__ import build_web
from drs_companion.adapter.resolve_adapter import AdapterError
from drs_companion.testing import demo
from drs_companion.testing import fake_resolve as fk
from tests.fake_world import calls_named, make_adapter, make_world
from tests.helpers import PROJECT_DIR, TempDir, choose_demo

CHANGE_CALLS = ("DeleteProject", "CloseProject", "LoadProject",
                "SaveProject", "CreateProject")


def change_calls(resolve):
    return [c for c in resolve.calls if c[1] in CHANGE_CALLS]


class AdapterCase(unittest.TestCase):
    def setUp(self):
        self.resolve, self.project, _ = make_world()  # "City Weekend"
        manager = self.resolve.project_manager
        self.b = self.resolve.add_project("Beach Day", open=False)
        self.c = self.resolve.add_project("Old Test", open=False)
        self.manager = manager
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.own_file = os.path.join(self.root, "own_projects.json")
        self.adapter, self.log = make_adapter(self.resolve,
                                              own_projects_file=self.own_file)
        self.resolve.calls.clear()

    def tearDown(self):
        self.assertEqual(self.resolve.refusals, [])

    def listed(self):
        return list(self.manager.projects)

    def dates(self):
        """Each listed project's creationDate, as the list gives them."""
        return {n: p.created for n, p in self.manager.projects.items()}

    def delete(self, names, folder="", forget=None):
        # Changed on purpose in 0.4.12: the listed dates go too.
        return self.adapter.delete_projects(list(names), folder,
                                            forget or {}, self.dates())

    def open(self, name, folder=""):
        return self.adapter.open_project(name, folder, self.dates())

    def deleted_names(self):
        return [c[2][0] for c in calls_named(self.resolve, "ProjectManager",
                                             "DeleteProject")]


class ListTests(AdapterCase):
    def test_lists_exactly_the_current_folder_and_marks_the_open_one(self):
        found = self.adapter.list_projects()
        self.assertEqual(sorted(found["names"]),
                         ["Beach Day", "City Weekend", "Old Test"])
        self.assertEqual(found["open"], "City Weekend")
        self.assertTrue(found["open_saved"])
        self.assertEqual(found["folder"], "")
        self.assertEqual(change_calls(self.resolve), [])

    def test_never_saved_open_project_is_not_saved(self):
        self.resolve.add_unsaved_project()
        found = self.adapter.list_projects()
        self.assertEqual(found["open"], "Untitled Project")
        self.assertFalse(found["open_saved"])


class DeleteTests(AdapterCase):
    def test_another_project_is_deleted_and_the_open_one_untouched(self):
        result = self.delete(["Beach Day"])
        self.assertEqual(result["deleted"], ["Beach Day"])
        self.assertFalse(result["closed"])
        self.assertEqual(
            [c[2] for c in calls_named(self.resolve, "ProjectManager",
                                       "DeleteProject")], [("Beach Day",)])
        self.assertEqual(calls_named(self.resolve, "ProjectManager",
                                     "CloseProject"), [])
        self.assertIs(self.manager.current, self.project)
        self.assertNotIn("Beach Day", self.listed())
        self.assertIn("Old Test", self.listed())

    def test_folder_changed_since_the_list_is_refused(self):
        self.manager.folder = "Trips"
        with self.assertRaises(AdapterError) as caught:
            self.delete(["Beach Day"])
        self.assertIn("folder", str(caught.exception))
        self.assertEqual(change_calls(self.resolve), [])

    def test_folder_that_cannot_be_read_is_refused(self):
        self.resolve.failures["ProjectManager.GetCurrentFolder"] = None
        with self.assertRaises(AdapterError):
            self.delete(["Beach Day"])
        self.assertEqual(change_calls(self.resolve), [])

    def test_a_shown_name_gone_since_is_reported_and_others_deleted(self):
        del self.manager.projects["Old Test"]
        result = self.delete(["Old Test", "Beach Day"])
        self.assertEqual(result["missing"], ["Old Test"])
        self.assertEqual(result["deleted"], ["Beach Day"])
        self.assertEqual(
            [c[2] for c in calls_named(self.resolve, "ProjectManager",
                                       "DeleteProject")], [("Beach Day",)])

    def test_names_are_compared_exactly(self):
        result = self.delete([" Beach Day", "beach day"])
        self.assertEqual(result["deleted"], [])
        self.assertEqual(sorted(result["missing"]),
                         [" Beach Day", "beach day"])
        self.assertIn("Beach Day", self.listed())

    def test_the_open_project_ticked_is_closed_then_deleted(self):
        for then in ("untitled", None):
            with self.subTest(close_then=then):
                self.setUp()
                self.manager.close_then = then
                self.adapter._clips = {"x": None}
                result = self.delete(["City Weekend", "Beach Day"])
                self.assertTrue(result["closed"])
                self.assertEqual(sorted(result["deleted"]),
                                 ["Beach Day", "City Weekend"])
                names = [c[1] for c in change_calls(self.resolve)]
                # DRS is asked first (it refuses the open project); then
                # saved, for a DRS without Live Save (probe), and closed.
                self.assertEqual(names[:3], ["DeleteProject", "SaveProject",
                                             "CloseProject"])
                self.assertNotIn("City Weekend", self.listed())
                self.assertEqual(self.adapter._clips, {})
                if then == "untitled":
                    blank = self.manager.current
                    self.assertEqual(blank.name, "Untitled Project")
                else:
                    self.assertIsNone(self.manager.current)

    def test_nothing_while_the_open_project_renders(self):
        self.resolve.rendering_elsewhere = True
        with self.assertRaises(AdapterError) as caught:
            self.delete(["Beach Day"])
        self.assertIn("render", str(caught.exception))
        self.assertEqual(change_calls(self.resolve), [])

    def test_open_untitled_project_name_is_never_closed(self):
        self.resolve.add_project("Untitled Project", open=False)
        self.resolve.add_unsaved_project()  # open, never saved, same name
        result = self.delete(["Untitled Project", "Beach Day"])
        self.assertEqual(calls_named(self.resolve, "ProjectManager",
                                     "CloseProject"), [])
        self.assertEqual(self.deleted_names(), ["Beach Day"])
        self.assertEqual(result["deleted"], ["Beach Day"])
        self.assertEqual([n for n, _ in result["failed"]],
                         ["Untitled Project"])
        self.assertIn("Untitled Project", self.listed())

    def test_a_close_that_fails_deletes_nothing_of_that_name(self):
        self.resolve.failures["ProjectManager.CloseProject"] = False
        result = self.delete(["City Weekend", "Beach Day"])
        self.assertFalse(result["closed"])
        self.assertEqual(result["deleted"], ["Beach Day"])
        self.assertEqual([n for n, _ in result["failed"]],
                         ["City Weekend"])
        self.assertIn("City Weekend", self.listed())
        # Asked once while open (refused); never again after a failed close.
        self.assertEqual([c[2] for c in calls_named(
            self.resolve, "ProjectManager", "DeleteProject")].count(
                ("City Weekend",)), 1)

    def test_a_same_named_project_open_from_elsewhere_is_never_closed(self):
        elsewhere = self.resolve.add_unsaved_project("Beach Day")
        result = self.delete(["Beach Day"])
        self.assertEqual(result["deleted"], ["Beach Day"])
        self.assertFalse(result["closed"])
        self.assertEqual(calls_named(self.resolve, "ProjectManager",
                                     "CloseProject"), [])
        self.assertEqual(calls_named(self.resolve, "ProjectManager",
                                     "SaveProject"), [])
        self.assertIs(self.manager.current, elsewhere)
        self.assertNotIn("Beach Day", self.listed())

    def test_the_open_projects_notes_stay_when_a_same_name_is_deleted(self):
        elsewhere = self.resolve.add_unsaved_project("Beach Day")
        self.adapter._own_projects.update({elsewhere.uid, self.b.uid})
        result = self.delete(["Beach Day"], forget={
            "Beach Day": [elsewhere.uid, self.b.uid]})
        self.assertEqual(result["forgotten_ids"], [self.b.uid])
        self.assertIn(elsewhere.uid, self.adapter._own_projects)

    def test_a_save_that_fails_keeps_the_open_project(self):
        self.resolve.failures["ProjectManager.SaveProject"] = False
        result = self.delete(["City Weekend", "Beach Day"])
        self.assertFalse(result["closed"])
        self.assertEqual(result["deleted"], ["Beach Day"])
        self.assertEqual([n for n, _ in result["failed"]],
                         ["City Weekend"])
        self.assertEqual(calls_named(self.resolve, "ProjectManager",
                                     "CloseProject"), [])
        self.assertIs(self.manager.current, self.project)

    def test_a_close_that_leaves_the_project_open_counts_as_failed(self):
        self.resolve.failures["ProjectManager.CloseProject"] = True
        result = self.delete(["City Weekend"])
        self.assertFalse(result["closed"])
        self.assertEqual(result["deleted"], [])
        # Only the first ask while it was open (refused); none after.
        self.assertEqual(self.deleted_names(), ["City Weekend"])
        self.assertIs(self.manager.current, self.project)

    def test_delete_refused_after_a_close_is_three_calls_only(self):
        # Once while open, then twice after the close; never a fourth.
        self.resolve.failures["ProjectManager.DeleteProject"] = False
        result = self.delete(["City Weekend"])
        self.assertEqual(len(calls_named(self.resolve, "ProjectManager",
                                         "DeleteProject")), 3)
        self.assertEqual([n for n, _ in result["failed"]],
                         ["City Weekend"])
        self.assertTrue(result["closed"])
        self.assertEqual(result["deleted"], [])

    def test_a_yes_that_leaves_it_listed_closes_nothing(self):
        self.resolve.failures["ProjectManager.DeleteProject"] = True
        result = self.delete(["City Weekend"])
        self.assertFalse(result["closed"])
        self.assertEqual(calls_named(self.resolve, "ProjectManager",
                                     "CloseProject"), [])
        self.assertIs(self.manager.current, self.project)

    def test_a_late_delete_after_a_close_is_tried_once_more(self):
        self.manager.delete_lags = 1
        result = self.delete(["City Weekend"])
        self.assertEqual(result["deleted"], ["City Weekend"])

    def test_delete_refused_for_another_project_is_one_call(self):
        self.resolve.failures["ProjectManager.DeleteProject"] = False
        result = self.delete(["Beach Day"])
        self.assertEqual(len(calls_named(self.resolve, "ProjectManager",
                                         "DeleteProject")), 1)
        self.assertEqual([n for n, _ in result["failed"]], ["Beach Day"])

    def test_a_list_that_cannot_be_read_again_is_not_a_delete(self):
        real = fk.FakeProjectManager.GetProjectListInCurrentFolder.__wrapped__
        reads = []

        def second_read_fails(fake):
            reads.append(1)
            return real(fake) if len(reads) == 1 else None
        self.resolve.failures[
            "ProjectManager.GetProjectListInCurrentFolder"] = \
            second_read_fails
        result = self.delete(["Beach Day"])
        self.assertEqual(result["deleted"], [])
        self.assertEqual([n for n, _ in result["failed"]], ["Beach Day"])

    def test_refused_while_the_photo_export_runs(self):
        self.adapter._album_running = object()
        self.adapter._album_lock_over = lambda: False
        with self.assertRaises(AdapterError):
            self.delete(["Beach Day"])
        self.assertEqual(change_calls(self.resolve), [])

    def test_notes_of_a_deleted_project_are_forgotten(self):
        self.adapter._own_projects.update({self.b.uid, "kept-id"})
        result = self.delete(["Beach Day"],
                             forget={"Beach Day": [self.b.uid]})
        self.assertEqual(result["forgotten_ids"], [self.b.uid])
        with open(self.own_file, encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertNotIn(self.b.uid, saved)
        self.assertIn("kept-id", saved)

    def test_notes_kept_when_the_delete_failed(self):
        self.adapter._own_projects.add(self.b.uid)
        self.resolve.failures["ProjectManager.DeleteProject"] = False
        result = self.delete(["Beach Day"],
                             forget={"Beach Day": [self.b.uid]})
        self.assertEqual(result["forgotten_ids"], [])
        self.assertIn(self.b.uid, self.adapter._own_projects)


class OpenTests(AdapterCase):
    def test_opens_the_named_project_after_saving_the_open_one(self):
        self.assertEqual(self.open("Beach Day"),
                         "Beach Day")
        self.assertIs(self.manager.current, self.b)
        names = [c[1] for c in change_calls(self.resolve)]
        self.assertEqual(names, ["SaveProject", "LoadProject"])

    def test_never_saved_project_with_work_is_refused(self):
        unsaved = self.resolve.add_unsaved_project()
        unsaved.media_pool.CreateEmptyTimeline("Timeline 1")
        with self.assertRaises(AdapterError) as caught:
            self.open("Beach Day")
        self.assertIn("never been saved", str(caught.exception))
        self.assertEqual(calls_named(self.resolve, "ProjectManager",
                                     "LoadProject"), [])
        self.assertIs(self.manager.current, unsaved)

    def test_a_name_not_in_the_folder_is_refused(self):
        with self.assertRaises(AdapterError):
            self.open("Beach Day ")
        self.assertEqual(change_calls(self.resolve), [])

    def test_refused_while_rendering_or_after_a_folder_change(self):
        self.resolve.rendering_elsewhere = True
        with self.assertRaises(AdapterError):
            self.open("Beach Day")
        self.resolve.rendering_elsewhere = False
        self.manager.folder = "Trips"
        with self.assertRaises(AdapterError):
            self.open("Beach Day")
        self.assertEqual(change_calls(self.resolve), [])

    def test_a_load_that_does_not_switch_is_an_error(self):
        self.resolve.failures["ProjectManager.LoadProject"] = None
        with self.assertRaises(AdapterError) as caught:
            self.open("Beach Day")
        self.assertIn("did not open", str(caught.exception))


class ControllerCase(unittest.TestCase):
    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.places = startup.Places.sandbox(self.root)
        self.resolve = demo.build_resolve()
        self.manager = self.resolve.project_manager
        self.c = build_web(self.places, demo=self.resolve,
                           start_worker=False)
        self.addCleanup(self.c.shutdown)
        self.addCleanup(self.c.wait_idle)
        self.c.first_start = False
        choose_demo(self.c)
        self.c.begin()
        self.assertTrue(self.c.wait_idle())

    def act(self, action, **args):
        ok, error = self.c.action(action, args)
        self.c.wait_idle()
        return ok, error

    def listing(self):
        self.assertEqual(self.act("list_projects"), (True, None))
        return self.c.state()["projects"]

    def plan(self):
        for clip in self.c.state()["clips"][:2]:
            self.act("set_clip", id=clip["id"], picked=True)
        self.assertEqual(self.act("plan_cuts"), (True, None))

    def deletes(self):
        return [c[2][0] for c in calls_named(self.resolve, "ProjectManager",
                                             "DeleteProject")]


class ControllerTests(ControllerCase):
    def test_the_practice_run_lists_pretend_projects(self):
        shown = self.listing()
        self.assertGreaterEqual(len(shown["names"]), 3)
        self.assertEqual(shown["open"], "Sample Trip")
        self.assertIn("version", shown)
        self.assertEqual(self.act("close_projects"), (True, None))
        self.assertIsNone(self.c.state()["projects"])

    def test_forged_and_stale_requests_are_refused(self):
        shown = self.listing()
        other = [n for n in shown["names"] if n != "Sample Trip"][0]
        version = shown["version"]
        bad = [
            {"names": ["Not Listed"], "version": version},
            {"names": [other], "version": version - 1},
            {"names": [other], "version": True if version == 1 else 1.0},
            {"names": [other, other], "version": version},
            {"names": other, "version": version},
            {"names": [], "version": version},
            {"names": [" " + other], "version": version},
            {"names": [other.upper()], "version": version},
            {"names": [7], "version": version},
        ]
        for args in bad:
            with self.subTest(args=args):
                ok, error = self.act("delete_projects", **args)
                self.assertFalse(ok)
                self.assertTrue(error)
        self.assertEqual(self.deletes(), [])

    def test_refused_without_a_list_while_busy_or_closing(self):
        other = "Beach Day"
        ok, _ = self.act("delete_projects", names=[other], version=1)
        self.assertFalse(ok)
        shown = self.listing()
        self.c.render_percent = 0
        ok, _ = self.c.action("delete_projects",
                              {"names": [other],
                               "version": shown["version"]})
        self.assertFalse(ok)
        self.c.render_percent = None
        self.c.drs_closing = True
        ok, _ = self.c.action("delete_projects",
                              {"names": [other],
                               "version": shown["version"]})
        self.assertFalse(ok)
        self.c.drs_closing = False
        self.assertEqual(self.deletes(), [])

    def test_deleting_another_project_lists_again(self):
        shown = self.listing()
        ok, error = self.act("delete_projects", names=["Beach Day"],
                             version=shown["version"])
        self.assertTrue(ok, error)
        self.assertEqual(self.deletes(), ["Beach Day"])
        again = self.c.state()["projects"]
        self.assertNotIn("Beach Day", again["names"])
        self.assertGreater(again["version"], shown["version"])
        self.assertTrue(any("Beach Day" in line["text"]
                            for line in self.c.state()["log"]))
        # The old listing number is refused from now on.
        ok, _ = self.act("delete_projects", names=["Old Test"],
                         version=shown["version"])
        self.assertFalse(ok)

    def test_deleting_the_open_project_clears_picks_and_cuts(self):
        self.plan()
        self.assertTrue(self.c.state()["plan"]["cuts"])
        key = self.c.status.project_id
        self.c.settings.ticked_builtins = ["Cross Dissolve"]
        self.c._store_ticks()
        self.c.save_settings()
        shown = self.listing()
        ok, error = self.act("delete_projects", names=["Sample Trip"],
                             version=shown["version"])
        self.assertTrue(ok, error)
        # Asked once while open (DRS refuses), then again after the close.
        self.assertEqual(self.deletes(), ["Sample Trip", "Sample Trip"])
        state = self.c.state()
        self.assertFalse(state["plan"]["cuts"])
        self.assertEqual(state["clips"], [])
        self.assertIsNone(self.c._project_seen)
        self.assertIsNone(self.c._plan_project_id)
        self.assertEqual(self.c.settings.ticked_builtins, [])
        self.assertIsNone(self.c.settings.ticks_project)
        self.assertNotIn(key, self.c.settings.ticks_by_project)
        with open(self.places.config_path, encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertNotIn(key, saved["ticks_by_project"])
        self.assertNotIn(key, saved["project_names"])
        self.assertTrue(state["connected"])
        self.assertEqual(state["project"], "Untitled Project")

    def test_the_next_projects_own_ticks_survive_deleting_the_open_one(self):
        beach = self.manager.projects["Beach Day"]
        self.c.settings.ticks_by_project[beach.uid] = {
            "builtins": ["Push"], "extra": []}
        self.c.save_settings()
        shown = self.listing()
        ok, error = self.act("delete_projects", names=["Sample Trip"],
                             version=shown["version"])
        self.assertTrue(ok, error)
        shown = self.listing()
        ok, error = self.act("open_project", name="Beach Day",
                             version=shown["version"])
        self.assertTrue(ok, error)
        self.assertEqual(self.c.state()["project"], "Beach Day")
        self.assertEqual(self.c.settings.ticked_builtins, ["Push"])
        with open(self.places.config_path, encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertEqual(saved["ticks_by_project"][beach.uid]["builtins"],
                         ["Push"])

    def delete_open_then_tick_on_the_blank(self):
        shown = self.listing()
        ok, error = self.act("delete_projects", names=["Sample Trip"],
                             version=shown["version"])
        self.assertTrue(ok, error)
        self.assertEqual(self.c.state()["project"], "Untitled Project")
        ok, error = self.act("set_transition", name="Cross Dissolve",
                             on=True)
        self.assertTrue(ok, error)

    def open_beach_day(self):
        shown = self.listing()
        ok, error = self.act("open_project", name="Beach Day",
                             version=shown["version"])
        self.assertTrue(ok, error)
        self.assertEqual(self.c.state()["project"], "Beach Day")

    def test_a_tick_on_the_blank_project_never_replaces_saved_ticks(self):
        beach = self.manager.projects["Beach Day"]
        self.c.settings.ticks_by_project[beach.uid] = {
            "builtins": ["Push"], "extra": []}
        self.c.save_settings()
        self.delete_open_then_tick_on_the_blank()
        self.open_beach_day()
        self.assertEqual(self.c.settings.ticked_builtins, ["Push"])
        with open(self.places.config_path, encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertEqual(saved["ticks_by_project"][beach.uid]["builtins"],
                         ["Push"])

    def test_a_tick_on_the_blank_project_is_not_handed_on(self):
        beach = self.manager.projects["Beach Day"]
        self.delete_open_then_tick_on_the_blank()
        self.open_beach_day()
        self.assertEqual(self.c.settings.ticked_builtins, [])
        self.assertNotIn(beach.uid, self.c.settings.ticks_by_project)

    def test_closed_but_not_deleted_keeps_picks_and_cuts(self):
        self.plan()
        cuts = len(self.c.state()["plan"]["cuts"])
        self.assertTrue(cuts)
        self.c.settings.ticked_builtins = ["Cross Dissolve"]
        self.c._store_ticks()
        self.resolve.failures["ProjectManager.DeleteProject"] = False
        shown = self.listing()
        ok, error = self.act("delete_projects", names=["Sample Trip"],
                             version=shown["version"])
        self.assertTrue(ok, error)
        self.assertIn("Sample Trip", self.manager.projects)
        self.assertEqual(len(self.c.state()["plan"]["cuts"]), cuts)
        self.assertEqual(self.c.settings.ticked_builtins, ["Cross Dissolve"])
        self.assertIsNotNone(self.c.settings.ticks_project)

    def test_a_same_named_project_in_another_folder_keeps_its_notes(self):
        shown = self.listing()
        settings = self.c.settings
        settings.ticks_by_project["elsewhere"] = {"builtins": ["Push"],
                                                  "extra": []}
        settings.project_names["elsewhere"] = {"name": "Beach Day",
                                               "folder": "Trips"}
        settings.ticks_by_project["here"] = {"builtins": ["Push"],
                                             "extra": []}
        # Changed on purpose in 0.4.12: only a record with the listed
        # creationDate is that project's (test_0412_fixes).
        settings.project_names["here"] = {
            "name": "Beach Day", "folder": "",
            "created": self.manager.projects["Beach Day"].created}
        ok, error = self.act("delete_projects", names=["Beach Day"],
                             version=shown["version"])
        self.assertTrue(ok, error)
        self.assertIn("elsewhere", settings.ticks_by_project)
        self.assertIn("elsewhere", settings.project_names)
        self.assertNotIn("here", settings.ticks_by_project)
        self.assertNotIn("here", settings.project_names)

    def test_names_are_recorded_only_for_projects_with_notes(self):
        key = self.c.status.project_id
        self.c.settings.ticked_builtins = []
        self.c._store_ticks()
        self.c.save_settings()
        self.assertNotIn(key, self.c.settings.project_names)
        self.act("set_transition", name="Cross Dissolve", on=True)
        self.c.save_settings()
        # Changed on purpose in 0.4.12: the creationDate is recorded too.
        self.assertEqual(self.c.settings.project_names.get(key),
                         {"name": "Sample Trip", "folder": "",
                          "created": self.manager.current.created})
        self.c.settings.project_names["stray"] = {"name": "X", "folder": ""}
        self.c.save_settings()
        self.assertNotIn("stray", self.c.settings.project_names)

    def test_open_from_the_list_opens_and_starts_fresh(self):
        self.plan()
        shown = self.listing()
        ok, error = self.act("open_project", name="Beach Day",
                             version=shown["version"])
        self.assertTrue(ok, error)
        state = self.c.state()
        self.assertEqual(state["project"], "Beach Day")
        self.assertFalse(state["plan"]["cuts"])
        self.assertIsNone(state["projects"])

    def test_open_refused_for_a_forged_name_or_while_busy(self):
        shown = self.listing()
        ok, _ = self.act("open_project", name="Nope",
                         version=shown["version"])
        self.assertFalse(ok)
        self.c.render_percent = 0
        ok, _ = self.c.action("open_project", {"name": "Beach Day",
                                               "version": shown["version"]})
        self.assertFalse(ok)
        self.c.render_percent = None
        self.assertEqual(calls_named(self.resolve, "ProjectManager",
                                     "LoadProject"), [])


class OldDrsTests(ControllerCase):
    def connect_as(self, version):
        self.resolve.version = version
        self.c.notice = ""
        self.assertEqual(self.act("refresh"), (True, None))
        return self.c.state()["notice"] or ""

    def test_older_than_21_2_is_blocked(self):
        # Changed on purpose in 0.4.8: an old or unreadable DRS is no
        # longer only warned about; it is blocked (test_048_requirements).
        self.connect_as("21.1.3.5")
        blocked = self.c.state()["blocked"]
        self.assertIn("21.1.3.5", blocked["have"])
        self.assertIn("21.2 or newer", blocked["needed"])
        for version, stopped in (("21.2.0.6", False), ("22.0", False),
                                 ("", True), ("abc", True)):
            with self.subTest(version=version):
                self.connect_as(version)
                self.assertEqual(bool(self.c.state()["blocked"]), stopped)


class PagePins(unittest.TestCase):
    def setUp(self):
        path = os.path.join(PROJECT_DIR, "drs_companion", "web", "static",
                            "app.js")
        with open(path, encoding="utf-8") as handle:
            self.js = handle.read()

    def test_delete_asks_once_naming_them_and_sends_what_it_showed(self):
        self.assertTrue("This cannot be undone. There is no backup copy."
                        in self.js)
        self.assertTrue("act('delete_projects', { names, version" in self.js)
        self.assertFalse("without saving" in self.js)

    def test_open_mark_and_question_only_for_a_saved_open_project(self):
        self.assertTrue("isOpen(n) ? h('span', { class: 'mute', text: "
                        "'(open)' })" in self.js)
        self.assertFalse("n === P.open ? h('span'" in self.js)
        self.assertTrue("names.includes(P.open) && P.openSaved) ask +=" in
                        self.js)
        self.assertTrue("is open, so the saved ' + P.open + ' is not "
                        "deleted." in self.js)

    def test_projects_button_and_open_are_there(self):
        self.assertTrue("btn('Projects'" in self.js)
        self.assertTrue("act('open_project'" in self.js)


if __name__ == "__main__":
    unittest.main()
