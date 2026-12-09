"""Tests for transition choice, mixing and the working check."""

import os
import unittest

from drs_companion.logic import transitions as tr
from drs_companion.logic.cutlist import Join
from tests.helpers import TempDir, make_pack, setting_text, write_file

CROSS, ADDITIVE, NON_ADDITIVE, DIP = tr.BUILT_INS[:4]


class BuiltInTests(unittest.TestCase):
    def test_dissolves_lead_the_built_ins(self):
        self.assertEqual([t.name for t in tr.BUILT_INS[:4]],
                         ["Cross Dissolve", "Additive Dissolve",
                          "Non-Additive Dissolve", "Dip To Color Dissolve"])
        self.assertTrue(all(t.category == "simple"
                            for t in tr.BUILT_INS[:4]))

    def test_refs_compare_by_name_and_category(self):
        a = tr.TransitionRef("Whip", "fusion", candidates=("Whip", "W"))
        b = tr.TransitionRef("Whip", "fusion")
        self.assertEqual(a, b)
        self.assertNotEqual(a, tr.TransitionRef("Whip", "ofx"))
        self.assertEqual(len({a, b}), 1)


class MixTests(unittest.TestCase):
    def test_ticked_ones_alternate(self):
        joins = tr.assign_starting(5, [CROSS, DIP], 10, 20)
        self.assertEqual([j.transition for j in joins],
                         [CROSS, DIP, CROSS, DIP, CROSS])

    def test_lengths_vary_within_range(self):
        joins = tr.assign_starting(12, [CROSS], 10, 20)
        lengths = [j.frames for j in joins]
        self.assertTrue(all(10 <= n <= 20 for n in lengths))
        self.assertGreaterEqual(len(set(lengths)), 4)
        self.assertEqual(lengths, [j.frames for j in
                                   tr.assign_starting(12, [CROSS], 10, 20)])

    def test_equal_min_and_max(self):
        joins = tr.assign_starting(3, [CROSS], 15, 15)
        self.assertEqual([j.frames for j in joins], [15, 15, 15])

    def test_nothing_ticked_means_no_transitions(self):
        self.assertEqual(tr.assign_starting(2, [], 10, 20),
                         [Join(None, 0), Join(None, 0)])

    def test_never_longer_than_spare_frames_allow(self):
        # Spare frames 6 allow at most 12 frames centred on the cut.
        joins = tr.assign_starting(3, [CROSS], 10, 20, spare=[6, 100, 6])
        self.assertLessEqual(joins[0].frames, 12)
        self.assertLessEqual(joins[2].frames, 12)
        self.assertGreaterEqual(joins[0].frames, 10)

    def test_spare_below_minimum_keeps_minimum_for_flagging(self):
        # Not shortened below the minimum silently: the list flags it.
        joins = tr.assign_starting(1, [CROSS], 10, 20, spare=[2])
        self.assertEqual(joins[0].frames, 10)

    def test_frames_needed_each_side(self):
        self.assertEqual(tr.frames_each_side(20), 10)
        self.assertEqual(tr.frames_each_side(15), 8)
        self.assertEqual(tr.frames_each_side(0), 0)


class WorkingTests(unittest.TestCase):
    def test_type_reads_back_as_asked(self):
        self.assertTrue(tr.transition_worked(
            "Cross Dissolve", object(), {"TransitionType": "Cross Dissolve"}))

    def test_none_item_or_other_type_is_failure(self):
        self.assertFalse(tr.transition_worked(
            "Cross Dissolve", None, {"TransitionType": "Cross Dissolve"}))
        self.assertFalse(tr.transition_worked(
            "Whip", object(), {"TransitionType": "Cross Dissolve"}))
        self.assertFalse(tr.transition_worked("Whip", object(), {}))
        self.assertFalse(tr.transition_worked("Whip", object(), None))

    def test_registry_removes_failed_from_choice(self):
        whip = tr.TransitionRef("Whip", "fusion")
        reg = tr.WorkingRegistry()
        self.assertTrue(reg.is_working(whip))
        reg.mark_not_working(whip, "Resolve did not add it")
        self.assertFalse(reg.is_working(whip))
        self.assertEqual(reg.reason(whip), "Resolve did not add it")
        self.assertEqual(reg.available([CROSS, whip]), [CROSS])
        self.assertEqual(reg.not_working(), [whip])


