"""0.4.17, item 30: how long the desktop shortcut check takes is logged.

The time-out seen once on the second computer was not reproduced (23 real
write, read and check runs in a scratch folder under %TEMP% took 1.2 to
2.0 seconds each, eight at once included). Nothing else changed. The
check here is a stand-in: no shortcut is written and no Desktop is read.
"""

import contextlib
import io
import unittest
from unittest import mock

from drs_companion import startup
from tests.test_close_drs_screen import CloseCase


class ShortcutTimingTests(CloseCase):
    def run_check(self, result=None, error=None):
        def fake(desktop, app_folder, repair_only=False):
            if error is not None:
                raise error
            return result
        out = io.StringIO()
        with mock.patch.object(startup, "ensure_shortcut", fake), \
                contextlib.redirect_stderr(out):
            self.c._repair_shortcut()
            self.assertTrue(self.wait_for(
                lambda: self.c.shortcut_action is not None))
        return out.getvalue()

    def test_the_time_taken_is_logged(self):
        text = self.run_check(result=("ok", ""))
        self.assertRegex(text, r"desktop shortcut check took \d+\.\d s "
                               r"\(ok\)")

    def test_a_failure_is_timed_too(self):
        text = self.run_check(error=OSError("timed out"))
        self.assertRegex(text, r"desktop shortcut check took \d+\.\d s "
                               r"\(failed\)")
        self.assertEqual(self.c.shortcut_action, "failed")


if __name__ == "__main__":
    unittest.main()
