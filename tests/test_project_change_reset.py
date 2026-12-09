"""A changed or new project starts fresh (fake DRS only).

Never on the first connect, never while DRS works. Choices go back to
their defaults and are saved; the export folder stays.
"""

import json
import os
import unittest

from drs_companion import startup
from drs_companion.__main__ import build_web
from drs_companion.adapter.resolve_adapter import Status
from drs_companion.logic.settings import Settings
from drs_companion.testing import demo
from tests.helpers import TempDir


class WorldCase(unittest.TestCase):
    """The controller on a fake DRS the test can change by hand."""

    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.places = startup.Places.sandbox(self.root)
        self.resolve = demo.build_resolve()
        self.prepare()
        self.c = build_web(self.places, demo=self.resolve,
                           start_worker=False)
        self.addCleanup(self.c.shutdown)
        self.addCleanup(self.c.wait_idle)
        self.c.first_start = False
        self.export = os.path.join(self.root, "Exports")
        os.makedirs(self.export)
        self.c.settings.export_folder = self.export
        self.choose()
        self.c.begin()
        self.assertTrue(self.c.wait_idle(20))

    def prepare(self):
        """Change the fake DRS before the first connect."""

    def choose(self):
        """Change the choices before the first connect."""

    def act(self, action, **args):
        result = self.c.action(action, args)
        self.c.wait_idle(20)
        return result

    def other_project(self, name="Other trip"):
        """Open another project in the fake DRS, as a person would by hand."""
        manager = self.resolve.project_manager
        return manager.CreateProject(name)

    def saved(self):
        with open(self.places.config_path, encoding="utf-8") as handle:
            return json.load(handle)


class ResetCase(WorldCase):
    def choose(self):
        s = self.c.settings
        s.max_total_seconds, s.auto_cuts, s.handle_frames = 30, 4, 40
        s.ticked_builtins = ["Cross Dissolve"]
        s.cut_mode = "marked"

    def make_work(self):
        """Tick, plan, finish, title, still box, photos, Done bar."""
        clips = self.c.state()["clips"]
        for clip in clips[:2]:
            self.act("set_clip", id=clip["id"], picked=True)
        self.act("set_source", source="automatic")
        self.assertEqual(self.act("plan_cuts"), (True, None))
        self.act("set_finishing", key="steady", value=True)
        self.act("set_finishing", key="title", value="Coast")
        self.act("set_talk", alsoRender=True)
        self.act("photo_import", paths=["X:\\S\\SHOT_0201.JPG"])
        chosen = os.path.join(self.root, "Chosen")
        os.makedirs(chosen)
        self.act("photo_browse_folder", folder=chosen)
        self.c.result = {"kind": "done", "title": "Old", "text": "",
                         "path": ""}
        self.act("set_timing", total=25)

    def assert_fresh(self):
        state = self.c.state()
        defaults = Settings()
        self.assertFalse(any(c["picked"] for c in state["clips"]))
        self.assertEqual(state["plan"]["cuts"], [])
        self.assertFalse(state["finishing"]["steady"])
        self.assertEqual(state["finishing"]["title"], "")
        self.assertFalse(state["talk"]["alsoRender"])
        self.assertEqual(state["photos"]["items"], [])
        self.assertEqual(state["photos"]["folder"],
                         os.path.join(self.export, "Pictures"))
        self.assertIsNone(state["result"])
        self.assertEqual(state["timing"]["total"],
                         defaults.max_total_seconds)
        self.assertEqual(state["timing"]["cuts"], defaults.auto_cuts)
        self.assertEqual(state["plan"]["source"], "auto")
        saved = self.saved()
        self.assertEqual(saved["max_total_seconds"],
                         defaults.max_total_seconds)
        self.assertEqual(saved["ticked_builtins"], defaults.ticked_builtins)
        self.assertEqual(saved["export_folder"], self.export)
        self.assertEqual(self.c.settings.export_folder, self.export)

    def test_first_connect_keeps_the_choices(self):
        self.assertEqual(self.c.state()["timing"]["total"], 30)
        self.assertEqual(self.c.settings.ticked_builtins, ["Cross Dissolve"])

    def test_refresh_on_the_same_project_keeps_everything(self):
        self.make_work()
        self.assertEqual(self.act("refresh"), (True, None))
        state = self.c.state()
        self.assertEqual(state["timing"]["total"], 25)
        self.assertTrue(any(c["picked"] for c in state["clips"]))
        self.assertTrue(state["plan"]["cuts"])
        self.assertEqual(len(state["photos"]["items"]), 1)

    def test_another_project_starts_fresh(self):
        self.make_work()
        self.other_project()
        self.assertEqual(self.act("refresh"), (True, None))
        self.assert_fresh()

    def test_new_project_starts_fresh(self):
        self.make_work()
        self.assertEqual(self.act("new_project", name="Fresh trip"),
                         (True, None))
        self.assertEqual(self.c.state()["project"], "Fresh trip")
        self.assert_fresh()

    def test_same_name_other_project_is_still_another_project(self):
        self.make_work()
        status = self.c.status
        twin = Status(True, project=status.project, project_id="other-id")
        with self.c.lock:
            self.c._connected(twin)
        self.c.wait_idle(20)
        self.assertEqual(self.c.state()["timing"]["total"],
                         Settings().max_total_seconds)

    def test_never_while_busy(self):
        self.make_work()
        twin = Status(True, project="Other", project_id="other-id")
        with self.c.lock:
            self.c.render_percent = 0  # a render is being followed
            self.c._connected(twin)
            self.c.render_percent = None
        self.c.wait_idle(20)
        self.assertEqual(self.c.state()["timing"]["total"], 25)
        with self.c.lock:  # once idle, the next connect does it
            self.c._connected(twin)
        self.c.wait_idle(20)
        self.assertEqual(self.c.state()["timing"]["total"],
                         Settings().max_total_seconds)


if __name__ == "__main__":
    unittest.main()
