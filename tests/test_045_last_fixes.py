"""The last 0.4.5 fixes, from a test on real DRS.

New project's Create button and dialog, the new project saved at once,
the "stopped answering" words, and select wording on the page.
"""

import os
import re
import unittest

from drs_companion.web import controller as wc
from tests.fake_world import calls_named, make_adapter, make_world

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(PROJECT_DIR, *parts), encoding="utf-8") as f:
        return f.read()


def new_project_source():
    js = read("drs_companion", "web", "static", "app.js")
    start = js.index("function newProject(s)")
    return js[start:js.index("\n}\n", start)]


class NewProjectDialogPins(unittest.TestCase):
    """The dialog's Create works by mouse and the dialog goes away."""

    def setUp(self):
        self.src = new_project_source()

    def test_create_always_has_its_handler(self):
        # Built with no "off" argument, so btn() always attaches the click;
        # the look is set after, as the first start's Start button does.
        self.assertRegex(self.src, r"btn\('Create project', submit, 'pri'\)")
        self.assertIn("b.disabled = off; b.classList.toggle('off', off)",
                      self.src)

    def test_enter_and_create_share_one_guarded_submit(self):
        self.assertIn("onkeydown: e => { if (e.key === 'Enter') submit();",
                      self.src)
        submit = self.src[self.src.index("const submit"):]
        submit = submit[:submit.index("};") + 2]
        self.assertIn("if (offNow()) return;", submit)
        self.assertIn("act('new_project'", submit)
        guard = self.src[self.src.index("const offNow"):]
        guard = guard[:guard.index("};") + 2]
        self.assertIn("ui.newName.trim()", guard)
        self.assertIn("niu.name", guard)
        self.assertIn("state.busy", guard)

    def test_submit_and_close_leave_the_box_and_draw_again(self):
        for name in ("const submit", "const close"):
            with self.subTest(name=name):
                part = self.src[self.src.index(name):]
                part = part[:part.index("};") + 2]
                self.assertIn("leave()", part)
                self.assertIn("render()", part)
        self.assertIn("document.activeElement.blur()", self.src)


class SavedRightAfterCreate(unittest.TestCase):
    def setUp(self):
        self.resolve, _, _ = make_world()
        self.adapter, self.log = make_adapter(self.resolve)
        self.pm = self.resolve.project_manager

    def test_the_new_project_is_saved_and_listed(self):
        self.assertEqual(self.adapter.create_project("Harbour"), "Harbour")
        names = [c[1] for c in self.resolve.calls
                 if c[1] in ("SaveProject", "CreateProject")]
        self.assertEqual(names, ["SaveProject", "CreateProject",
                                 "SaveProject"])
        self.assertIn("Harbour", self.pm.GetProjectListInCurrentFolder())

    def test_a_failed_save_after_create_is_a_warning_only(self):
        saves = []
        real = type(self.pm).SaveProject

        def second_fails(fake):
            saves.append(1)
            return real.__wrapped__(fake) if len(saves) == 1 else False
        self.resolve.failures["ProjectManager.SaveProject"] = second_fails
        self.assertEqual(self.adapter.create_project("Harbour"), "Harbour")
        self.assertEqual(self.adapter.status().project, "Harbour")
        warned = self.log.texts("warning")
        self.assertTrue(any("Harbour" in t and "saved" in t for t in warned),
                        warned)
        self.assertNotIn("Harbour", self.pm.GetProjectListInCurrentFolder())

    def test_a_save_that_raises_after_create_is_a_warning_only(self):
        saves = []
        real = type(self.pm).SaveProject

        def second_raises(fake):
            saves.append(1)
            if len(saves) == 1:
                return real.__wrapped__(fake)
            raise RuntimeError("no answer")
        self.resolve.failures["ProjectManager.SaveProject"] = second_raises
        self.assertEqual(self.adapter.create_project("Harbour"), "Harbour")
        self.assertTrue(any("Harbour" in t
                            for t in self.log.texts("warning")))


class PretendDrsListsOnlySavedProjects(unittest.TestCase):
    """As seen on DRS 21.2.1.7: a new project is listed once saved."""

    def setUp(self):
        self.resolve, _, _ = make_world()
        self.pm = self.resolve.project_manager

    def test_not_listed_until_saved(self):
        self.assertIsNotNone(self.pm.CreateProject("Harbour"))
        self.assertEqual(self.pm.GetCurrentProject().GetName(), "Harbour")
        self.assertNotIn("Harbour", self.pm.GetProjectListInCurrentFolder())
        self.assertTrue(self.pm.SaveProject())
        self.assertIn("Harbour", self.pm.GetProjectListInCurrentFolder())
        self.assertEqual(self.resolve.refusals, [])

    def test_never_saved_and_left_is_gone(self):
        self.pm.CreateProject("Harbour")
        self.assertIsNotNone(self.pm.LoadProject("City Weekend"))
        self.assertNotIn("Harbour", self.pm.GetProjectListInCurrentFolder())
        self.assertIsNone(self.pm.LoadProject("Harbour"))

    def test_untitled_never_saved_still_blocks(self):
        self.resolve.add_unsaved_project()
        with self.assertRaises(Exception):
            self.pm.SaveProject()


class StoppedAnsweringWords(unittest.TestCase):
    def test_true_whether_drs_closed_or_is_still_open(self):
        for text in (wc.LOST_TEXT,):
            with self.subTest(text=text):
                self.assertTrue(text.startswith(
                    "DaVinci Resolve stopped answering."))
                self.assertIn("closed, press Launch DRS", text)
                self.assertIn("still open", text)
                self.assertIn("Refresh", text)
                self.assertNotIn("Refresh once DRS is open", text)

    def test_the_adapter_says_the_same(self):
        src = read("drs_companion", "adapter", "resolve_adapter.py")
        joined = re.sub(r'"\s+"', "", src)  # one string per message
        self.assertNotIn("stopped answering. Press Refresh.", joined)
        self.assertEqual(joined.count(
            "stopped answering. If DRS has closed, press Launch DRS; if it "
            "is still open, press Refresh."), 2)


class SelectWording(unittest.TestCase):
    def setUp(self):
        self.js = read("drs_companion", "web", "static", "app.js")

    def test_photos_say_select(self):
        self.assertIn("btn('Select all'", self.js)
        self.assertIn("' selected'", self.js)
        self.assertIn("'Selected (' + nT + ')'", self.js)
        self.assertIn("'Export selected photos (' + nT + ')'", self.js)

    def test_no_tick_words_in_page_strings(self):
        strings = re.findall(r"'([^'\\\n]*(?:\\.[^'\\\n]*)*)'", self.js)
        said = [s for s in strings if re.search(r"(?i)\btick", s) and
                s not in ("ticked", "photo_tick", "photo_tick_all")]
        self.assertEqual(said, [])


if __name__ == "__main__":
    unittest.main()
