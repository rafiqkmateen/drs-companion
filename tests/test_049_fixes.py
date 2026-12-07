"""0.4.9: the version block holds through a hang, plainer words for a DRS
that will not say its version, the newer-version box reads text safely,
and no public file names a file the public copy leaves out.
"""

import json
import os
import re
import threading
import unittest

from drs_companion.adapter.resolve_adapter import AdapterError, Status
from drs_companion.logic import requirements as req
from drs_companion.logic import settings as settings_logic
from drs_companion import startup
from drs_companion.__main__ import build_web
from drs_companion.testing import demo
from drs_companion.web import controller as wc
from tests import test_048_requirements as earlier
from tests.helpers import PROJECT_DIR, TempDir
from tests.test_connect_notice import page_has


class HangCase(earlier.ControllerCase):
    """A DRS whose calls hang: the not-answering wait is made short."""
    auto_watch = True

    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, wc, "NOT_ANSWERING_SECONDS",
                        wc.NOT_ANSWERING_SECONDS)
        wc.NOT_ANSWERING_SECONDS = 0.2

    def hang(self):
        hold = threading.Event()
        self.addCleanup(hold.set)  # runs before the controller shuts down
        self.resolve.hold = hold
        self.assertTrue(self.until(lambda: self.c.not_answering))
        return hold

    def release(self, hold):
        self.resolve.hold = None
        hold.set()


class BlockedHangTests(HangCase):
    """A DRS that does not qualify (21.1) hangs while it is checked again."""

    def assert_still_blocked(self):
        self.assertTrue(self.c.blocked)
        state = self.c.state()
        self.assertIsNotNone(state["blocked"])
        self.assertFalse(state["connected"])
        ok, error = self.c.action("new_project", {})
        self.assertFalse(ok)
        self.assertEqual(error, req.BLOCKED_REFUSED_TEXT)

    def test_the_block_stays_on_while_drs_hangs(self):
        self.assertTrue(self.c.blocked)
        hold = self.hang()
        self.assert_still_blocked()
        self.assertNotEqual(self.c.state()["notice"], wc.NOT_ANSWERING_TEXT)
        self.release(hold)
        self.assertTrue(self.until(lambda: not self.c.not_answering))
        self.c.pump()
        self.assert_still_blocked()

    def test_the_block_stays_when_drs_runs_but_does_not_answer(self):
        # Try again while DRS runs but no longer answers scripts.
        self.c._connected(Status(False, resolve_running=True,
                                 message="DaVinci Resolve is running but "
                                         "does not answer."))
        self.assert_still_blocked()
        self.c._connect_failed(AdapterError("DRS stopped answering."))
        self.assert_still_blocked()

    def test_close_drs_then_launch_drs_works_as_the_card_says(self):
        hold = self.hang()
        self.resolve.has_quit = True  # the person ended DRS
        self.release(hold)
        self.assertTrue(self.until(lambda: not self.c.blocked))
        self.assertIsNone(self.c.state()["blocked"])
        self.assertEqual(self.c.action("launch_resolve", {}), (True, None))

    def test_the_block_goes_once_drs_has_closed(self):
        self.c._connected(Status(False, resolve_running=False,
                                 message="DaVinci Resolve is not open."))
        self.assertFalse(self.c.blocked)
        self.assertIsNone(self.c.state()["blocked"])


class QualifyingHangTests(HangCase):
    """A DRS that qualifies still gets the usual not-answering screen."""
    version = "21.2.1.7"

    def test_a_qualifying_drs_that_hangs_shows_not_answering(self):
        self.assertTrue(self.c.state()["connected"])
        hold = self.hang()
        state = self.c.state()
        self.assertFalse(state["connected"])
        self.assertIsNone(state["blocked"])
        self.assertEqual(state["notice"], wc.NOT_ANSWERING_TEXT)
        self.assertFalse(self.c.blocked)
        self.release(hold)
        self.assertTrue(self.until(lambda: self.c.state()["connected"]))


