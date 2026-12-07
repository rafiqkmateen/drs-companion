"""No black console window; a log file and a box on a crash.

The launcher still checks Python in its console, then starts the app
without one (pyw / pythonw) and closes. No real process is started, no
real box is shown and no log is written in the app folder here.
"""

import os
import types
import unittest

from drs_companion import __main__ as entry
from tests.helpers import PROJECT_DIR, TempDir

BAT = os.path.join(PROJECT_DIR, "Launch_DRS_Companion.bat")


def bat_text():
    with open(BAT, encoding="ascii") as handle:
        return handle.read()


class LauncherTextTests(unittest.TestCase):
    def test_starts_without_a_console_and_closes(self):
        text = bat_text()
        self.assertIn("pyw -3", text)
        self.assertIn("pythonw", text)
        self.assertIn('start "" ', text)
        self.assertIn("-m drs_companion %*", text)

    def test_keeps_the_python_check_and_its_message(self):
        text = bat_text()
        self.assertIn("sys.version_info >= (3, 10)", text)
        self.assertIn("needs Python 3.10 or later", text)
        self.assertIn("python.org", text)

    def test_check_stays_in_the_console(self):
        self.assertIn('if /i "%~1"=="--check"', bat_text())


class WindowlessStartTests(unittest.TestCase):
    def setUp(self):
        self._tmp = TempDir()
        self.folder = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.boxes = []

    def streams(self, windowless=True):
        out = None if windowless else types.SimpleNamespace(
            write=lambda text: len(text), flush=lambda: None)
        return types.SimpleNamespace(stdout=out, stderr=out)

    def start(self, main_fn, windowless=True):
        streams = self.s = self.streams(windowless)
        code = entry.start(streams=streams, folder=self.folder,
                           box=self.boxes.append, main_fn=main_fn)
        handle = streams.stdout
        if windowless and handle is not None:
            handle.close()
        return code, streams

    def log_text(self):
        with open(os.path.join(self.folder, entry.LOG_NAME),
                  encoding="utf-8") as handle:
            return handle.read()

    def test_output_goes_to_the_log_file(self):
        def main(alert=None):
            print("served at http://127.0.0.1:1", file=self.s.stdout)
            return 0
        code, streams = self.start(main)
        self.assertEqual(code, 0)
        self.assertIn("served at", self.log_text())
        self.assertEqual(self.boxes, [])

    def test_a_crash_shows_a_box_and_is_logged(self):
        def main(alert=None):
            raise RuntimeError("the port is taken")
        code, _ = self.start(main)
        self.assertEqual(code, 1)
        self.assertEqual(len(self.boxes), 1)
        self.assertIn("the port is taken", self.boxes[0])
        self.assertIn(entry.LOG_NAME, self.boxes[0])
        self.assertIn("RuntimeError", self.log_text())

    def test_the_box_reaches_the_app_for_a_missing_edge(self):
        seen = []

        def main(alert=None):
            seen.append(alert)
            return 0
        self.start(main)
        self.assertIsNotNone(seen[0])
        seen[0]("Microsoft Edge was not found.")
        self.assertEqual(self.boxes, ["Microsoft Edge was not found."])

    def test_a_big_log_becomes_the_one_previous_log(self):
        log = os.path.join(self.folder, entry.LOG_NAME)
        old = log[:-4] + ".previous.log"
        with open(old, "w", encoding="utf-8") as handle:
            handle.write("oldest")
        with open(log, "w", encoding="utf-8") as handle:
            handle.write("x" * (entry.LOG_LIMIT_BYTES + 1))

        def main(alert=None):
            print("fresh start", file=self.s.stdout)
            return 0
        self.start(main)
        self.assertEqual(self.log_text().strip(), "fresh start")
        self.assertEqual(os.path.getsize(old), entry.LOG_LIMIT_BYTES + 1)

    def test_a_console_run_keeps_its_console(self):
        seen = []

        def main(alert=None):
            seen.append(alert)
            return 0
        code, streams = self.start(main, windowless=False)
        self.assertEqual(code, 0)
        self.assertIsNone(seen[0])
        self.assertFalse(os.path.exists(os.path.join(self.folder,
                                                     entry.LOG_NAME)))


if __name__ == "__main__":
    unittest.main()
