"""DRS's built-in video transitions, proven live.

BUILT_IN_GROUPS holds only names a check on real DRS saw DRS
21.2.0.6 accept, in exact case. Ticks saved under an older spelling carry
over; a pack transition with a built-in's name is left out with a message.
"""

import os
import unittest

from drs_companion.adapter.resolve_adapter import BuildOptions
from drs_companion.logic import cutlist as cl
from drs_companion.logic import settings as st
from drs_companion.logic import transitions as tr
from drs_companion.testing import fake_resolve as fk
from tests.fake_world import (LUT, calls_named, make_adapter, make_world,
                              settings)
from tests.helpers import TempDir, make_pack, setting_text, write_file

FOUR = ("Cross Dissolve", "Additive Dissolve", "Non-Additive Dissolve",
        "Dip To Color Dissolve")


class PackTickNowBuiltInTests(unittest.TestCase):
    def test_a_pack_tick_with_a_built_in_name_becomes_the_built_in(self):
        # Before: such a tick could never be removed on screen.
        loaded, warnings = st.Settings.from_dict(
            {"ticked_builtins": ["Cross Dissolve"],
             "ticked_extra": ["spin", "Demo Own Move"]})
        self.assertEqual(loaded.ticked_builtins, ["Cross Dissolve", "Spin"])
        self.assertEqual(loaded.ticked_extra, ["Demo Own Move"])
        self.assertEqual(warnings, [])


class ListTests(unittest.TestCase):
    def test_groups_hold_the_probed_names(self):
        counts = {title: len(names) for title, names in tr.BUILT_IN_GROUPS}
        self.assertEqual(counts, {"Dissolve": 6, "Iris": 9, "Motion": 4,
                                  "Shape": 5, "Wipe": 8,
                                  "Fusion Transitions": 66})
        self.assertEqual([t for t, _ in tr.BUILT_IN_GROUPS],
                         ["Dissolve", "Iris", "Motion", "Shape", "Wipe",
                          "Fusion Transitions"])

    def test_built_ins_follow_the_groups(self):
        flat = [(n, c, g) for g, names in tr.BUILT_IN_GROUPS
                for n, c in names]
        self.assertEqual([(t.name, t.category, t.group)
                          for t in tr.BUILT_INS], flat)
        for ref in tr.BUILT_INS:
            self.assertTrue(ref.group)
            self.assertIn(ref.category, ("simple", "fusion"))
        folded = [t.name.casefold() for t in tr.BUILT_INS]
        self.assertEqual(len(folded), len(set(folded)))

    def test_default_ticked_is_the_four_in_order(self):
        self.assertEqual(tr.DEFAULT_TICKED, FOUR)
        names = [t.name for t in tr.BUILT_INS]
        positions = [names.index(n) for n in tr.DEFAULT_TICKED]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(st.Settings().ticked_builtins, [])  # none at first
        self.assertEqual(st.BUILT_IN_NAMES, tuple(names))

    def test_dip_uses_drs_spelling_and_no_candidates(self):
        dip = tr.find_transition("dip to color dissolve", [])
        self.assertEqual(dip.name, "Dip To Color Dissolve")
        self.assertEqual(dip.type_names(), ("Dip To Color Dissolve",))

    def test_group_is_not_part_of_equality(self):
        self.assertEqual(tr.TransitionRef("Push", "simple", group="Motion"),
                         tr.TransitionRef("Push", "simple"))

    def test_lookups_keep_their_signatures(self):
        extra = [tr.TransitionRef("Invented Slide", "fusion")]
        self.assertEqual(tr.all_transitions(extra)[:len(tr.BUILT_INS)],
                         list(tr.BUILT_INS))
        self.assertEqual(tr.find_transition("BOX TWIST", extra).category,
                         "fusion")