class UnclearAnswerWordsTests(unittest.TestCase):
    def test_a_drs_that_will_not_say_is_described_truthfully(self):
        for version, studio in (("", None), ("", True), ("21.2.1.7", None)):
            with self.subTest(version=version, studio=studio):
                text = req.have_text("", version, studio)
                self.assertIn("may have crashed", text)
                self.assertIn("not be answering", text)

    def test_clear_answers_keep_their_words(self):
        self.assertNotIn("crashed", req.have_text("DaVinci Resolve",
                                                  "20.2.1", False))
        self.assertNotIn("crashed", req.have_text(
            "DaVinci Resolve Studio", "21.1.3.5", True))

    def test_the_card_says_what_the_person_can_do(self):
        page_has(self, "DRS may have crashed or not be answering.")
        page_has(self, "end DaVinci Resolve in Task Manager")
        # The blocked card has no Launch DRS: it shows once DRS has closed.
        page_has(self, "Companion then shows Launch DRS")
        with open(os.path.join(PROJECT_DIR, "drs_companion", "web",
                               "static", "app.js"), encoding="utf-8") as h:
            self.assertNotIn("press Launch DRS here", h.read())

    def test_both_guides_say_it_too(self):
        for name in ("install-guide.md", "how-to-use.md"):
            with self.subTest(name):
                with open(os.path.join(PROJECT_DIR, "docs", name),
                          encoding="utf-8") as handle:
                    text = handle.read()
                flat = " ".join(text.split())
                for wanted in ("may have crashed", "Task Manager",
                               "Waiting for DaVinci Resolve Studio 21.2 or "
                               "newer",
                               "**Launch DRS** only once DRS has closed",
                               "External scripting"):
                    self.assertTrue(wanted in flat, wanted)
                self.assertFalse("only **Launch DRS**, **Try again** and "
                                 "**Close Companion** work" in flat)


class UpdateBoxTextTests(unittest.TestCase):
    """The newer-version box: text forms of "off" must save off."""

    def start(self):
        tmp = TempDir()
        root = tmp.__enter__()
        self.addCleanup(tmp.__exit__, None, None, None)
        self.places = startup.Places.sandbox(root)
        c = build_web(self.places, demo=demo.build_resolve(),
                      start_worker=False)
        self.addCleanup(c.shutdown)
        c.first_start = False
        c.begin()
        self.assertTrue(c.wait_idle())
        return c

    def saved(self):
        with open(self.places.config_path, encoding="utf-8") as handle:
            return json.load(handle)["update_check"]

    def test_text_forms_of_off_save_off(self):
        c = self.start()
        for value in ("false", "False", "FALSE", " false ", "0", "off",
                      "no", "", None, 0, [], {}, "anything"):
            with self.subTest(value=value):
                c.action("set_update_check", {"on": True})
                self.assertIs(self.saved(), True)
                self.assertEqual(c.action("set_update_check", {"on": value}),
                                 (True, None))
                self.assertIs(self.saved(), False)
                loaded, _ = settings_logic.load_settings(
                    self.places.config_path)
                self.assertFalse(loaded.update_check)

    def test_forms_of_on_save_on(self):
        c = self.start()
        for value in (True, "true", "True", "on", "yes", "1", 1):
            with self.subTest(value=value):
                c.action("set_update_check", {"on": False})
                self.assertIs(self.saved(), False)
                c.action("set_update_check", {"on": value})
                self.assertIs(self.saved(), True)


