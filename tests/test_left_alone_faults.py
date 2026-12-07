"""Faults left alone in 0.4.0, fixed in 0.4.1 (fake DRS only).

* The photos and export folder boxes wrap a path after a backslash.
* Two color files with the same name can each be picked and are told
  apart on screen; a saved pick keeps meaning the same file.
* Render presets and the photo color file can go back to "Not chosen".
* The browser question box names the browsers on its buttons.
* Close Companion works while Plan cuts reads the videos: the reader is
  stopped, nothing is left running and no plan is kept.
"""

import os
import threading
import time
import unittest

from drs_companion import startup
from drs_companion.__main__ import build_web
from drs_companion.logic import luts
from drs_companion.testing import demo
from tests.helpers import TempDir, write_file
from tests.test_connect_notice import page_has, read_js


class _Empty:
    @staticmethod
    def read():
        return ""


class BlockingFfmpeg:
    """Stands in for ffmpeg: prints one sample, then waits to be killed."""

    started = []

    def __init__(self, command, **options):
        self.killed = threading.Event()
        self.returncode = None
        self.stdout = self._lines()
        self.stderr = _Empty()
        BlockingFfmpeg.started.append(self)

    def _lines(self):
        yield "frame:0 pts:0 pts_time:0\n"
        yield "lavfi.scene_score=0.1\n"
        self.killed.wait(20)

    def poll(self):
        return -9 if self.killed.is_set() else None

    def wait(self, timeout=None):
        self.returncode = -9 if self.killed.is_set() else 0
        return self.returncode

    def kill(self):
        self.killed.set()


class WorldCase(unittest.TestCase):
    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.places = startup.Places.sandbox(self.root)

    def start(self):
        c = build_web(self.places, demo=demo.build_resolve(),
                      start_worker=False)
        self.addCleanup(c.shutdown)
        c.first_start = False
        c.begin()
        self.assertTrue(c.wait_idle())
        return c


class SameNamedColorFileTests(WorldCase):
    def setUp(self):
        super().setUp()
        for folder in ("Camera A", "Camera B"):
            write_file(os.path.join(self.places.lut_root, folder,
                                    "Look.cube"), "LUT_3D_SIZE 2\n")

    def test_shown_names_tell_them_apart(self):
        names = luts.shown_names(luts.scan_luts(self.places.lut_root))
        self.assertEqual(names["Camera A\\Look.cube"], "Camera A\\Look")
        self.assertEqual(names["Camera B\\Look.cube"], "Camera B\\Look")

    def test_a_unique_name_is_shown_plain(self):
        entries = [luts.LutEntry("Warm", "Film\\Warm.cube", "R:\\Warm.cube")]
        self.assertEqual(luts.shown_names(entries),
                         {"Film\\Warm.cube": "Warm"})

    def test_the_second_one_can_be_picked_for_video_and_photos(self):
        c = self.start()
        shown = c._export()["luts"]
        self.assertIn("Camera A\\Look", shown)
        self.assertIn("Camera B\\Look", shown)
        self.assertEqual(len(shown), len(set(shown)))
        self.assertEqual(c.action("set_lut", {"lut": "Camera B\\Look"}),
                         (True, None))
        self.assertEqual(c.settings.lut, "Camera B\\Look.cube")
        self.assertEqual(c._export()["lut"], "Camera B\\Look")
        self.assertEqual(c._drone_lut().relative, "Camera B\\Look.cube")
        self.assertEqual(c.action("set_photo_lut",
                                  {"lut": "Camera B\\Look"}), (True, None))
        self.assertEqual(c.settings.photo_lut, "Camera B\\Look.cube")
        self.assertEqual(c._export()["photoLut"], "Camera B\\Look")

    def test_a_saved_pick_keeps_meaning_the_same_file(self):
        c = self.start()
        c.settings.lut = "Camera B\\Look.cube"
        c._match_saved_luts()
        self.assertEqual(c._export()["lut"], "Camera B\\Look")
        self.assertEqual(c._drone_lut().relative, "Camera B\\Look.cube")


