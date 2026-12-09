"""On the screen side: a target length from 1 to 3600 seconds.

The total length is a number box; the reel strip is drawn to the larger of
the target and the cut total, and the 60 second limit texts are gone.
"""

import unittest

from drs_companion.logic import settings as settings_logic
from drs_companion.logic.cutlist import MAX_TARGET_SECONDS, MIN_TARGET_SECONDS
from tests.test_connect_notice import WebCase, page_has, read_js


class TargetLengthTests(WebCase):
    def test_limits_are_one_to_an_hour(self):
        self.assertEqual((MIN_TARGET_SECONDS, MAX_TARGET_SECONDS), (1, 3600))

    def test_ninety_seconds_survives_a_restart(self):
        self.assertEqual(self.act("set_timing", total=90), (True, None))
        loaded, warnings = settings_logic.load_settings(
            self.places.config_path)
        self.assertEqual(loaded.max_total_seconds, 90)
        self.assertEqual(warnings, [])

    def test_both_ends_are_accepted(self):
        for value in (1, 3600):
            self.assertEqual(self.act("set_timing", total=value),
                             (True, None), value)
            self.assertEqual(self.c.settings.max_total_seconds, value)

    def test_outside_the_limits_is_refused(self):
        self.act("set_timing", total=90)
        for value in (0, 3601):
            ok, error = self.act("set_timing", total=value)
            self.assertFalse(ok, value)
            self.assertEqual(error, "Use a whole number from 1 to 3600.")
        self.assertEqual(self.c.settings.max_total_seconds, 90)

    def test_state_carries_the_target(self):
        self.act("set_timing", total=90)
        state = self.c.state()
        self.assertEqual(state["timing"]["total"], 90)
        self.assertEqual(state["plan"]["target"], 90)


class PageTests(unittest.TestCase):
    def test_total_is_a_number_box(self):
        page_has(self, "'data-f': 'total'")
        page_has(self, "Total length (seconds)")
        page_has(self, "min: MIN_TARGET, max: MAX_TARGET, step: 1")
        page_has(self, "const MIN_TARGET = 1, MAX_TARGET = 3600;")

    def test_sixty_second_texts_are_gone(self):
        js = read_js()
        for text in ("60 s limit", "always under 60", "exceeds 60s ceiling",
                     "class: 'limit'"):
            self.assertNotIn(text, js)

    def test_strip_is_scaled_to_the_larger_of_target_and_total(self):
        page_has(self, "Math.max(target, total)")
        page_has(self, "' s target'")
        page_has(self, "'The cuts add up to ' + ")
        page_has(self, "' s, over your ' + target + ' s target.'")

    def test_tick_labels_switch_to_minutes_from_sixty(self):
        page_has(self, "function tickLabel(")


if __name__ == "__main__":
    unittest.main()
