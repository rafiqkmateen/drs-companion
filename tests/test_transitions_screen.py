"""Transitions on the screen side (fake DRS only).

The transitions card says it is for Plan cuts, and each cut's menu holds
every working transition, ticked or not. The built-in list comes in DRS's
groups, each item says its section, and a tick is matched ignoring case.
"""

import unittest

from drs_companion.logic.transitions import BUILT_INS
from tests.test_project_change_reset import WorldCase
from tests.test_connect_notice import WebCase, page_has, read_js


class TransitionItemTests(WebCase):
    def items(self):
        return self.c.state()["transitions"]["items"]

    def test_items_have_name_group_section_on_note(self):
        for item in self.items():
            self.assertEqual(set(item),
                             {"name", "group", "section", "on", "note"})

    def test_built_ins_come_first_in_their_groups(self):
        items = self.items()
        built = [i for i in items if i["group"] == "builtin"]
        self.assertEqual([i["name"] for i in built],
                         [t.name for t in BUILT_INS])
        self.assertEqual([i["section"] for i in built],
                         [t.group for t in BUILT_INS])
        self.assertTrue(all(i["section"] for i in built))

    def test_pack_items_are_under_their_pack(self):
        packs = [i for i in self.items() if i["group"] == "pack"]
        self.assertTrue(packs)
        for item in packs:
            ref = next(r for r in self.c.adapter.installed
                       if r.name == item["name"])
            self.assertEqual(item["section"], ref.pack or "Installed")

    def test_tick_is_matched_ignoring_case_and_stores_the_shipped_name(self):
        first = BUILT_INS[0].name
        self.assertEqual(self.act("set_transition", name=first, on=False),
                         (True, None))
        self.assertNotIn(first, self.c.settings.ticked_builtins)
        self.assertEqual(self.act("set_transition", name=first.lower(),
                                  on=True), (True, None))
        self.assertIn(first, self.c.settings.ticked_builtins)
        self.assertNotIn(first.lower(), self.c.settings.ticked_builtins)

    def test_unknown_transition_is_refused(self):
        ok, error = self.act("set_transition", name="Not A Transition",
                             on=True)
        self.assertFalse(ok)
        self.assertEqual(error, "There is no such transition.")


class CutMenuTests(WebCase):
    def plan(self):
        for clip in self.c.state()["clips"][:2]:
            self.act("set_clip", id=clip["id"], picked=True)
        self.assertEqual(self.act("plan_cuts"), (True, None))
        return self.c.state()["plan"]

    def test_choices_hold_unticked_working_packs(self):
        for name in list(self.c.settings.ticked_extra):
            self.act("set_transition", name=name, on=False)
        choices = self.plan()["choices"]
        self.assertEqual(choices[0], "None")
        packs = [r.name for r in self.c.adapter.installed
                 if self.c.adapter.registry.is_working(r)]
        self.assertTrue(packs)
        for name in packs:
            self.assertIn(name, choices)

    def test_a_transition_marked_not_working_is_absent(self):
        ref = next(r for r in self.c.adapter.installed)
        self.c.adapter.registry.mark_not_working(ref, "test")
        self.assertNotIn(ref.name, self.plan()["choices"])


class RefusedBuiltInTests(WorldCase):
    """A built-in DRS refuses in a build is handled as packs are."""

    NAME = "Cross Dissolve"

    def prepare(self):
        self.resolve.readback_override[self.NAME] = "Additive Dissolve"

    def choose(self):
        self.c.settings.ticked_builtins = [self.NAME]
        self.c.settings.ticked_extra = []

    def test_refused_built_in_cannot_be_ticked_or_chosen_tick_kept(self):
        for clip in self.c.state()["clips"][:2]:
            self.act("set_clip", id=clip["id"], picked=True)
        self.act("set_source", source="automatic")
        self.assertEqual(self.act("plan_cuts"), (True, None))
        self.assertEqual(self.act("build"), (True, None))
        ref = next(t for t in BUILT_INS if t.name == self.NAME)
        self.assertFalse(self.c.adapter.registry.is_working(ref))
        item = next(i for i in self.c.state()["transitions"]["items"]
                    if i["name"] == self.NAME)
        self.assertEqual((item["on"], item["note"]),
                         (False, "does not work"))
        ok, error = self.act("set_transition", name=self.NAME, on=True)
        self.assertFalse(ok)
        self.assertIn("does not work", error)
        self.assertNotIn(self.NAME, self.c.state()["plan"]["choices"])
        self.assertEqual(self.act("set_cut_transition", index=0,
                                  name="Additive Dissolve", frames=12),
                         (True, None))
        self.assertEqual(self.act("set_cut_transition", index=0,
                                  name="None"), (True, None))
        ok, _ = self.act("set_cut_transition", index=0, name=self.NAME,
                         frames=12)
        self.assertFalse(ok)
        self.assertIsNone(self.c.cut_list.joins[0].transition)
        # The registry lasts one session; the saved tick must survive.
        self.act("set_timing", total=40)
        self.assertIn(self.NAME, self.c.settings.ticked_builtins)
        self.assertIn(self.NAME, self.saved()["ticked_builtins"])


class PageTests(unittest.TestCase):
    def test_transition_labels(self):
        page_has(self, "'Transitions for Plan cuts'")
        page_has(self, "'Used when you press Plan cuts.'")
        page_has(self, "\"This cut's transition\"")
        self.assertNotIn("Transition into the next cut", read_js())

    def test_cut_menu_comes_from_plan_choices(self):
        page_has(self, "p.choices.map(x => x === 'None' ? 'Straight cut' : x)")
        page_has(self, "choices.concat([tl])")
        page_has(self, "const wire = v =>")
        page_has(self, "choices: ['None'")  # the sample has them

    def test_built_ins_sit_under_section_headings(self):
        page_has(self, "class: 'section'")
        page_has(self, "' built-in'")
        page_has(self, "'None selected'")
        self.assertNotIn("dissolve' + (nOnB", read_js())


if __name__ == "__main__":
    unittest.main()