class NotChosenTests(WorldCase):
    def test_page_offers_not_chosen_on_the_three_menus(self):
        page_has(self, "if (!value || clearable) s.appendChild(h('option', "
                       "{ value: '', selected: !value, disabled: !clearable, "
                       "text: 'Not chosen' }));")
        js = read_js()
        self.assertEqual(js.count("busy, '', true)"), 3)
        for call in ("act('set_preset', { preset: v })",
                     "act('set_still_preset', { preset: v })",
                     "act('set_photo_lut', { lut: v })"):
            line = next(x for x in js.splitlines() if call in x)
            self.assertIn("busy, '', true)", line)

    def test_empty_choice_clears_the_saved_one(self):
        c = self.start()
        c.settings.render_preset = c.settings.still_preset = "Sample Video"
        c.settings.photo_lut = demo.SAMPLE_LUT
        for name, args in (("set_preset", {"preset": ""}),
                           ("set_still_preset", {"preset": ""}),
                           ("set_photo_lut", {"lut": ""})):
            self.assertEqual(c.action(name, args), (True, None))
        self.assertIsNone(c.settings.render_preset)
        self.assertIsNone(c.settings.still_preset)
        self.assertIsNone(c.settings.photo_lut)


class FolderBoxTests(unittest.TestCase):
    def test_folder_boxes_wrap_after_a_backslash(self):
        page_has(self, "function pathText(p) {")
        page_has(self, "h('wbr')")
        js = read_js()
        self.assertEqual(js.count("? pathText("), 2)
        self.assertNotIn("text: P.folder || 'Not chosen'", js)
        self.assertNotIn("text: ex.folder || 'Not chosen'", js)


class FakeUser32:
    """Records the browser box; runs the hook as Windows would."""

    def __init__(self, press=7, hook_ok=True):
        self.press, self.hook_ok = press, hook_ok
        self.labels, self.text, self.unhooked = {}, "", False
        self.proc = None

    def SetWindowsHookExW(self, kind, proc, module, thread):
        self.proc = proc
        return 1234 if self.hook_ok else None

    def CallNextHookEx(self, hook, code, wparam, lparam):
        return 0

    def SetDlgItemTextW(self, window, item, text):
        self.labels[item] = text
        return 1

    def UnhookWindowsHookEx(self, hook):
        self.unhooked = True
        return 1

    def MessageBoxW(self, owner, text, title, flags):
        self.text = text
        if self.proc is not None and self.hook_ok:
            self.proc(5, 99, 0)  # the box is about to show
        return self.press


class BrowserBoxTests(unittest.TestCase):
    def test_buttons_name_the_browsers(self):
        fake = FakeUser32(press=6)
        self.assertEqual(startup.ask_browser(user32=fake), "chrome")
        self.assertEqual(fake.labels[6], "&Chrome")
        self.assertEqual(fake.labels[7], "&Edge")
        self.assertNotIn("Yes", fake.text)
        self.assertTrue(fake.unhooked)

    def test_edge_and_closing(self):
        self.assertEqual(startup.ask_browser(user32=FakeUser32(press=7)),
                         "edge")
        self.assertIsNone(startup.ask_browser(user32=FakeUser32(press=2)))

    def test_without_the_hook_the_text_says_which_is_which(self):
        fake = FakeUser32(press=7, hook_ok=False)
        self.assertEqual(startup.ask_browser(user32=fake), "edge")
        self.assertIn("Yes: Google Chrome", fake.text)
        self.assertEqual(fake.labels, {})


