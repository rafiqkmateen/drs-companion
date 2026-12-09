"""Tests for config.json settings."""

import json
import os
import unittest

from drs_companion.adapter import resolve_adapter
from drs_companion.logic import settings as st
from tests.helpers import TempDir, write_file


class DefaultTests(unittest.TestCase):
    def test_defaults_match_requirements(self):
        s = st.Settings()
        self.assertEqual(s.max_total_seconds, 58)
        self.assertEqual(s.auto_cuts, 7)
        self.assertEqual(s.handle_frames, 25)
        self.assertEqual(s.transition_min, 10)
        self.assertEqual(s.transition_max, 20)
        self.assertEqual(s.ticked_builtins, [])  # none ticked at first
        self.assertIsNone(s.ticks_project)
        self.assertEqual(s.ticked_extra, [])
        self.assertEqual(s.lut, None)
        self.assertEqual(s.render_preset, None)
        self.assertEqual(s.export_folder, None)
        self.assertEqual(s.cut_mode, "automatic")
        self.assertFalse(s.first_start_done)

    def test_no_personal_path_in_defaults(self):
        text = json.dumps(st.Settings().to_dict())
        self.assertNotIn(os.path.expanduser("~"), text)
        self.assertNotIn("Users", text)


class ValidationTests(unittest.TestCase):
    def test_total_length_is_one_second_to_one_hour(self):
        for kept in (1, 59.5, 60, 90, 3600):
            s, warnings = st.Settings.from_dict({"max_total_seconds": kept})
            self.assertEqual(s.max_total_seconds, kept)
            self.assertFalse(warnings, kept)
        for bad in (0, 0.5, 3600.5, 3601, -5, "90", True):
            s, warnings = st.Settings.from_dict({"max_total_seconds": bad})
            self.assertEqual(s.max_total_seconds, 58, bad)
            self.assertTrue(warnings, bad)

    def test_a_saved_long_target_survives_a_restart(self):
        with TempDir() as root:
            path = os.path.join(root, "config.json")
            st.save_settings(path, st.Settings(max_total_seconds=90))
            loaded, warnings = st.load_settings(path)
        self.assertEqual(loaded.max_total_seconds, 90)
        self.assertFalse(warnings)

    def test_bad_values_fall_back_with_warning(self):
        s, warnings = st.Settings.from_dict({
            "auto_cuts": "many", "handle_frames": -3, "cut_mode": "random",
            "transition_min": 30, "transition_max": 12,
            "ticked_builtins": ["Cross Dissolve", "Made Up"]})
        self.assertEqual(s.auto_cuts, 7)
        self.assertEqual(s.handle_frames, 25)
        self.assertEqual(s.cut_mode, "automatic")
        self.assertEqual((s.transition_min, s.transition_max), (10, 20))
        self.assertEqual(s.ticked_builtins, ["Cross Dissolve"])
        self.assertGreaterEqual(len(warnings), 5)

    def test_unknown_keys_are_ignored(self):
        s, warnings = st.Settings.from_dict({"colour": "blue", "auto_cuts": 5})
        self.assertEqual(s.auto_cuts, 5)

    def test_bool_is_not_a_number(self):
        s, _ = st.Settings.from_dict({"auto_cuts": True})
        self.assertEqual(s.auto_cuts, 7)


class FileTests(unittest.TestCase):
    def test_missing_file_gives_defaults_quietly(self):
        with TempDir() as root:
            s, warnings = st.load_settings(os.path.join(root, "config.json"))
            self.assertEqual(s, st.Settings())
            self.assertEqual(warnings, [])

    def test_round_trip(self):
        with TempDir() as root:
            path = os.path.join(root, "config.json")
            s = st.Settings(export_folder=r"E:\Exports", auto_cuts=5,
                            lut="Maker\\a.cube", render_preset="Sample Video",
                            ticked_extra=["Demo Own Move"],
                            first_start_done=True)
            st.save_settings(path, s)
            loaded, warnings = st.load_settings(path)
            self.assertEqual(loaded, s)
            self.assertEqual(warnings, [])
            self.assertFalse(os.path.exists(path + ".tmp"))

    def test_old_file_with_the_pause_value_loads_cleanly(self):
        with TempDir() as root:
            path = write_file(os.path.join(root, "config.json"),
                              '{"silence_threshold": 0.9, "auto_cuts": 5}')
            s, warnings = st.load_settings(path)
            self.assertEqual((s.auto_cuts, warnings), (5, []))
            st.save_settings(path, s)
            with open(path, encoding="utf-8") as handle:
                self.assertNotIn("silence_threshold", handle.read())

    def test_unreadable_file_is_kept_aside_not_lost(self):
        with TempDir() as root:
            path = write_file(os.path.join(root, "config.json"), "{not json")
            s, warnings = st.load_settings(path)
            self.assertEqual(s, st.Settings())
            self.assertEqual(len(warnings), 1)
            kept = os.path.join(root, "config.unreadable.json")
            self.assertTrue(os.path.isfile(kept))
            with open(kept, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "{not json")
            # A second bad file does not overwrite the first copy.
            write_file(path, "[also bad")
            st.load_settings(path)
            self.assertTrue(os.path.isfile(
                os.path.join(root, "config.unreadable (2).json")))

    def test_files_saved_with_a_byte_order_mark_are_still_read(self):
        # Windows PowerShell 5.1 and some editors put this mark first.
        mark = b"\xef\xbb\xbf"
        with TempDir() as root:
            path = write_file(os.path.join(root, "config.json"),
                              binary=mark + b'{"auto_cuts": 5}')
            s, warnings = st.load_settings(path)
            self.assertEqual((s.auto_cuts, warnings), (5, []))
            ids = write_file(os.path.join(root, "own_projects.json"),
                             binary=mark + b'["id-1"]')
            self.assertEqual(resolve_adapter._read_ids(ids), {"id-1"})

    def test_save_is_atomic_replace(self):
        with TempDir() as root:
            path = os.path.join(root, "config.json")
            st.save_settings(path, st.Settings(auto_cuts=3))
            st.save_settings(path, st.Settings(auto_cuts=4))
            loaded, _ = st.load_settings(path)
            self.assertEqual(loaded.auto_cuts, 4)


if __name__ == "__main__":
    unittest.main()