class DiscoveryTests(unittest.TestCase):
    def test_loose_settings_in_edit_transitions(self):
        with TempDir() as root:
            write_file(os.path.join(root, "Edit", "Transitions",
                                    "Swirl.setting"),
                       setting_text("SwirlMacro"))
            write_file(os.path.join(root, "Edit", "Titles", "Title.setting"),
                       setting_text("T"))
            write_file(os.path.join(root, "Edit", "Transitions", "readme.txt"))
            result = tr.discover_installed([root])
            self.assertEqual([t.name for t in result.transitions], ["Swirl"])
            found = result.transitions[0]
            self.assertEqual(found.category, "fusion")
            self.assertEqual(found.candidates, ("Swirl", "SwirlMacro"))
            self.assertIsNone(found.pack)

    def test_transitions_inside_packs(self):
        with TempDir() as root:
            make_pack(os.path.join(root, "Invented Pack.drfx"), {
                "Edit/": "",
                "Edit/Transitions/": "",
                "Edit/Transitions/Invented Slide.setting":
                    setting_text("Slide"),
                "Edit/Transitions/Invented Slide.png": "png",
                "Edit/Transitions/Sub/Invented Turn.setting":
                    setting_text("Turn"),
                "Edit/Effects/Glow.setting": setting_text("Glow"),
            })
            result = tr.discover_installed([root])
            names = [t.name for t in result.transitions]
            self.assertEqual(names, ["Invented Slide", "Invented Turn"])
            self.assertEqual(result.transitions[0].pack, "Invented Pack.drfx")
            self.assertEqual(result.transitions[0].candidates,
                             ("Invented Slide", "Slide"))

    def test_bad_pack_is_skipped_with_message(self):
        with TempDir() as root:
            write_file(os.path.join(root, "Broken.drfx"), "not a zip")
            write_file(os.path.join(root, "Edit", "Transitions", "Ok.setting"),
                       "no macro here")
            result = tr.discover_installed([root])
            self.assertEqual([t.name for t in result.transitions], ["Ok"])
            self.assertEqual(result.transitions[0].candidates, ("Ok",))
            self.assertTrue(any("Broken.drfx" in m for m in result.messages))

    def test_missing_roots_and_duplicates(self):
        with TempDir() as root:
            other = os.path.join(root, "second")
            folder = ("Edit", "Transitions")
            write_file(os.path.join(root, *folder, "Same.setting"),
                       setting_text("A"))
            write_file(os.path.join(other, *folder, "same.setting"),
                       setting_text("B"))
            write_file(os.path.join(root, *folder, "Cross Dissolve.setting"),
                       setting_text("X"))
            result = tr.discover_installed([root, r"Q:\missing", other])
            self.assertEqual([t.name for t in result.transitions], ["Same"])

    def test_effects_list_cross_check(self):
        found = [tr.TransitionRef("Invented Slide", "fusion",
                                  candidates=("Invented Slide", "Slide")),
                 tr.TransitionRef("Invented Turn", "fusion")]
        effects = [{"category": "fusion", "id": "x.slide", "name": "Slide"},
                   {"category": "ofx", "id": "y", "name": "Glow"}]
        seen = tr.match_effects_list(found, effects)
        self.assertEqual(seen, {"Invented Slide": True,
                                "Invented Turn": False})
        self.assertEqual(tr.match_effects_list(found, None),
                         {"Invented Slide": False, "Invented Turn": False})

    def test_all_transitions_lists_built_ins_first(self):
        extra = [tr.TransitionRef("Invented Slide", "fusion")]
        count = len(tr.BUILT_INS)
        self.assertEqual(tr.all_transitions(extra)[:count],
                         list(tr.BUILT_INS))
        self.assertEqual(tr.all_transitions(extra)[count], extra[0])

    def test_find_by_name(self):
        extra = [tr.TransitionRef("Invented Slide", "fusion")]
        self.assertEqual(tr.find_transition("cross dissolve", extra), CROSS)
        self.assertEqual(tr.find_transition("Invented Slide", extra), extra[0])
        self.assertIsNone(tr.find_transition("nope", extra))


if __name__ == "__main__":
    unittest.main()
