"""Screen fixes on the fake DRS: plain labels, Plan cuts progress, ticks.

No three dots on New project, Import folder, Import photos. Plan cuts
shows its own percent and "Reading clip 1 of 2" (never in render_percent).
A job with no percent shows no number. No transitions are ticked at first;
ticks belong to one project (its id is saved), so another project starts
with none, also after a restart; an older settings file keeps its ticks.
"""

import json
import os
import unittest

from drs_companion import startup
from drs_companion.__main__ import build_web
from drs_companion.adapter.resolve_adapter import Status
from drs_companion.testing import demo
from tests.helpers import TempDir
from tests.test_connect_notice import page_has


def page_text():
    from tests.test_connect_notice import APP_JS
    with open(APP_JS, encoding="utf-8") as handle:
        return handle.read()


class LabelTests(unittest.TestCase):
    def test_no_three_dots(self):
        text = page_text()
        for label in ("New project", "Import folder", "Import photos"):
            self.assertNotIn("'%s…'" % label, text)
            page_has(self, "btn('%s'," % label)


class FirstStartButtonTests(unittest.TestCase):
    """Start works after typing a folder into a box that began empty."""

    def first_start_code(self):
        text = page_text()
        start = text.index("function firstStart(s)")
        return text[start:text.index("\n}\n", start)]

    def test_start_keeps_its_click_when_drawn_empty(self):
        code = self.first_start_code()
        # Drawn as off, btn() leaves no click at all, and typing only
        # changes the look, so Start must never be drawn that way.
        self.assertNotIn("'pri', !ui.firstFolder.trim())", code)
        self.assertIn("btn('Start', () => { const folder = "
                      "ui.firstFolder.trim(); if (folder) "
                      "act('first_start', { folder }); }, 'pri')", code)

    def test_start_still_looks_off_while_empty(self):
        code = self.first_start_code()
        self.assertIn("const off = !ui.firstFolder.trim(); b.disabled = off; "
                      "b.classList.toggle('off', off);", code)


class PagePins(unittest.TestCase):
    def test_no_percent_means_no_number(self):
        page_has(self, "const known = typeof s.job.percent === 'number'")
        page_has(self, "known ? h('b', { text: Math.round(pc) + '%' }) "
                       ": null")

    def test_no_transitions_note(self):
        page_has(self, "'No transitions selected: cuts will be straight. '")
        page_has(self, "onclick: () => { ui.open = 'transitions'; render(); "
                       "} }, 'Choose transitions')")


class WorldCase(unittest.TestCase):
    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.places = startup.Places.sandbox(self.root)

    def start(self, saved=None, resolve=None):
        if saved is not None:
            with open(self.places.config_path, "w", encoding="utf-8") as h:
                json.dump(saved, h)
        self.resolve = resolve or demo.build_resolve()
        c = build_web(self.places, demo=self.resolve, start_worker=False)
        self.addCleanup(c.shutdown)
        c.first_start = False
        c.begin()
        self.assertTrue(c.wait_idle())
        return c

    def saved(self):
        with open(self.places.config_path, encoding="utf-8") as handle:
            return json.load(handle)


class PlanProgressTests(WorldCase):
    def test_job_shows_plan_progress_not_render_percent(self):
        c = self.start()
        c.worker.current_job = "plan_cuts"
        c.adapter.plan_progress = {"percent": 35, "detail":
                                   "Reading clip 1 of 2. Long videos can "
                                   "take several minutes."}
        c._pending.append((_Never(), None, None))  # a job is running
        try:
            job = c.state()["job"]
            self.assertEqual(job["percent"], 35)
            self.assertIn("Reading clip 1 of 2", job["detail"])
            self.assertIsNone(c.render_percent)
        finally:
            c._pending.clear()
            c.worker.current_job = None
            c.adapter.plan_progress = None

    def test_other_jobs_have_no_percent(self):
        c = self.start()
        c._pending.append((_Never(), None, None))
        try:
            self.assertIsNone(c.state()["job"]["percent"])
        finally:
            c._pending.clear()


class _Never:
    def done(self):
        return False

    def running(self):
        return True


class TickTests(WorldCase):
    def test_none_ticked_at_first(self):
        c = self.start()
        on = [x for x in c.state()["transitions"]["items"] if x["on"]]
        self.assertEqual(on, [])
        self.assertEqual(self.saved()["ticks_project"],
                         self.resolve.project_manager.current.uid)

    def test_an_older_settings_file_keeps_its_ticks(self):
        c = self.start({"first_start_done": True,
                        "ticked_builtins": ["Cross Dissolve"]})
        self.assertEqual(c.settings.ticked_builtins, ["Cross Dissolve"])
        self.assertEqual(self.saved()["ticks_project"],
                         self.resolve.project_manager.current.uid)

    def test_same_project_after_a_restart_keeps_ticks(self):
        resolve = demo.build_resolve()
        uid = resolve.project_manager.current.uid
        c = self.start({"first_start_done": True, "ticks_project": uid,
                        "ticked_builtins": ["Cross Dissolve"]}, resolve)
        self.assertEqual(c.settings.ticked_builtins, ["Cross Dissolve"])

    def test_another_project_after_a_restart_starts_with_none(self):
        c = self.start({"first_start_done": True,
                        "ticks_project": "project-from-before",
                        "ticked_builtins": ["Cross Dissolve"],
                        "ticked_extra": ["Whip"]})
        self.assertEqual(c.settings.ticked_builtins, [])
        self.assertEqual(c.settings.ticked_extra, [])
        self.assertEqual(self.saved()["ticked_builtins"], [])

    def test_close_drs_then_another_project_starts_with_none(self):
        c = self.start()
        self.assertEqual(c.action("set_transition",
                                  {"name": "Cross Dissolve", "on": True}),
                         (True, None))
        c.adapter.resolve_process_running = lambda: False
        self.assertEqual(c.action("close_resolve", {}), (True, None))
        c.wait_idle()
        with c.lock:  # DRS's blank project after Launch: nothing changes
            c._connected(Status(True, project="Untitled Project",
                                project_id="blank-id"))
        c.wait_idle()
        self.assertEqual(c.settings.ticked_builtins, ["Cross Dissolve"])
        with c.lock:  # then another real project
            c._connected(Status(True, project="Other", project_id="other"))
        c.wait_idle()
        self.assertEqual(c.settings.ticked_builtins, [])

    def test_blank_project_does_not_take_the_ticks(self):
        c = self.start()
        c.settings.ticked_builtins = ["Cross Dissolve"]
        before = self.saved()["ticks_project"]
        with c.lock:
            c._connected(Status(True, project="Untitled Project",
                                project_id="blank-id"))
        c.wait_idle()
        self.assertEqual(self.saved()["ticks_project"], before)


if __name__ == "__main__":
    unittest.main()
