"""0.4.14: a left-over render helper no longer blocks a reopened DRS.

Tried on real DRS 21.2.1 (2026-12-07): quit after a render and opened
again from Windows with the helper still there, DRS never logged "Started
script server" and a call hung. Helper ended 3 s after the new start: a
normal start. Helper ended 2 minutes after: DRS answered 45 s later, with
no server line. Nothing here ends or asks a real process.
"""

import os
import re
import unittest
from datetime import timedelta

from drs_companion import __version__
from drs_companion.adapter import readiness as rd
from tests.fake_world import idle_copies
from tests.helpers import PROJECT_DIR
from tests.test_0413_helper import (MAIN_START, GateCase, Read,
                                    running_line, server_line)

OLD = MAIN_START - timedelta(minutes=3)


def at(seconds):
    return MAIN_START + timedelta(seconds=seconds)


def page_line(when):
    return ("[0x1] | SyManager.Signals | INFO  | %s,000 | Main view page "
            "is changed to 1\n" % when.strftime("%Y-%m-%d %H:%M:%S"))


class StaleHelperTests(unittest.TestCase):
    # 0.4.17: connection.end_stale_helpers became RenderCopies.end_stale,
    # which also looks at what each copy writes (test_0417_leftover.py);
    # here every copy is idle, so the 0.4.14 rules still hold.
    def ended(self, records):
        gone = []
        count = idle_copies(records, gone.append).end_stale().ended
        self.assertEqual(count, len(gone))
        return gone

    def test_a_helper_older_than_drs_is_ended(self):
        self.assertEqual(self.ended([(7, OLD, True),
                                     (8, MAIN_START, False)]), [7])

    def test_drs_own_helper_is_kept(self):
        self.assertEqual(self.ended([(8, MAIN_START, False),
                                     (9, at(60), True)]), [])

    def test_a_helper_of_an_older_copy_is_kept(self):
        records = [(1, OLD - timedelta(hours=1), False), (7, OLD, True),
                   (8, MAIN_START, False)]
        self.assertEqual(self.ended(records), [])

    def test_unsure_ends_nothing(self):
        for unread in ((3, None, None), (3, at(1), None), (3, None, False),
                       (3, None, True)):
            records = [(7, OLD, True), (8, MAIN_START, False), unread]
            self.assertEqual(self.ended(records), [], unread)

    def test_no_drs_ends_nothing(self):
        self.assertEqual(self.ended([(7, OLD, True)]), [])

    def test_trouble_raises_nothing(self):
        def broken(*args):
            raise OSError("no")
        self.assertEqual(idle_copies(broken).end_stale().ended, 0)
        records = [(7, OLD, True), (8, MAIN_START, False)]
        self.assertEqual(idle_copies(records, broken).end_stale().ended, 0)


