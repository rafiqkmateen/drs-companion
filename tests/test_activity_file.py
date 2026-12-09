"""The activity file: every activity line is also kept on disk.

Each line goes, with date and time, into DRS_Companion.activity.log in the
folder that holds config.json. Over 1 MiB it becomes the one rolled-over
copy. A write that fails never stops or slows the app.
"""

import datetime
import os
import unittest

from drs_companion import startup
from drs_companion.__main__ import build_web
from drs_companion.testing import demo
from drs_companion.web import activity
from tests.helpers import TempDir

WHEN = datetime.datetime(2026, 12, 4, 9, 14, 2)


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class FileTests(unittest.TestCase):
    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)

    def test_names_are_fixed(self):
        self.assertEqual(activity.FILE_NAME, "DRS_Companion.activity.log")
        self.assertEqual(activity.PREVIOUS_NAME,
                         "DRS_Companion.activity.previous.log")
        self.assertEqual(activity.LIMIT_BYTES, 1024 * 1024)

    def test_line_has_date_and_time(self):
        log = activity.ActivityFile(self.root)
        log.add(WHEN, "Connected to DaVinci Resolve Studio 21.2.")
        self.assertTrue(log.flush(5))
        text = read(os.path.join(self.root, activity.FILE_NAME))
        self.assertEqual(text, "2026-12-04 09:14:02  Connected to DaVinci "
                               "Resolve Studio 21.2.\n")

    def test_lines_are_appended(self):
        log = activity.ActivityFile(self.root)
        log.add(WHEN, "one")
        log.add(WHEN, "two")
        self.assertTrue(log.flush(5))
        again = activity.ActivityFile(self.root)
        again.add(WHEN, "three")
        self.assertTrue(again.flush(5))
        lines = read(os.path.join(self.root, activity.FILE_NAME)).splitlines()
        self.assertEqual([line.split("  ", 1)[1] for line in lines],
                         ["one", "two", "three"])

    def test_over_the_limit_it_rolls_over(self):
        path = os.path.join(self.root, activity.FILE_NAME)
        old = os.path.join(self.root, activity.PREVIOUS_NAME)
        with open(old, "w", encoding="utf-8") as handle:
            handle.write("oldest\n")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("x" * (activity.LIMIT_BYTES + 1))
        log = activity.ActivityFile(self.root)
        log.add(WHEN, "fresh")
        self.assertTrue(log.flush(5))
        self.assertTrue(read(old).startswith("xxx"))
        self.assertTrue(read(path).endswith("fresh\n"))
        self.assertLess(os.path.getsize(path), 100)

    def test_odd_characters_never_stop_it(self):
        log = activity.ActivityFile(self.root)
        log.add(WHEN, "file \udcff name")
        log.add(WHEN, "after")
        self.assertTrue(log.flush(5))
        self.assertIn("after", read(os.path.join(self.root,
                                                 activity.FILE_NAME)))

    def test_a_failed_write_is_quiet(self):
        missing = os.path.join(self.root, "not here")
        log = activity.ActivityFile(missing)
        log.add(WHEN, "line")  # never raises
        self.assertTrue(log.flush(5))
        self.assertFalse(os.path.exists(missing))  # no folder is made

    def test_add_does_not_wait_for_the_disk(self):
        log = activity.ActivityFile(self.root)
        log.write_line = lambda line: (_ for _ in ()).throw(OSError("slow"))
        for number in range(50):
            log.add(WHEN, "line %d" % number)
        self.assertTrue(log.flush(5))


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)

    def test_activity_lines_reach_the_file_next_to_config(self):
        places = startup.Places.sandbox(self.root)
        c = build_web(places, demo=demo.build_resolve(), start_worker=False)
        c.say("A line for the activity file.")
        c.shutdown()
        folder = os.path.dirname(places.config_path)
        text = read(os.path.join(folder, activity.FILE_NAME))
        self.assertIn("A line for the activity file.", text)


if __name__ == "__main__":
    unittest.main()
