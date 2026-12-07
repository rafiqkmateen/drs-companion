"""Tests for the LUT scan and choice."""

import os
import unittest

from drs_companion.logic import luts
from tests.helpers import TempDir, write_file

DEFAULT = "Maker Log to Rec.709 V1.cube"


class ScanTests(unittest.TestCase):
    def test_scans_recursively_and_sorts(self):
        with TempDir() as root:
            write_file(os.path.join(root, "Maker", DEFAULT))
            write_file(os.path.join(root, "Film", "Deep", "b look.CUBE"))
            write_file(os.path.join(root, "a look.cube"))
            write_file(os.path.join(root, "notes.txt"))
            write_file(os.path.join(root, "other.3dl"))
            found = luts.scan_luts(root)
            self.assertEqual([e.name for e in found],
                             ["a look", "b look",
                              "Maker Log to Rec.709 V1"])
            maker = found[2]
            self.assertEqual(maker.relative, os.path.join("Maker", DEFAULT))
            self.assertEqual(maker.absolute,
                             os.path.join(root, "Maker", DEFAULT))

    def test_missing_root_gives_empty_list(self):
        self.assertEqual(luts.scan_luts(r"Q:\no such folder"), [])
        self.assertEqual(luts.scan_luts(None), [])


class ChoiceTests(unittest.TestCase):
    def setUp(self):
        self.entries = [
            luts.LutEntry("a look", "a look.cube", r"R:\LUT\a look.cube"),
            luts.LutEntry(DEFAULT[:-5], "Maker\\" + DEFAULT,
                          "R:\\LUT\\Maker\\" + DEFAULT),
        ]

    def test_nothing_saved_chooses_nothing(self):
        self.assertIsNone(luts.choose_lut(self.entries, None))

    def test_saved_choice_wins(self):
        self.assertEqual(luts.choose_lut(self.entries, "a look.cube").name,
                         "a look")

    def test_missing_default_leaves_nothing_chosen(self):
        self.assertIsNone(luts.choose_lut(self.entries[:1], None))
        self.assertIsNone(luts.choose_lut([], "a look.cube"))

    def test_saved_but_gone_chooses_nothing(self):
        self.assertIsNone(luts.choose_lut(self.entries, "gone.cube"))

    def test_readback_matches_relative_or_absolute(self):
        entry = self.entries[1]
        self.assertTrue(luts.lut_readback_matches(entry, "Maker/" + DEFAULT))
        self.assertTrue(luts.lut_readback_matches(entry,
                                                  entry.absolute.lower()))
        self.assertFalse(luts.lut_readback_matches(entry, DEFAULT))
        self.assertFalse(luts.lut_readback_matches(entry, ""))
        self.assertFalse(luts.lut_readback_matches(entry, None))


class PresetChoiceTests(unittest.TestCase):
    def test_render_preset_saved_or_nothing(self):
        presets = ["H.264 Master", "Sample Video", "Sample Still"]
        self.assertIsNone(luts.choose_preset(presets, None))
        self.assertEqual(luts.choose_preset(presets, "Sample Still"),
                         "Sample Still")
        self.assertIsNone(luts.choose_preset(["H.264 Master"], None))
        self.assertIsNone(luts.choose_preset([], "Sample Video"))


if __name__ == "__main__":
    unittest.main()