class OtherSwitchTextTests(UpdateBoxTextTests):
    """Photo previews and the finishing switches read text the same way."""

    def test_photo_previews_text_off_saves_off(self):
        c = self.start()
        for value in ("false", "0", "off", "", None, "anything"):
            with self.subTest(value=value):
                c.action("set_photo_previews", {"on": True})
                c.action("set_photo_previews", {"on": value})
                with open(self.places.config_path, encoding="utf-8") as h:
                    self.assertIs(json.load(h)["photo_previews"], False)
        c.action("set_photo_previews", {"on": "true"})
        with open(self.places.config_path, encoding="utf-8") as h:
            self.assertIs(json.load(h)["photo_previews"], True)

    def test_finishing_switch_text_off_is_off(self):
        c = self.start()
        for value in ("false", "0", "off", "", None):
            with self.subTest(value=value):
                c.action("set_finishing", {"key": "steady", "value": True})
                self.assertIs(c.finishing["steady"], True)
                c.action("set_finishing", {"key": "steady", "value": value})
                self.assertIs(c.finishing["steady"], False)
        c.action("set_finishing", {"key": "title", "value": "My trip"})
        self.assertEqual(c.finishing["title"], "My trip")

    def test_also_render_on_still_photo_text_off_is_off(self):
        c = self.start()
        for value in ("false", "0", "off", ""):
            with self.subTest(value=value):
                c.action("set_talk", {"alsoRender": True})
                self.assertIs(c.talk["alsoRender"], True)
                c.action("set_talk", {"alsoRender": value})
                self.assertIs(c.talk["alsoRender"], False)

    def test_build_render_text_off_does_not_render(self):
        c = self.start()
        for clip in c.state()["clips"][:2]:
            c.action("set_clip", {"id": clip["id"], "picked": True})
        c.action("plan_cuts", {})
        self.assertTrue(c.wait_idle())
        ok, error = c.action("build", {"render": "false"})
        self.assertTrue(ok, error)
        self.assertIs(c._render_asked, False)
        c.wait_idle(30)

    # The update box's own tests are in UpdateBoxTextTests.
    test_text_forms_of_off_save_off = None
    test_forms_of_on_save_on = None


class RefusalWordsTests(unittest.TestCase):
    def test_the_refusal_is_true_for_a_crashed_drs(self):
        text = req.BLOCKED_REFUSED_TEXT
        self.assertNotIn("once it is open", text)
        self.assertIn("21.2", text)
        self.assertIn("crashed", text)
        self.assertIn("Launch DRS", text)


