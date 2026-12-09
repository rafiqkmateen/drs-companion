"""Connect notice, old Done bar, picked total (fake DRS)."""

import os
import unittest

from drs_companion import startup
from drs_companion.__main__ import build_web
from drs_companion.adapter.resolve_adapter import Status
from tests.helpers import TempDir

APP_JS = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "drs_companion", "web", "static", "app.js")


def read_js():
    with open(APP_JS, encoding="utf-8") as handle:
        return handle.read()


def page_has(case, text, name=APP_JS):
    """Assert the page file holds ``text`` without printing all of it."""
    path = os.path.join(os.path.dirname(APP_JS), os.path.basename(name))
    with open(path, encoding="utf-8") as handle:
        case.assertTrue(text in handle.read(), "missing: " + text)


class WebCase(unittest.TestCase):
    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.places = startup.Places.sandbox(self.root)
        self.c = build_web(self.places, demo=True, start_worker=False)
        self.addCleanup(self.c.shutdown)
        self.addCleanup(self.c.wait_idle)
        self.c.first_start = False
        self.c.begin()
        self.assertTrue(self.c.wait_idle())

    def act(self, action, **args):
        result = self.c.action(action, args)
        self.c.wait_idle()
        return result


class ConnectNoticeTests(WebCase):
    def test_not_open_notice_goes_once_connected(self):
        with self.c.lock:
            self.c._connected(Status(False, message="Resolve is not open."))
        self.assertEqual(self.c.state()["notice"], "Resolve is not open.")
        self.c.do_refresh()  # an internal refresh, as after an import
        self.c.wait_idle()
        state = self.c.state()
        self.assertTrue(state["connected"])
        self.assertEqual(state["notice"], "")

    def test_a_real_error_survives_a_refresh(self):
        with self.c.lock:
            self.c._show_error(ValueError("boom"))
        self.c.do_refresh()
        self.c.wait_idle()
        # Shown in plain words (the raw text goes to the log file only).
        self.assertIn("The app hit an error", self.c.state()["notice"])


class OldResultTests(WebCase):
    def test_new_work_clears_the_old_done_bar(self):
        # Only presses that start work: a refused press keeps the Done bar
        # (RefusedKeepsTests in test_previews_and_lost_jobs), so clips are
        # picked first and the photo presses (no photos here) are left out.
        self.act("auto_pick")
        for name in ("refresh", "plan_cuts", "build"):
            self.c.result = {"kind": "done", "title": "Old", "text": "",
                             "path": ""}
            self.c.notice = "old note"
            self.c.action(name, {})
            self.c.wait_idle()
            result = self.c.state()["result"]
            self.assertFalse(result and result["title"] == "Old", name)
            self.assertNotEqual(self.c.state()["notice"], "old note", name)

    def test_small_actions_keep_it(self):
        self.c.result = {"kind": "done", "title": "Old", "text": "",
                         "path": ""}
        self.act("set_timing", total=30)
        self.assertEqual(self.c.state()["result"]["title"], "Old")

    def test_done_bar_shows_the_build_buttons(self):
        page_has(self, "btn('Close', () => act('dismiss_result')), "
                 "buildButtons(s))")


class PickedTotalTests(WebCase):
    def test_clips_carry_their_full_seconds(self):
        clips = self.c.state()["clips"]
        self.assertTrue(clips)
        for row, facts in zip(clips, self.c.facts):
            if facts.fps and facts.frames:
                self.assertAlmostEqual(row["seconds"],
                                       facts.frames / facts.fps, places=1)
        page_has(self, "' picked' + (picked ? ' · ' + "
                 "Math.round(pickedSecs)")


if __name__ == "__main__":
    unittest.main()
