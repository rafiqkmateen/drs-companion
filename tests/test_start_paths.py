"""Every way to start the app opens the new screens (Edge window).

Nothing here starts a real window or touches real folders: the screens'
start function is replaced, and shortcut checks run on sandbox folders.
"""

import os
import sys
import time
import unittest
from unittest import mock

from drs_companion import __main__ as entry
from drs_companion import startup
from drs_companion.__main__ import build_web
from drs_companion.logic import settings as settings_logic
from drs_companion.logic import shortcut
from tests.helpers import TempDir


class StartPathTests(unittest.TestCase):
    def run_main(self, argv):
        with mock.patch.object(entry, "main_web", return_value=0) as web:
            # A stand-in lock: the real one-copy lock is never taken here.
            code = entry.main(argv, lock=lambda: True)
        return code, web

    def test_no_flag_opens_the_new_screens(self):
        code, web = self.run_main([])
        self.assertEqual(code, 0)
        web.assert_called_once_with([])

    def test_demo_alone_opens_the_new_screens_on_practice(self):
        code, web = self.run_main(["--demo"])
        web.assert_called_once_with(["--demo"])

    def test_old_web_flag_still_works(self):
        code, web = self.run_main(["--web"])
        web.assert_called_once_with([])
        code, web = self.run_main(["--web", "--demo", "--no-window"])
        web.assert_called_once_with(["--demo", "--no-window"])

    def test_unknown_flag_is_refused_plainly(self):
        for flag in ("--sandbox", "--nonsense"):
            code, web = self.run_main([flag])
            self.assertEqual(code, 2)
            web.assert_not_called()

    def test_check_does_not_start_the_screens(self):
        with mock.patch.object(startup, "check_ready",
                               return_value=0) as check:
            code, web = self.run_main(["--check"])
        self.assertEqual(code, 0)
        check.assert_called_once_with()
        web.assert_not_called()

    def test_old_window_is_gone(self):
        self.assertFalse(hasattr(entry, "build_app"))
        with self.assertRaises(ImportError):
            __import__("drs_companion.window")


class CheckReadyTests(unittest.TestCase):
    def check(self, found):
        lines = []
        with TempDir() as root:
            startup.save_browser(root, "edge")
            code = startup.check_ready(print_line=lines.append, folder=root,
                                       find=lambda choice: found)
        return code, lines

    def test_ready_needs_only_python_and_the_browser(self):
        code, lines = self.check(r"C:\edge.exe")
        self.assertEqual(code, 0)
        self.assertIn("ready to start", lines[-1])
        self.assertNotIn("customtkinter", " ".join(lines))

    def test_missing_picked_browser_stops_the_check(self):
        code, lines = self.check(None)
        self.assertEqual(code, 1)
        self.assertIn("Edge", " ".join(lines))
        self.assertNotIn("ready to start", " ".join(lines))

    def test_old_python_is_refused(self):
        with mock.patch.object(startup, "python_ok", return_value=False):
            code, lines = self.check(None)
        self.assertEqual(code, 1)
        self.assertIn("Python", lines[0])


def _wait(controller, until, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        controller.pump()
        if until():
            return True
        time.sleep(0.05)
    return False


@unittest.skipUnless(sys.platform == "win32", "Windows shortcuts")
class ScreensShortcutTests(unittest.TestCase):
    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.places = startup.Places.sandbox(self.root)
        os.makedirs(self.places.desktop)
        self.export = os.path.join(self.root, "Exports")
        os.makedirs(self.export)
        self.link = os.path.join(self.places.desktop,
                                 shortcut.SHORTCUT_NAME)

    def start(self, machine):
        """Start the screens on the practice project, first start done."""
        settings_logic.save_settings(self.places.config_path,
                                     settings_logic.Settings(
                                         export_folder=self.export,
                                         first_start_done=True,
                                         shortcut_machine=machine))
        controller = build_web(self.places, demo=True, shortcut_check=True)
        self.addCleanup(controller.shutdown)
        self.addCleanup(controller.wait_idle)
        self.assertFalse(controller.first_start)
        return controller

    def test_moved_folder_gets_its_shortcut_repaired_on_start(self):
        startup.write_shortcut(self.link, shortcut.wanted_shortcut(
            os.path.join(self.root, "old place")))
        c = self.start(startup.machine_name())
        self.assertTrue(_wait(c, lambda: c.shortcut_action is not None))
        self.assertEqual(c.shortcut_action, "repair")
        info = startup.read_shortcut(self.link)
        self.assertEqual(os.path.normcase(info.working_dir),
                         os.path.normcase(self.places.app_folder))
        self.assertIn("repaired", " ".join(
            line["text"] for line in c.state()["log"]))

    def test_copy_on_a_new_computer_gets_its_shortcut(self):
        c = self.start("OTHER-PC")
        self.assertTrue(_wait(c, lambda: c.shortcut_action is not None))
        self.assertEqual(c.shortcut_action, "create")
        self.assertTrue(os.path.isfile(self.link))
        self.assertEqual(c.settings.shortcut_machine, startup.machine_name())
        saved, _ = settings_logic.load_settings(self.places.config_path)
        self.assertEqual(saved.shortcut_machine, startup.machine_name())

    def test_same_computer_without_a_shortcut_adds_none(self):
        c = self.start(startup.machine_name())
        self.assertTrue(_wait(c, lambda: c.shortcut_action is not None))
        self.assertEqual(c.shortcut_action, "skip")
        self.assertFalse(os.path.exists(self.link))

    def test_practice_and_test_runs_leave_shortcuts_alone(self):
        settings_logic.save_settings(self.places.config_path,
                                     settings_logic.Settings(
                                         export_folder=self.export,
                                         first_start_done=True,
                                         shortcut_machine="OTHER-PC"))
        c = build_web(self.places, demo=True)  # sandbox places: no check
        self.addCleanup(c.shutdown)
        self.addCleanup(c.wait_idle)
        c.wait_idle()
        self.assertIsNone(c.shortcut_action)
        self.assertFalse(os.path.exists(self.link))

    def test_first_start_makes_the_folder_and_the_shortcut(self):
        c = build_web(self.places, demo=True, start_worker=False,
                      shortcut_check=True)
        self.addCleanup(c.shutdown)
        self.addCleanup(c.wait_idle)
        self.assertTrue(c.first_start)
        self.assertEqual(c.action("first_start", {"folder": self.export}),
                         (True, None))
        c.wait_idle()
        self.assertFalse(c.first_start)
        self.assertTrue(os.path.isdir(self.export))
        saved, _ = settings_logic.load_settings(self.places.config_path)
        self.assertTrue(saved.first_start_done)
        self.assertEqual(saved.export_folder, self.export)
        self.assertTrue(os.path.isfile(self.link))
        # the start-up repair check is for later starts, not this one
        self.assertIsNone(c.shortcut_action)


if __name__ == "__main__":
    unittest.main()