class AfterBlockedDrsClosedTests(HangCase):
    """An unqualified DRS closed: nothing works until a qualifying one
    answers, except Launch DRS, Try again and Close Companion."""

    ALLOWED = ("refresh", "quit", "launch_resolve")

    def close_drs(self):
        self.assertTrue(self.c.blocked)
        self.resolve.has_quit = True  # the person ended DRS
        self.assertTrue(self.until(lambda: not self.c.blocked))

    def assert_only_allowed(self):
        names = sorted(n[3:] for n in dir(self.c) if n.startswith("do_"))
        names += ["photo_import", "photo_export", "photo_tick",
                  "photo_browse_folder", "photo_album_only"]
        config = self.places.config_path
        before = os.path.getmtime(config) if os.path.exists(config) else None
        args = {"set_update_check": {"on": False},
                "set_photo_previews": {"on": False},
                "set_timing": {"total": 30},
                "set_finishing": {"key": "steady", "value": True}}
        for name in names:
            if name in self.ALLOWED:
                continue
            with self.subTest(name):
                ok, error = self.c.action(name, args.get(name, {}))
                self.assertFalse(ok)
                self.assertEqual(error, req.UNPROVEN_REFUSED_TEXT)
        self.c.wait_idle()
        after = os.path.getmtime(config) if os.path.exists(config) else None
        self.assertEqual(before, after)  # nothing saved

    def test_nothing_but_launch_try_again_and_close_after_it_closed(self):
        self.close_drs()
        self.assert_only_allowed()

    def test_nor_while_drs_starts_again(self):
        self.close_drs()
        self.c._drs_starting()
        self.assert_only_allowed()

    def test_the_page_is_told_why(self):
        self.assertIsNone(self.c.state()["unproven"])  # the card says it
        self.close_drs()
        state = self.c.state()
        self.assertIsNone(state["blocked"])
        self.assertEqual(state["unproven"]["needed"], req.NEEDED_TEXT)
        page_has(self, "function unprovenCard(s)")
        page_has(self, "else if (s.unproven && !s.connected) "
                 "out.push(unprovenCard(s));")
        page_has(self, "btn('Help', () => { ui.help = true; render(); }, "
                 "'', !!s.blocked || !!s.unproven)")
        page_has(self, "hash === 'unproven'")

    def test_the_page_knows_whether_drs_still_runs(self):
        self.close_drs()
        self.assertIs(self.c.state()["unproven"]["running"], False)
        # DRS open again but not answering scripts (for example External
        # scripting off): Launch DRS would be refused, so the page must
        # not offer it.
        self.c._connected(Status(False, resolve_running=True,
                                 message="DaVinci Resolve is running but "
                                         "does not answer."))
        state = self.c.state()
        self.assertIsNone(state["blocked"])
        self.assertIs(state["unproven"]["running"], True)
        self.c.adapter.resolve_process_running = lambda: True
        ok, error = self.c.action("launch_resolve", {})
        self.assertFalse(ok)
        self.assertEqual(error, wc.ALREADY_RUNNING_TEXT)

    def test_the_card_offers_only_what_works(self):
        page_has(self, "const offerLaunch = !s.drsStarting && !u.running;")
        page_has(self, "offerLaunch ? btn('Launch DRS'")
        page_has(self, "External scripting using: Local")
        page_has(self, "hash === 'unprovenrunning'")

    def test_launch_drs_works_and_the_same_drs_is_blocked_again(self):
        self.close_drs()
        self.assertEqual(self.c.action("launch_resolve", {}), (True, None))
        self.assertTrue(self.until(lambda: self.c.blocked))

    def test_an_upgraded_drs_gets_through(self):
        self.close_drs()
        self.resolve.version = "21.2.1.7"
        self.assertEqual(self.c.action("launch_resolve", {}), (True, None))
        self.assertTrue(self.until(lambda: self.c.state()["connected"]))
        self.assertIsNone(self.c.state()["unproven"])
        self.assertEqual(self.c.action("set_update_check", {"on": True}),
                         (True, None))


class PublicFileTests(unittest.TestCase):
    """Files that go public name no file the public copy leaves out."""

    # Written in pieces so this file does not find itself.
    LEFT_OUT = [re.compile(p) for p in (
        "live" + "_smoke", "live" + "_check_", "live" + "_import_shim",
        "rows123" + "_check_scripts", "test" + "_plain_copy",
        r"(?i)live\s+(check\s+)?L-[A-Z]{1,2}\b",
        r"(?i)\bhis\s+" + "order", r"(?i)\blive[ -]check",
        # Labels of the checks on real DRS: L, P or F, a dash, then one or
        # two capitals or a number.
        r"(?<![\w-])[LPF]-(?:[A-Z]{1,2}|[0-9]{1,2})\b")]

    def public_files(self):
        for name in ("install-guide.md", "how-to-use.md"):
            yield os.path.join(PROJECT_DIR, "docs", name)
        for top in ("drs_companion", "tests"):
            for folder, subdirs, names in os.walk(os.path.join(PROJECT_DIR,
                                                               top)):
                subdirs[:] = [d for d in subdirs
                              if d not in ("__pycache__", "_work")]
                for name in names:
                    if any(p.search(name) for p in self.LEFT_OUT) or \
                            name.startswith("test" + "_live_"):
                        continue  # itself left out of the public copy
                    if name.endswith((".py", ".js", ".html", ".css")):
                        yield os.path.join(folder, name)

    def test_no_left_out_file_or_private_order_is_named(self):
        found = []
        for path in self.public_files():
            with open(path, encoding="utf-8", errors="replace") as handle:
                for number, line in enumerate(handle, start=1):
                    for pattern in self.LEFT_OUT:
                        if pattern.search(line):
                            found.append("%s:%d" % (path, number))
        self.assertEqual(found, [])


# The version pin moved to test_0410_fixes.py in 0.4.10.


if __name__ == "__main__":
    unittest.main()
