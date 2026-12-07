"""Tests for names, files, shortcut ownership, build steps and log lines.

Nothing existing is ever overwritten.
"""

import datetime
import os
import unittest

from drs_companion.logic import (buildsteps, files, logline, messages, naming,
                                 shortcut)
from tests.helpers import TempDir, write_file


class NamingTests(unittest.TestCase):
    def test_unique_name_adds_number(self):
        self.assertEqual(naming.unique_name("Edit", []), "Edit")
        self.assertEqual(naming.unique_name("Edit", ["edit"]), "Edit (2)")
        self.assertEqual(naming.unique_name("Edit", ["Edit", "Edit (2)"]),
                         "Edit (3)")

    def test_timeline_base_name(self):
        when = datetime.datetime(2026, 11, 27, 9, 14)
        self.assertEqual(naming.timeline_name("drone", when),
                         "DRS Drone Edit 2026-11-27 0914")
        self.assertNotIn("talking", naming.TIMELINE_LABELS)
        self.assertNotIn("sync", naming.TIMELINE_LABELS)

    def test_project_name_check(self):
        self.assertEqual(naming.check_project_name("  Coastline  "),
                         ("Coastline", None))
        name, problem = naming.check_project_name("   ")
        self.assertIsNone(name)
        self.assertIn("Type a name", problem)
        name, problem = naming.check_project_name("a/b")
        self.assertIsNone(name)
        self.assertIn("cannot contain", problem)

    def test_render_name_is_unique_in_folder(self):
        with TempDir() as root:
            write_file(os.path.join(root, "Coast.mp4"))
            self.assertEqual(naming.unique_render_name(root, "Coast",
                                                       (".mp4", ".mov")),
                             "Coast (2)")
            self.assertEqual(naming.unique_render_name(root, "Other",
                                                       (".mp4",)), "Other")


class FileTests(unittest.TestCase):
    def test_unique_file_path_never_overwrites(self):
        with TempDir() as root:
            first = files.unique_file_path(root, "Frame 0914", ".png")
            self.assertEqual(first, os.path.join(root, "Frame 0914.png"))
            write_file(first)
            second = files.unique_file_path(root, "Frame 0914", ".png")
            self.assertEqual(second, os.path.join(root, "Frame 0914 (2).png"))

    def test_media_files_filter(self):
        with TempDir() as root:
            for name in ("SHOT_0041.MP4", "b.mov", "c.JPG", "d.dng", "e.LRV",
                         "f.SRT", "notes.txt", "g.wav"):
                write_file(os.path.join(root, name))
            write_file(os.path.join(root, "sub", "h.mp4"))
            found = [os.path.basename(p) for p in files.media_files(root)]
            self.assertEqual(found,
                             ["b.mov", "c.JPG", "d.dng", "SHOT_0041.MP4"])
            deep = [os.path.basename(p) for p in
                    files.media_files(root, recursive=True)]
            self.assertIn("h.mp4", deep)

    def test_media_files_missing_folder(self):
        self.assertEqual(files.media_files(r"Q:\none"), [])


class ShortcutTests(unittest.TestCase):
    def wanted(self, folder=r"E:\Apps\DRS Companion"):
        return shortcut.wanted_shortcut(folder)

    def test_wanted_points_at_launcher_with_icon(self):
        w = self.wanted()
        self.assertEqual(w.target,
                         r"E:\Apps\DRS Companion\Launch_DRS_Companion.bat")
        self.assertEqual(w.working_dir, r"E:\Apps\DRS Companion")
        self.assertTrue(w.icon.endswith(".ico"))
        self.assertEqual(w.description, shortcut.DESCRIPTION)
        self.assertEqual(shortcut.SHORTCUT_NAME, "DRS Companion.lnk")

    def test_missing_shortcut_is_created(self):
        self.assertEqual(shortcut.decide(None, self.wanted()), "create")

    def test_matching_shortcut_is_left_as_is(self):
        self.assertEqual(shortcut.decide(self.wanted(), self.wanted()), "ok")

    def test_our_moved_shortcut_is_repaired(self):
        old = self.wanted(r"D:\Old place\DRS Companion")
        self.assertEqual(shortcut.decide(old, self.wanted()), "repair")

    def test_someone_elses_shortcut_is_never_replaced(self):
        other = shortcut.ShortcutInfo(target=r"C:\Tools\other.exe",
                                      working_dir="", icon="",
                                      description="Something else")
        self.assertEqual(shortcut.decide(other, self.wanted()), "leave")

    def test_another_live_copy_keeps_its_shortcut(self):
        # Two copies on one laptop must not swap the shortcut on
        # every start; only a shortcut whose app is gone is repaired.
        old = self.wanted(r"D:\Old place\DRS Companion")
        self.assertEqual(shortcut.decide(old, self.wanted(),
                                         target_exists=lambda p: True),
                         "leave")
        self.assertEqual(shortcut.decide(old, self.wanted(),
                                         target_exists=lambda p: False),
                         "repair")

    def test_ours_recognised_by_launcher_name_alone(self):
        old = shortcut.ShortcutInfo(
            target=r"D:\x\Launch_DRS_Companion.bat", working_dir="",
            icon="", description="")
        self.assertEqual(shortcut.decide(old, self.wanted()), "repair")


class BuildStepTests(unittest.TestCase):
    def test_all_steps_ok_allows_render(self):
        report = buildsteps.BuildReport("DRS Drone Edit 2026-11-27 0914")
        report.add("clips", True, "7 clips placed")
        report.add("transitions", True, "6 transitions")
        report.add("lut", True, "checked on 7 clips")
        self.assertTrue(report.render_allowed())
        self.assertIsNone(report.incomplete_message())

    def test_failed_step_blocks_render_and_names_timeline(self):
        report = buildsteps.BuildReport("DRS Drone Edit 2026-11-27 0914")
        report.add("clips", True, "")
        report.add("transitions", False, "Whip was not added")
        self.assertFalse(report.render_allowed())
        text = report.incomplete_message()
        self.assertIn("DRS Drone Edit 2026-11-27 0914", text)
        self.assertIn("incomplete", text)
        self.assertIn("Whip was not added", text)

    def test_missing_required_step_blocks_render(self):
        report = buildsteps.BuildReport("T")
        report.add("clips", True, "")
        self.assertFalse(report.render_allowed())


class LogTests(unittest.TestCase):
    def test_line_has_time_stamp(self):
        when = datetime.datetime(2026, 11, 27, 9, 14, 2)
        line = logline.LogLine.make("Picked SHOT_0041.MP4", when=when)
        self.assertEqual(line.text(), "09:14:02 Picked SHOT_0041.MP4")
        self.assertEqual(line.level, "info")
        warn = logline.LogLine.make("Too short", "warning", when=when)
        self.assertEqual(warn.level, "warning")
        with self.assertRaises(ValueError):
            logline.LogLine.make("x", "loud", when=when)


class MessageTests(unittest.TestCase):
    def test_scripting_steps_are_the_three_from_the_mockup(self):
        self.assertEqual(len(messages.SCRIPTING_STEPS), 3)
        self.assertIn("Preferences > System > General",
                      messages.SCRIPTING_STEPS[0])
        self.assertIn("External scripting using", messages.SCRIPTING_STEPS[1])
        self.assertIn("Local", messages.SCRIPTING_STEPS[1])
        self.assertIn("Try again", messages.SCRIPTING_STEPS[2])

    def test_sound_page_steps_are_gone(self):
        self.assertFalse(hasattr(messages, "AUTOMIX_STEPS"))


if __name__ == "__main__":
    unittest.main()