class PracticeCloseDrsTests(WorldCase):
    def test_practice_drs_counts_as_gone_once_it_has_quit(self):
        c = self.start()
        self.assertTrue(c.adapter.resolve_process_running())
        self.assertEqual(c.action("close_resolve", {}), (True, None))
        c.wait_idle()
        self.assertFalse(c.adapter.resolve_process_running())
        end = time.monotonic() + 10
        while c.drs_closing and time.monotonic() < end:
            c.pump()
            time.sleep(0.05)
        self.assertFalse(c.drs_closing)
        self.assertIn("DaVinci Resolve has closed.",
                      [line["text"] for line in c.log])


class PracticeLaunchDrsTests(WorldCase):
    def test_practice_run_watches_drs_like_a_real_start(self):
        import inspect
        from drs_companion import __main__ as entry
        self.assertIn("practice_ffmpeg=True, auto_watch=True",
                      inspect.getsource(entry.main_web))

    def test_launch_after_close_opens_practice_drs_again(self):
        c = build_web(self.places, demo=demo.build_resolve(),
                      start_worker=False, auto_watch=True)
        self.addCleanup(c.shutdown)
        c.first_start = False
        c.begin()
        self.assertTrue(c.wait_idle())
        self.assertEqual(c.action("close_resolve", {}), (True, None))
        c.wait_idle()
        self.assertTrue(c.drs_closing)
        end = time.monotonic() + 10
        while c.drs_closing and time.monotonic() < end:
            c.pump()
            time.sleep(0.05)
        self.assertFalse(c.drs_closing)
        self.assertFalse(c.status.connected)
        self.assertEqual(c.action("launch_resolve", {}), (True, None))
        self.assertTrue(c.adapter.resolve_process_running())
        end = time.monotonic() + 20  # it connects by itself, no Refresh
        while not (c.status and c.status.connected) and \
                time.monotonic() < end:
            c.pump()
            time.sleep(0.05)
        self.assertTrue(c.status.connected)


class CloseWhilePlanningTests(WorldCase):
    def setUp(self):
        super().setUp()
        BlockingFfmpeg.started = []

    def planning(self):
        c = self.start()
        c.ffmpeg = "ffmpeg.exe"
        c.adapter._motion_popen = BlockingFfmpeg
        for clip in c.facts[:2]:
            self.assertEqual(c.action("set_clip", {"id": clip.uid,
                                                   "picked": True}),
                             (True, None))
        self.assertEqual(c.action("plan_cuts", {}), (True, None))
        end = time.monotonic() + 10
        while not BlockingFfmpeg.started and time.monotonic() < end:
            time.sleep(0.02)
        self.assertEqual(len(BlockingFfmpeg.started), 1)
        return c

    def test_close_stops_the_reader_and_keeps_no_plan(self):
        c = self.planning()
        thread = c.worker._thread
        self.assertTrue(c.can_quit())
        self.assertEqual(c.action("quit", {}), (True, None))
        self.assertTrue(c.stopping.is_set())
        c.shutdown()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(BlockingFfmpeg.started), 1)
        self.assertTrue(BlockingFfmpeg.started[0].killed.is_set())
        c.pump()
        self.assertIsNone(c.plan)
        texts = " ".join(line["text"] for line in c.log)
        self.assertNotIn("evenly spaced", texts)
        self.assertNotIn("cuts planned", texts)

    def test_window_closed_while_planning_leaves_nothing_running(self):
        c = self.planning()
        thread = c.worker._thread
        c.shutdown()  # the window was closed: no quit action came
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertTrue(BlockingFfmpeg.started[0].killed.is_set())
        c.pump()
        self.assertIsNone(c.plan)

    def test_a_render_still_holds_close(self):
        c = self.planning()
        c.render_percent = 5
        self.assertFalse(c.can_quit())
        ok, error = c.action("quit", {})
        self.assertFalse(ok)
        c.render_percent = None
        c.adapter.stop_planning()  # end the reader for the clean-up

    def test_a_plan_that_lands_after_close_is_not_kept(self):
        c = self.start()
        c.stopping.set()
        c._planned(object())
        self.assertIsNone(c.plan)


if __name__ == "__main__":
    unittest.main()
