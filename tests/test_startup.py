"""Start-up: desktop shortcut, sandbox locations, command line."""

import os
import sys
import unittest

from drs_companion import startup
from drs_companion.logic import shortcut
from tests.helpers import TempDir, write_file

APP = r"E:\Apps\DRS Companion"


class EnsureShortcutTests(unittest.TestCase):
    def test_creates_when_missing(self):
        written = []
        with TempDir() as desk:
            action, message = startup.ensure_shortcut(
                desk, APP, reader=lambda p: None,
                writer=lambda p, info: written.append((p, info)))
        self.assertEqual(action, "create")
        self.assertEqual(written[0][0], os.path.join(desk,
                                                     shortcut.SHORTCUT_NAME))
        self.assertIn("added", message)

    def test_repairs_ours_after_a_move(self):
        written = []
        old = shortcut.wanted_shortcut(r"D:\Old\DRS Companion")
        with TempDir() as desk:
            write_file(os.path.join(desk, shortcut.SHORTCUT_NAME), "x")
            action, _ = startup.ensure_shortcut(
                desk, APP, reader=lambda p: old,
                writer=lambda p, info: written.append(info))
        self.assertEqual(action, "repair")
        self.assertEqual(written[0].working_dir, APP)

    def test_never_replaces_someone_elses(self):
        written = []
        other = shortcut.ShortcutInfo(r"C:\Tools\x.exe", "", "", "Other")
        with TempDir() as desk:
            write_file(os.path.join(desk, shortcut.SHORTCUT_NAME), "x")
            action, message = startup.ensure_shortcut(
                desk, APP, reader=lambda p: other,
                writer=lambda p, info: written.append(info))
        self.assertEqual(action, "leave")
        self.assertEqual(written, [])
        self.assertIn("left alone", message)

    def test_writer_failure_is_reported_not_raised(self):
        def writer(path, info):
            raise OSError("Access is denied")

        with TempDir() as desk:
            action, message = startup.ensure_shortcut(
                desk, APP, reader=lambda p: None, writer=writer)
        self.assertEqual(action, "failed")
        self.assertIn("Access is denied", message)

    def test_repair_only_never_creates(self):
        written = []
        with TempDir() as desk:
            action, message = startup.ensure_shortcut(
                desk, APP, reader=lambda p: None,
                writer=lambda p, info: written.append(info),
                repair_only=True)
        self.assertEqual((action, message, written), ("skip", "", []))

    def test_repair_only_still_repairs_ours(self):
        written = []
        old = shortcut.wanted_shortcut(r"D:\Old\DRS Companion")
        with TempDir() as desk:
            write_file(os.path.join(desk, shortcut.SHORTCUT_NAME), "x")
            action, _ = startup.ensure_shortcut(
                desk, APP, reader=lambda p: old,
                writer=lambda p, info: written.append(info),
                repair_only=True)
        self.assertEqual(action, "repair")
        self.assertEqual(len(written), 1)

    def test_no_desktop_folder(self):
        action, _ = startup.ensure_shortcut(None, APP)
        self.assertEqual(action, "failed")


@unittest.skipUnless(sys.platform == "win32", "Windows shortcuts only")
class RealShortcutTests(unittest.TestCase):
    def test_write_then_read_back_inside_the_project(self):
        with TempDir() as desk:
            action, _ = startup.ensure_shortcut(desk, desk)
            self.assertEqual(action, "create")
            path = os.path.join(desk, shortcut.SHORTCUT_NAME)
            self.assertTrue(os.path.isfile(path))
            info = startup.read_shortcut(path)
            self.assertEqual(info.description, shortcut.DESCRIPTION)
            self.assertEqual(os.path.normcase(info.target), os.path.normcase(
                os.path.join(desk, shortcut.LAUNCHER_NAME)))
            again, _ = startup.ensure_shortcut(desk, desk)
            self.assertEqual(again, "ok")


class VideosPlaceTests(unittest.TestCase):
    def test_videos_folder_is_carried_with_the_other_places(self):
        # Videos was detected but reached nothing.
        real = startup.Places.real(APP, env={"USERPROFILE": r"C:\Users\you"},
                                   resolver=lambda key: None)
        self.assertEqual(real.videos, r"C:\Users\you\Videos")
        with TempDir() as root:
            self.assertTrue(os.path.abspath(
                startup.Places.sandbox(root).videos).startswith(
                    os.path.abspath(root)))


class LauncherTextTests(unittest.TestCase):
    def test_launcher_installs_nothing_and_starts_the_screens(self):
        # The screens need only Python and Edge: no first-start install
        # (so no pip failure to explain), and no flag is forced.
        from tests.helpers import PROJECT_DIR
        with open(os.path.join(PROJECT_DIR, "Launch_DRS_Companion.bat"),
                  encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn("pip", text.lower())
        self.assertNotIn("customtkinter", text)
        self.assertIn("-m drs_companion %*", text)
        self.assertNotIn("--web", text)


class MachineTests(unittest.TestCase):
    def test_full_check_on_a_new_computer_repair_only_on_the_same(self):
        # A copy moved to another laptop gets its shortcut there.
        self.assertEqual(startup.shortcut_mode("LAPTOP-A", "LAPTOP-A"),
                         "repair")
        self.assertEqual(startup.shortcut_mode("LAPTOP-A", "LAPTOP-B"),
                         "full")
        self.assertEqual(startup.shortcut_mode(None, "LAPTOP-B"), "full")
        self.assertTrue(startup.machine_name())


class SandboxTests(unittest.TestCase):
    def test_sandbox_points_every_location_inside(self):
        with TempDir() as root:
            places = startup.Places.sandbox(root)
            for path in (places.desktop, places.config_path,
                         places.downloads, places.lut_root):
                self.assertTrue(os.path.abspath(path).startswith(
                    os.path.abspath(root)), path)
            self.assertTrue(all(r.startswith(root)
                                for r in places.template_roots))
            # There is no default export folder.
            self.assertFalse(hasattr(places, "export_default"))

    def test_real_places_use_windows_locations(self):
        env = {"USERPROFILE": r"X:\P\someone", "PROGRAMDATA": r"X:\PD",
               "APPDATA": r"X:\AD", "PROGRAMFILES": r"X:\PF"}
        places = startup.Places.real(APP, env=env, resolver=lambda i: None)
        self.assertEqual(places.config_path, os.path.join(APP, "config.json"))
        self.assertEqual(places.desktop, os.path.join(env["USERPROFILE"],
                                                      "Desktop"))
        self.assertEqual(places.ffmpeg_dir, APP)


class CommandLineTests(unittest.TestCase):
    # The start flags and --check are tested in test_start_paths.
    def test_python_version_gate(self):
        self.assertTrue(startup.python_ok((3, 10, 0)))
        self.assertFalse(startup.python_ok((3, 9, 18)))


if __name__ == "__main__":
    unittest.main()
