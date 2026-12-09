"""Preview order, the untitled project, jobs lost mid-way, import types,
refused changes and the log file, on the fake DRS only."""

import datetime
import os
import unittest
from concurrent.futures import Future
from unittest import mock

from drs_companion import __main__ as entry
from drs_companion.adapter.photos import PhotoWork
from drs_companion.adapter.resolve_adapter import Status
from drs_companion.logic.settings import Settings
from drs_companion.testing.fake_resolve import FakeMediaPoolItem
from tests.fake_world import (calls_named, fake_previews, make_adapter,
                              make_world)
from tests.helpers import TempDir, write_file
from tests.test_project_change_reset import WorldCase
from tests import test_photo_list_restore_screen as restore_screen
from tests import test_windowless_start as windowless

NOW = datetime.datetime(2026, 12, 3, 9, 10)


# ----- Previews only for photos still without one, newest first ---------

@fake_previews
class PreviewOrderTests(unittest.TestCase):
    def setUp(self):
        self.resolve, _, _ = make_world()
        self.resolve.import_any_photo = True
        self.adapter, _ = make_adapter(self.resolve)
        self.slow = False
        self.ticks = 0

        def clock():
            self.ticks += 1
            return self.ticks * (100.0 if self.slow else 0.0)
        self.work = PhotoWork(now=lambda: NOW, clock=clock)

    def test_second_import_gets_its_previews_only(self):
        first = self.adapter.photo_job(self.work.import_photos,
                                       ["X:\\P\\A.JPG", "X:\\P\\B.JPG"])
        self.assertEqual(len(self.adapter.photo_job(self.work.thumbnails)),
                         2)
        second = self.adapter.photo_job(self.work.import_photos,
                                        ["X:\\P\\C.JPG", "X:\\P\\D.JPG"])
        self.resolve.calls.clear()
        pictures = self.adapter.photo_job(self.work.thumbnails)
        self.assertEqual(set(pictures), {f["id"] for f in second})
        self.assertFalse(set(pictures) & {f["id"] for f in first})
        self.assertEqual(len(calls_named(self.resolve, "PhotoAlbumItem",
                                         "ExportFrame")), 0)  # never DRS


# ----- Leaving the empty untitled project keeps the choices -------------

class UntitledLeaveTests(WorldCase):
    def choose(self):
        self.c.settings.max_total_seconds = 30

    def setUp(self):
        super().setUp()
        self.real = self.c.status
        with self.c.lock:  # as if Companion first met DRS's empty project
            self.c._project_seen = None
            self.c._connected(Status(True, project="Untitled Project",
                                     project_id="untitled-id"))
        self.assertTrue(self.c.wait_idle(20))
        self.assertEqual(self.c.settings.max_total_seconds, 30)

    def config_bytes(self):
        path = self.places.config_path
        if not os.path.exists(path):
            return None
        with open(path, "rb") as handle:
            return handle.read()

    def leave(self, status=None):
        restored = []
        real_restore = self.c._restore_photos

        def counting():
            restored.append(1)
            real_restore()
        with mock.patch.object(self.c, "_restore_photos", counting):
            with self.c.lock:
                self.c._connected(status or self.real)
            self.assertTrue(self.c.wait_idle(20))
        return restored

    def test_leaving_the_empty_untitled_project_resets_nothing(self):
        before = self.config_bytes()
        restored = self.leave()
        self.assertEqual(self.c.settings.max_total_seconds, 30)
        self.assertEqual(self.config_bytes(), before)
        self.assertEqual(restored, [1])
        self.assertEqual(self.c._project_seen, self.real.project_id)

    def test_untitled_with_a_timeline_still_resets(self):
        with self.c.lock:
            self.c._connected(Status(True, project="Untitled Project",
                                     timeline="Timeline 1",
                                     project_id="untitled-id"))
        self.c.wait_idle(20)
        self.leave()
        self.assertEqual(self.c.settings.max_total_seconds,
                         Settings().max_total_seconds)

    # DRS's blank untitled project is not a project (a design choice):
    # work held while it was open is not reset when a project opens.
    def test_untitled_with_a_pick_resets_nothing(self):
        uid = next(iter(self.c.ticks))
        self.c.ticks[uid] = True
        self.leave()
        self.assertEqual(self.c.settings.max_total_seconds, 30)

    def test_untitled_with_a_title_resets_nothing(self):
        self.c.finishing["title"] = "Coast"
        self.leave()
        self.assertEqual(self.c.settings.max_total_seconds, 30)

    def test_untitled_with_a_photo_tick_resets_nothing(self):
        self.c.photos.items = [{"id": "p9", "name": "A.JPG", "thumb": "",
                                "ticked": True, "camera": ""}]
        self.leave()
        self.assertEqual(self.c.settings.max_total_seconds, 30)