class SavedSpellingTests(unittest.TestCase):
    def test_old_dip_spelling_loads_as_the_shipped_one(self):
        s, warnings = st.Settings.from_dict(
            {"ticked_builtins": ["Dip to Color Dissolve"]})
        self.assertEqual(s.ticked_builtins, ["Dip To Color Dissolve"])
        self.assertEqual(warnings, [])
        with TempDir() as root:
            path = os.path.join(root, "config.json")
            st.save_settings(path, s)
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
        self.assertIn("Dip To Color Dissolve", text)
        self.assertNotIn("Dip to Color Dissolve", text)

    def test_any_case_matches_and_duplicates_collapse(self):
        s, warnings = st.Settings.from_dict({"ticked_builtins": [
            "cross dissolve", "Cross Dissolve", "BOX TWIST", "Made Up"]})
        self.assertEqual(s.ticked_builtins, ["Cross Dissolve", "Box Twist"])


class DiscoveryTests(unittest.TestCase):
    def test_pack_with_a_built_in_name_is_left_out_with_a_message(self):
        with TempDir() as root:
            make_pack(os.path.join(root, "Pack.drfx"), {
                "Edit/Transitions/Cross Dissolve.setting": setting_text("X"),
                "Edit/Transitions/Invented Turn.setting":
                    setting_text("Turn")})
            write_file(os.path.join(root, "Edit", "Transitions",
                                    "Box Twist.setting"), setting_text("B"))
            found = tr.discover_installed([root])
        self.assertEqual([t.name for t in found.transitions],
                         ["Invented Turn"])
        self.assertIn("The installed transition Cross Dissolve (Pack.drfx) "
                      "has the same name as DRS's built-in Cross Dissolve, "
                      "so Companion lists the built-in one.",
                      found.messages)
        self.assertTrue(any(m.startswith("The installed transition Box "
                                         "Twist (") and
                            m.endswith("so Companion lists the built-in "
                                       "one.") for m in found.messages),
                        found.messages)


class AdapterTests(unittest.TestCase):
    def test_no_effects_list_call_or_text(self):
        resolve, _, _ = make_world()
        adapter, log = make_adapter(resolve)
        with TempDir() as root:
            make_pack(os.path.join(root, "Pack.drfx"), {
                "Edit/Transitions/Cross Dissolve.setting": setting_text("X"),
                "Edit/Transitions/Invented Turn.setting":
                    setting_text("Turn")})
            adapter.installed_transitions([root])
        self.assertEqual(calls_named(resolve, "Resolve", "GetEffectsList"),
                         [])
        texts = log.texts()
        self.assertIn("Found 1 installed transition.", texts)
        self.assertFalse(any("effects list" in t for t in texts))
        clash = [line for line in log if "same name" in line.message]
        self.assertEqual([line.level for line in clash], ["info"])

    def test_fake_default_knows_every_built_in(self):
        known = set(fk.FakeResolve().transitions)
        for ref in tr.BUILT_INS:
            self.assertIn((ref.name, ref.category), known)

    def test_a_build_with_every_built_in_passes_on_the_fake(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        clip = {f.name: f for f in adapter.list_clips()}["SHOT_0041.MP4"]
        count = len(tr.BUILT_INS) + 1
        cuts = [cl.Cut(clip.uid, clip.name, 50, 75, clip.fps, clip.frames)
                for _ in range(count)]
        lst = cl.CutList(cuts, [cl.Join(ref, 10) for ref in tr.BUILT_INS])
        result = adapter.build(lst, BuildOptions(limits=adapter.limits_for(
            lst, settings(max_total_seconds=3600)), lut=LUT))
        self.assertTrue(result.report.render_allowed(),
                        [(s.name, s.ok, s.detail)
                         for s in result.report.steps])
        self.assertTrue(all(adapter.registry.is_working(r)
                            for r in tr.BUILT_INS))
        types = [c[2][0]["type"] for c in calls_named(
            resolve, "TimelineItem", "AddTransition")]
        self.assertEqual(types, [r.name for r in tr.BUILT_INS])


if __name__ == "__main__":
    unittest.main()
