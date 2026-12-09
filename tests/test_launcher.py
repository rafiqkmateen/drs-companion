"""The launcher: any folder path, finds Python, plain messages.

Runs a copy of the launcher from a folder with spaces inside tests\\_work,
so nothing outside the project is touched. Windows only.
"""

import os
import shutil
import subprocess
import sys
import unittest

from tests.helpers import PROJECT_DIR, TempDir

BAT = "Launch_DRS_Companion.bat"


def copy_app(target):
    """Copy the launcher and the package into ``target``."""
    os.makedirs(target)
    shutil.copy(os.path.join(PROJECT_DIR, BAT), target)
    shutil.copytree(os.path.join(PROJECT_DIR, "drs_companion"),
                    os.path.join(target, "drs_companion"),
                    ignore=shutil.ignore_patterns("__pycache__"))


def run_bat(folder, args, env=None):
    """Run the copied launcher; answer its pause; return (code, text)."""
    done = subprocess.run(
        ["cmd", "/c", os.path.join(folder, BAT)] + args, input="\n",
        capture_output=True, text=True, timeout=300, env=env,
        cwd=os.path.dirname(folder))
    return done.returncode, done.stdout + done.stderr


@unittest.skipUnless(sys.platform == "win32", "Windows launcher")
class LauncherTests(unittest.TestCase):
    def test_lines_end_in_crlf_safe_text(self):
        with open(os.path.join(PROJECT_DIR, BAT), "rb") as handle:
            data = handle.read()
        data.decode("ascii")  # plain ASCII only, safe for cmd.exe
        # cmd.exe can lose labels in files with bare LF line ends.
        self.assertEqual(data.count(b"\n"), data.count(b"\r\n"))

    def test_runs_from_a_folder_with_spaces(self):
        with TempDir() as root:
            folder = os.path.join(root, "My Apps", "DRS Companion copy")
            copy_app(folder)
            code, text = run_bat(folder, ["--check"])
        self.assertEqual(code, 0, text)
        self.assertIn("ready to start", text)

    def test_missing_python_is_said_plainly(self):
        windir = os.environ.get("SystemRoot", r"C:\Windows")
        env = {"PATH": os.path.join(windir, "System32"),
               "SystemRoot": windir, "PATHEXT": ".COM;.EXE;.BAT;.CMD"}
        with TempDir() as root:
            folder = os.path.join(root, "No Python Here")
            copy_app(folder)
            code, text = run_bat(folder, ["--check"], env=env)
        self.assertEqual(code, 1, text)
        self.assertIn("needs Python 3.10 or later", text)
        self.assertIn("python.org", text)


if __name__ == "__main__":
    unittest.main()