# ----- DRS stopped mid-job; the next connect lists the photos again -----

class LostMidJobTests(WorldCase):
    prepare = restore_screen.RestoreTests.prepare

    def test_drs_lost_in_a_job_lists_the_photos_again(self):
        first = self.c.state()["photos"]["items"][0]["id"]
        self.c.adapter._lost("gone")  # as resolve_job does when DRS dies
        failed = Future()
        failed.set_exception(Exception("DaVinci Resolve stopped answering"))
        with self.c.lock:
            self.c._pending.append((failed, None, lambda error: None))
        self.c.wait_idle(20)
        self.assertEqual(self.act("refresh"), (True, None))
        items = self.c.state()["photos"]["items"]
        self.assertEqual(len(items), 3)
        self.assertNotIn(first, [i["id"] for i in items])

    def test_two_plain_refreshes_do_not_list_again(self):
        first = self.c.state()["photos"]["items"][0]["id"]
        self.assertEqual(self.act("refresh"), (True, None))
        self.assertEqual(self.act("refresh"), (True, None))
        self.assertIn(first, [i["id"] for i in self.c.state()["photos"]
                              ["items"]])


# ----- A Type read fault during Import folder ---------------------------

class ImportTypeFaultTests(unittest.TestCase):
    def test_type_fault_falls_back_to_the_file_name(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        tmp = TempDir()
        root = tmp.__enter__()
        self.addCleanup(tmp.__exit__, None, None, None)
        names = ("a.mp4", "SHOT_0005.JPG")
        for name in names:
            write_file(os.path.join(root, name))
        resolve.importable.update(os.path.join(root, n) for n in names)
        def faulty(item, propertyName=None):
            raise RuntimeError("bridge hiccup")
        with mock.patch.object(FakeMediaPoolItem, "GetClipProperty",
                               faulty):
            result = adapter.import_folder(root)
        self.assertEqual(result.count, 2)
        self.assertEqual([p.GetName() for p in result.photos],
                         ["SHOT_0005.JPG"])


# ----- A refused action keeps the Done bar and the notice ---------------

class RefusedKeepsTests(WorldCase):
    def test_refused_action_keeps_done_bar_and_notice(self):
        done = {"kind": "done", "title": "Old", "text": "", "path": ""}
        waiting = Future()
        for name, args in (("refresh", {}), ("plan_cuts", {}),
                           ("photo_export", {})):
            with self.subTest(name=name):
                with self.c.lock:
                    self.c.result, self.c.notice = dict(done), "Old error"
                    self.c._pending.append((waiting, None, None))
                ok, error = self.c.action(name, args)
                with self.c.lock:
                    self.c._pending.remove((waiting, None, None))
                self.assertFalse(ok)
                self.assertEqual(self.c.result, done)
                self.assertEqual(self.c.notice, "Old error")

    def test_accepted_action_still_clears(self):
        with self.c.lock:
            self.c.result = {"kind": "done", "title": "Old", "text": "",
                             "path": ""}
            self.c.notice = "Old error"
        self.assertEqual(self.act("refresh"), (True, None))
        self.assertIsNone(self.c.result)
        self.assertEqual(self.c.notice, "")


# ----- A second start keeps the running copy's log ----------------------

class LogAppendTests(unittest.TestCase):
    setUp = windowless.WindowlessStartTests.setUp
    streams = windowless.WindowlessStartTests.streams
    start = windowless.WindowlessStartTests.start
    log_text = windowless.WindowlessStartTests.log_text

    def test_a_second_start_keeps_the_first_log(self):
        def first(alert=None):
            print("first copy running", file=self.s.stdout)
            return 0

        def second(alert=None):
            print("second copy", file=self.s.stdout)
            return 0
        self.start(first)
        self.start(second)
        text = self.log_text()
        self.assertIn("first copy running", text)
        self.assertIn("second copy", text)


if __name__ == "__main__":
    unittest.main()