class ReopenedTests(GateCase):
    def check_with_helper(self, text, ended=1):
        check = self.make(Read([MAIN_START], helpers=1), text)
        self.calls = []

        def end():
            self.calls.append(self.now)
            self.read = Read([MAIN_START])
            return ended
        check.end_stale = end
        return check

    def test_ended_early_then_a_normal_start(self):
        self.now = at(3)
        check = self.check_with_helper(running_line(at(0)))
        self.assertEqual(check(), rd.STARTING)
        self.assertEqual(len(self.calls), 1)
        self.now = at(130)  # no server line yet: still not asked
        self.assertEqual(check(), rd.STARTING)
        self.text += server_line(at(131))
        self.now = at(131 + rd.SETTLE_SECONDS)
        self.assertEqual(check(), rd.READY)

    def test_ended_late_is_asked_after_a_wait(self):
        text = running_line(at(0)) + page_line(at(47))
        self.now = at(120)
        check = self.check_with_helper(text)
        self.assertEqual(check(), rd.STARTING)
        self.now = at(120 + rd.FREED_SECONDS - 1)
        self.assertEqual(check(), rd.STARTING)
        self.now = at(120 + rd.FREED_SECONDS)
        self.assertEqual(check(), rd.READY)
        self.assertEqual(len(self.calls), 1)

    def test_ended_after_ten_minutes_still_waits(self):
        text = running_line(at(0)) + page_line(at(47))
        self.now = at(rd.NO_SERVER_SECONDS + 60)
        check = self.check_with_helper(text)
        self.assertEqual(check(), rd.STARTING)
        self.now += timedelta(seconds=rd.FREED_SECONDS)
        self.assertEqual(check(), rd.READY)

    def test_unreadable_log_still_waits_after_ending(self):
        self.now = at(180)
        check = self.check_with_helper(None)
        self.assertEqual(check(), rd.STARTING)
        self.now = at(180 + rd.FREED_SECONDS - 1)
        self.assertEqual(check(), rd.STARTING)
        self.now = at(180 + rd.FREED_SECONDS)
        self.assertEqual(check(), rd.READY)

    def test_ended_just_after_the_first_page(self):
        # No server line comes: asked soon, not after ten minutes.
        text = running_line(at(0)) + page_line(at(47))
        self.now = at(50)
        check = self.check_with_helper(text)
        self.assertEqual(check(), rd.STARTING)
        self.now = at(50 + rd.FREED_SECONDS)
        self.assertEqual(check(), rd.READY)

    def test_a_working_drs_is_left_alone(self):
        text = running_line(at(0)) + server_line(at(30))
        self.now = at(100)
        check = self.check_with_helper(text)
        self.assertEqual(check(), rd.READY)
        self.assertEqual(self.calls, [])

    def test_a_copy_not_read_ends_nothing(self):
        self.now = at(20)
        check = self.make(Read([MAIN_START], complete=False, helpers=1),
                          running_line(at(0)))
        check.end_stale = lambda: self.fail("ended while unsure")
        self.assertEqual(check(), rd.STARTING)

    def test_nothing_ended_keeps_the_old_wait(self):
        text = running_line(at(0)) + page_line(at(47))
        self.now = at(120)
        check = self.check_with_helper(text, ended=0)
        self.assertEqual(check(), rd.STARTING)
        self.now = at(120 + rd.FREED_SECONDS)
        self.assertEqual(check(), rd.STARTING)

    def test_off_unless_the_real_start_wires_it(self):
        self.now = at(3)
        check = self.make(Read([MAIN_START], helpers=1),
                          running_line(at(0)))
        self.assertIsNone(check.end_stale)
        with open(os.path.join(PROJECT_DIR, "drs_companion", "__main__.py"),
                  encoding="utf-8") as handle:
            source = handle.read().replace("\\\n", "")
        source = re.sub(r"= +copies", "= copies", source)
        # Changed on purpose in 0.4.17: the watcher that reads the writes.
        wire = "_ready_check.end_stale = copies.end_stale"
        self.assertEqual(source.count(wire), 1)
        self.assertGreater(source.index(wire), source.index("    else:\n"))


# ----- the version (moved from test_0413_helper.py) ----------------

class VersionTests(unittest.TestCase):
    def read(self, *parts):
        with open(os.path.join(PROJECT_DIR, *parts), encoding="utf-8") as h:
            return h.read()

    def test_version_is_current_in_the_code(self):
        self.assertEqual(__version__, "0.4.18")
        self.assertIn('#define AppVersion "0.4.18"',
                      self.read("installer", "DRS_Companion.iss"))
        self.assertIn("version: '0.4.18'",
                      self.read("drs_companion", "web", "static", "app.js"))

    def test_guides_and_readme_name_the_current_setup(self):
        for name in ("install-guide.md", "how-to-use.md"):
            self.assertTrue("DRS_Companion_Setup_0.4.18.exe" in
                            self.read("docs", name), name)
        readme = self.read("README.md")
        for wanted in ("releases/download/v0.4.18/"
                       "DRS_Companion_Setup_0.4.18.exe",
                       "Get-FileHash .\\DRS_Companion_Setup_0.4.18.exe"):
            self.assertTrue(wanted in readme, wanted)


if __name__ == "__main__":
    unittest.main()
