"""Tests for folder detection and the export-folder rules."""

import os
import sys
import unittest

from drs_companion.logic import paths
from tests.helpers import TempDir, write_file

FAKE_ENV = {
    "USERPROFILE": r"X:\Profiles\someone",
    "PROGRAMDATA": r"X:\ProgramData",
    "APPDATA": r"X:\Profiles\someone\AppData\Roaming",
    "PROGRAMFILES": r"X:\Program Files",
}


class KnownFolderTests(unittest.TestCase):
    def test_uses_windows_resolver_first(self):
        seen = []

        def resolver(folder_id):
            seen.append(folder_id)
            return r"D:\Elsewhere\Downloads"

        self.assertEqual(paths.downloads_folder(FAKE_ENV, resolver),
                         r"D:\Elsewhere\Downloads")
        self.assertEqual(seen, [paths.KNOWN_FOLDER_IDS["downloads"]])

    def test_falls_back_to_profile_when_resolver_fails(self):
        def resolver(folder_id):
            return None

        self.assertEqual(paths.downloads_folder(FAKE_ENV, resolver),
                         os.path.join(FAKE_ENV["USERPROFILE"], "Downloads"))
        self.assertEqual(paths.videos_folder(FAKE_ENV, resolver),
                         os.path.join(FAKE_ENV["USERPROFILE"], "Videos"))
        self.assertEqual(paths.desktop_folder(FAKE_ENV, resolver),
                         os.path.join(FAKE_ENV["USERPROFILE"], "Desktop"))

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_real_known_folders_resolve_on_windows(self):
        # Checks the folder IDs against Windows itself: each resolves to a
        # different folder. Skipped where Windows has no such folders.
        found = {key: paths.known_folder(key)
                 for key in paths.KNOWN_FOLDER_IDS}
        if not all(found.values()):
            self.skipTest("Windows did not return every known folder")
        self.assertEqual(len(set(found.values())), len(found))
        for path in found.values():
            self.assertTrue(os.path.isabs(path), path)


class DefaultLocationTests(unittest.TestCase):
    def test_no_default_export_folder(self):
        self.assertFalse(hasattr(paths, "default_export_folder"))

    def test_resolve_lut_root(self):
        self.assertEqual(
            paths.resolve_lut_root(FAKE_ENV),
            os.path.join(FAKE_ENV["PROGRAMDATA"], "Blackmagic Design",
                         "DaVinci Resolve", "Support", "LUT"))

    def test_template_roots(self):
        roots = paths.template_roots(FAKE_ENV)
        self.assertEqual(roots[0], os.path.join(
            FAKE_ENV["APPDATA"], "Blackmagic Design", "DaVinci Resolve",
            "Support", "Fusion", "Templates"))
        self.assertEqual(roots[1], os.path.join(
            FAKE_ENV["PROGRAMDATA"], "Blackmagic Design", "DaVinci Resolve",
            "Fusion", "Templates"))

    def test_scripting_locations(self):
        self.assertTrue(paths.resolve_script_modules(FAKE_ENV).endswith(
            os.path.join("Developer", "Scripting", "Modules")))
        self.assertTrue(paths.resolve_script_lib(FAKE_ENV).endswith(
            "fusionscript.dll"))
        self.assertTrue(paths.resolve_executable(FAKE_ENV).endswith(
            "Resolve.exe"))

    def test_missing_environment_gives_none(self):
        self.assertIsNone(paths.resolve_lut_root({}))
        self.assertEqual(paths.template_roots({}), [])


class FfmpegTests(unittest.TestCase):
    def test_prefers_bin_folder(self):
        with TempDir() as app:
            exe = write_file(os.path.join(app, "bin", "ffmpeg.exe"), "x")
            self.assertEqual(paths.find_ffmpeg(app, which=lambda n: None), exe)

    def test_falls_back_to_path_then_none(self):
        with TempDir() as app:
            self.assertEqual(
                paths.find_ffmpeg(app, which=lambda n: r"Y:\tools\ffmpeg.exe"),
                r"Y:\tools\ffmpeg.exe")
            self.assertIsNone(paths.find_ffmpeg(app, which=lambda n: None))


class ExportFolderTests(unittest.TestCase):
    def test_existing_folder_is_ok(self):
        with TempDir() as root:
            result = paths.ensure_folder(root)
            self.assertTrue(result.ok)
            self.assertFalse(result.created)

    def test_missing_folder_is_created(self):
        with TempDir() as root:
            target = os.path.join(root, "My video work", "Davinci")
            result = paths.ensure_folder(target)
            self.assertTrue(result.ok)
            self.assertTrue(result.created)
            self.assertTrue(os.path.isdir(target))

    def test_cannot_create_reports_plainly(self):
        def broken_makedirs(path, exist_ok=False):
            raise PermissionError("Access is denied")

        result = paths.ensure_folder(r"Q:\nowhere\Davinci",
                                     makedirs=broken_makedirs)
        self.assertFalse(result.ok)
        self.assertIn("could not be created", result.message)
        self.assertIn(r"Q:\nowhere\Davinci", result.message)

    def test_a_file_in_the_way_is_not_ok(self):
        with TempDir() as root:
            blocker = write_file(os.path.join(root, "Davinci"), "x")
            result = paths.ensure_folder(blocker)
            self.assertFalse(result.ok)

    def test_empty_path_is_not_ok(self):
        self.assertFalse(paths.ensure_folder("").ok)

    def test_first_start_asks_with_an_empty_box(self):
        decision = paths.decide_export_folder(None, FAKE_ENV)
        self.assertTrue(decision.ask)
        self.assertIsNone(decision.prefill)
        self.assertIsNone(decision.folder)

    def test_saved_missing_folder_is_created_again(self):
        with TempDir() as root:
            saved = os.path.join(root, "gone", "Davinci")
            decision = paths.decide_export_folder(saved, FAKE_ENV)
            self.assertFalse(decision.ask)
            self.assertEqual(decision.folder, saved)
            self.assertTrue(os.path.isdir(saved))
            self.assertIn("created again", decision.message)

    def test_saved_folder_that_cannot_be_created_asks_again(self):
        def broken_makedirs(path, exist_ok=False):
            raise OSError("The device is not ready")

        decision = paths.decide_export_folder(
            r"Q:\drive gone\Davinci", FAKE_ENV, makedirs=broken_makedirs)
        self.assertTrue(decision.ask)
        # Never silently moved elsewhere: the prompt shows the saved folder.
        self.assertEqual(decision.prefill, r"Q:\drive gone\Davinci")
        self.assertIsNone(decision.folder)
        self.assertIn("could not be created", decision.message)


if __name__ == "__main__":
    unittest.main()
