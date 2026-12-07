"""A new or changed project starts from the default choices.

reset_choices puts the per-project choices back to their defaults in
place; the export folder, color files, render presets, first-start flag
and shortcut machine stay. It
writes no file (the caller saves).
"""

import unittest
from unittest import mock

from drs_companion.logic import settings as st

RESET = ("max_total_seconds", "auto_cuts", "handle_frames", "transition_min",
         "transition_max", "ticked_builtins", "ticked_extra", "cut_mode")
KEPT = ("export_folder", "first_start_done", "shortcut_machine", "lut",
        "render_preset", "photo_lut", "still_preset", "ticks_project",
        "ticks_by_project", "project_names", "last_import_folder",
        "photo_previews", "update_check")


def changed():
    return st.Settings(
        export_folder="E:\\Out", lut="Maker\\Other.cube", render_preset="P",
        max_total_seconds=30, auto_cuts=3, handle_frames=5,
        transition_min=2, transition_max=4,
        ticked_builtins=["Cross Dissolve"], ticked_extra=["Slide"],
        cut_mode="marked", first_start_done=True, shortcut_machine="PC1",
        update_check=False)


class ResetTests(unittest.TestCase):
    def test_choices_go_back_to_defaults_and_the_rest_stays(self):
        values = changed()
        before = values.to_dict()
        with mock.patch("builtins.open") as opened:
            self.assertIsNone(st.reset_choices(values))
        opened.assert_not_called()
        default = st.Settings().to_dict()
        now = values.to_dict()
        for name in RESET:
            self.assertEqual(now[name], default[name], name)
        for name in KEPT:
            self.assertEqual(now[name], before[name], name)
        self.assertEqual(set(RESET) | set(KEPT), set(default))

    def test_reset_lists_are_fresh_copies(self):
        one, two = changed(), changed()
        st.reset_choices(one)
        st.reset_choices(two)
        one.ticked_builtins.append("x")
        one.ticked_extra.append("y")
        self.assertEqual(two.ticked_builtins, [])  # none ticked at first
        self.assertEqual(two.ticked_extra, [])
        self.assertEqual(st.Settings().ticked_builtins, [])


if __name__ == "__main__":
    unittest.main()
