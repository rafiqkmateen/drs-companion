"""0.4.5: Import folder remembers, looks inside subfolders; Refresh re-reads
color files (fake DRS only).

* The folder box starts where the last import was picked; a folder that has
  gone falls back to its nearest existing parent, then to Downloads.
* A folder with no media of its own is looked into, a few levels deep, with
  a cap on the number of files; hidden and system folders and junctions are
  never entered.
* Refresh reads DRS's color file folder again.
"""

import os
import unittest

from drs_companion import startup
from drs_companion.__main__ import build_web
from drs_companion.adapter.resolve_adapter import AdapterError
from drs_companion.logic import files
from drs_companion.logic import settings as settings_logic
from drs_companion.testing import demo
from tests.fake_world import make_adapter, make_world
from tests.helpers import TempDir, write_file


def touch(*parts):
    path = os.path.join(*parts)
    write_file(path, "x")
    return path


class NestedFilesTests(unittest.TestCase):
    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)

    def test_dcim_folders_are_found(self):
        one = touch(self.root, "DCIM", "100MEDIA", "CLIP_0001.MP4")
        two = touch(self.root, "DCIM", "101MEDIA", "CLIP_0002.MOV")
        touch(self.root, "DCIM", "100MEDIA", "CLIP_0001.LRV")
        found, over = files.nested_media_files(self.root)
        self.assertEqual(found, [one, two])
        self.assertFalse(over)

    def test_depth_limit(self):
        touch(self.root, "a", "b", "c", "d", "deep.mp4")
        ok = touch(self.root, "a", "b", "c", "three.mp4")
        found, _ = files.nested_media_files(self.root)
        self.assertEqual(found, [ok])

    def test_cap_says_over(self):
        for n in range(6):
            touch(self.root, "sub", "c%d.mp4" % n)
        found, over = files.nested_media_files(self.root, max_files=5)
        self.assertTrue(over)

    def test_hidden_and_dollar_folders_are_skipped(self):
        touch(self.root, ".hidden", "a.mp4")
        touch(self.root, "$RECYCLE.BIN", "b.mp4")
        found, _ = files.nested_media_files(self.root)
        self.assertEqual(found, [])

    def test_junction_is_not_followed(self):
        try:
            import _winapi
            make = _winapi.CreateJunction
        except (ImportError, AttributeError):
            self.skipTest("junctions can only be made on Windows")
        target = os.path.join(self.root, "elsewhere")
        touch(target, "far.mp4")
        holder = os.path.join(self.root, "pick")
        os.makedirs(holder)
        make(target, os.path.join(holder, "link"))
        found, _ = files.nested_media_files(holder)
        self.assertEqual(found, [])


class AdapterImportTests(unittest.TestCase):
    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.resolve, self.project, _ = make_world()
        self.adapter, self.log = make_adapter(self.resolve)

    def allow(self, *paths):
        self.resolve.importable.update(paths)

    def test_top_level_files_never_trigger_the_walk(self):
        top = touch(self.root, "top.mp4")
        touch(self.root, "sub", "inner.mp4")
        self.allow(top)
        result = self.adapter.import_folder(self.root)
        self.assertEqual(result.count, 1)

    def test_nested_clips_are_imported_and_said(self):
        one = touch(self.root, "DCIM", "100MEDIA", "CLIP_0001.MP4")
        self.allow(one)
        result = self.adapter.import_folder(self.root)
        self.assertEqual(result.count, 1)
        self.assertTrue(any("folders inside" in t
                            for t in self.log.texts()))

    def test_over_the_cap_imports_nothing(self):
        original = files.NESTED_MAX_FILES
        files.NESTED_MAX_FILES = 3
        self.addCleanup(setattr, files, "NESTED_MAX_FILES", original)
        for n in range(4):
            self.allow(touch(self.root, "sub", "c%d.mp4" % n))
        with self.assertRaises(AdapterError) as caught:
            self.adapter.import_folder(self.root)
        self.assertIn("nothing was imported", str(caught.exception))
        self.assertEqual([c for c in self.resolve.calls
                          if c[1] == "ImportMedia"], [])


class ControllerCase(unittest.TestCase):
    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.places = startup.Places.sandbox(self.root)
        self.starts = []
        self.answer = [None]

    def start(self):
        def pick(start=None):
            self.starts.append(start)
            return self.answer[0]
        c = build_web(self.places, demo=demo.build_resolve(),
                      start_worker=False, pick_folder=pick)
        self.addCleanup(c.shutdown)
        c.first_start = False
        c.begin()
        self.assertTrue(c.wait_idle())
        return c


class RememberTests(ControllerCase):
    def test_first_import_starts_in_downloads(self):
        c = self.start()
        self.assertEqual(c.action("import_folder", {}), (True, None))
        self.assertEqual(self.starts, [self.places.downloads])

    def test_picked_folder_is_remembered_and_saved(self):
        picked = os.path.join(self.root, "Footage")
        os.makedirs(picked)
        self.answer[0] = picked
        c = self.start()
        c.action("import_folder", {})
        c.wait_idle()
        self.assertEqual(c.settings.last_import_folder, picked)
        saved, _ = settings_logic.load_settings(self.places.config_path)
        self.assertEqual(saved.last_import_folder, picked)
        self.answer[0] = None
        c.action("import_folder", {})
        self.assertEqual(self.starts[-1], picked)

    def test_gone_folder_falls_back_to_its_parent(self):
        parent = os.path.join(self.root, "Drive")
        os.makedirs(parent)
        c = self.start()
        c.settings.last_import_folder = os.path.join(parent, "gone", "x")
        c.action("import_folder", {})
        self.assertEqual(self.starts[-1], parent)

    def test_folder_on_a_missing_drive_falls_back_to_downloads(self):
        c = self.start()
        c.settings.last_import_folder = "Q:\\no drive here\\x"
        c.action("import_folder", {})
        self.assertEqual(self.starts[-1], self.places.downloads)

    def test_setting_is_checked_and_kept_by_reset(self):
        loaded, _ = settings_logic.Settings.from_dict(
            {"last_import_folder": "E:\\Clips"})
        self.assertEqual(loaded.last_import_folder, "E:\\Clips")
        bad, warnings = settings_logic.Settings.from_dict(
            {"last_import_folder": 5})
        self.assertIsNone(bad.last_import_folder)
        self.assertTrue(warnings)
        settings_logic.reset_choices(loaded)
        self.assertEqual(loaded.last_import_folder, "E:\\Clips")


class RefreshColorFileTests(ControllerCase):
    def test_refresh_reads_new_color_files(self):
        c = self.start()
        before = [e.relative for e in c.luts]
        write_file(os.path.join(self.places.lut_root, "New",
                                "Fresh.cube"), "LUT_3D_SIZE 2\n")
        self.assertNotIn("New\\Fresh.cube", before)
        self.assertEqual(c.action("refresh", {}), (True, None))
        self.assertIn("New\\Fresh.cube", [e.relative for e in c.luts])


if __name__ == "__main__":
    unittest.main()
