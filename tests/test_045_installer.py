"""Setup file pins for 0.4.5: one Companion at a time, ffmpeg downloads.

The setup and uninstall ask the person to close a running Companion
(Inno's AppMutex, the same name Companion holds); ffmpeg is fetched on
its own, only when it is not already installed, and its address can be
changed for a test build. The rules themselves are run by the small test
programs in installer\\tests (test_download_rule.iss and
test_removal_rule.iss); these tests only pin that the setup file uses
them and that the install guide says so.
"""

import os
import re
import unittest

from tests.helpers import PROJECT_DIR

MUTEX = "DRSCompanionRunning_B0C9BE18"


def read(*parts):
    with open(os.path.join(PROJECT_DIR, *parts), encoding="utf-8") as h:
        return h.read()


def code_part(text):
    """Return the [Code] part of a setup script without its comments."""
    code = text.split("[Code]", 1)[1]
    code = re.sub(r"\{[^}#]*\}", "", code)
    return re.sub(r"//[^\n]*", "", code)


class SetupFileTests(unittest.TestCase):
    def setUp(self):
        self.iss = read("installer", "DRS_Companion.iss")
        self.setup = self.iss.split("[Setup]", 1)[1].split("[", 1)[0]
        self.code = code_part(self.iss)

    def test_setup_and_uninstall_ask_to_close_companion(self):
        self.assertIn("AppMutex=" + MUTEX + "\n", self.setup)

    def test_ffmpeg_address_can_be_changed_for_a_test_build(self):
        self.assertRegex(self.iss, r"#ifndef FfUrl\s*\n\s*#define FfUrl ")

    def test_download_rule_is_included(self):
        self.assertIn('#include "download_rule.iss"', self.iss)

    def test_python_and_ffmpeg_are_never_in_one_download(self):
        self.assertEqual(self.code.count("DownloadPage.Add("), 1)
        self.assertEqual(self.code.count("DownloadPage.Download"), 1)
        self.assertNotIn("DownloadTemporaryFile(", self.code)

    def test_ffmpeg_is_fetched_only_when_not_installed(self):
        self.assertIn("DrsFfmpegNeeded(", self.code)
        self.assertIn("DrsSilentFetch(", self.code)

    def test_ffmpeg_is_unpacked_only_after_a_verified_download(self):
        step = self.code.split("procedure CurStepChanged", 1)[1]
        step = step.split("end;\n\n", 1)[0]
        self.assertRegex(step, r"if FfFetched then\s+InstallFfmpeg\b")
        self.assertEqual(step.count("InstallFfmpeg"), 1)

    def test_one_plain_box_when_ffmpeg_is_missing_never_when_silent(self):
        self.assertRegex(self.iss,
                         r"FfMissingText = 'ffmpeg could not be downloaded, "
                         r"so Plan cuts spaces cuts evenly\. ' \+\s+'Run this "
                         r"setup again later to add it\.';")
        self.assertRegex(self.code,
                         r"FfMissing and not WizardSilent then\s+"
                         r"SuppressibleMsgBox\(FfMissingText")

    def test_ready_page_says_an_installed_ffmpeg_is_kept(self):
        self.assertIn("ffmpeg: already here, kept", self.iss)

    def test_header_names_the_remembered_readings_file(self):
        self.assertIn("motion_memory.json", self.iss.split("[Setup]")[0])


class RemovalListTests(unittest.TestCase):
    def test_remembered_readings_are_removed_only_with_the_settings(self):
        rule = read("installer", "removal_rule.iss")
        name_rule = rule.split("function DrsSettingsFileName", 1)[1]
        name_rule = name_rule.split("end;\n", 1)[0]
        self.assertIn("(N = 'motion_memory.json')", name_rule)
        self.assertIn("(N = 'motion_memory.json.tmp')", name_rule)
        self.assertNotIn("motion_memory",
                         read("installer", "DRS_Companion.iss")
                         .split("[UninstallDelete]", 1)[1].split("[", 1)[0])

    def test_removal_test_program_covers_both_names(self):
        test = read("installer", "tests", "test_removal_rule.iss")
        self.assertIn("motion_memory.json|motion_memory.json.tmp", test)


class InstallGuideTests(unittest.TestCase):
    def setUp(self):
        self.guide = read("docs", "install-guide.md")

    def test_guide_says_setup_finishes_without_ffmpeg(self):
        self.assertIn("ffmpeg could not be downloaded", self.guide)
        self.assertIn("already has ffmpeg", self.guide)

    def test_guide_says_setup_and_uninstall_ask_to_close_companion(self):
        self.assertIn("asks you to close it", self.guide)
        self.assertIn("0.4.4", self.guide)
        self.assertIn("ends with exit code 1", self.guide)

    def test_guide_lists_the_remembered_readings_file(self):
        self.assertIn("`motion_memory.json`", self.guide)


if __name__ == "__main__":
    unittest.main()
