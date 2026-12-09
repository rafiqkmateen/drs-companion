"""Photo color files (fake DRS only).

0.4.5 put no color file on PNG and JPG photos and the chosen one on raw
photos. Changed on purpose in 0.4.18 (Tier 3, his word 2026-12-09): no
photo of any type gets a color file; raw photos are exported as DRS shows
them. Album photos are still matched to their files by Media Pool id,
never by name or place.
"""

import datetime
import unittest

from drs_companion.adapter.photos import PhotoWork
from drs_companion.web.photos import PhotoSession
from tests.fake_world import calls_named, make_adapter, make_world
from tests.helpers import TempDir

NOW = datetime.datetime(2026, 12, 5, 20, 30, 15)
PATHS = ["X:\\Photos\\A.png", "X:\\Photos\\B.jpg", "X:\\Photos\\C.DNG",
         "X:\\Photos\\D.JPEG"]


class DisplayPhotoCase(unittest.TestCase):
    def setUp(self):
        self.resolve, self.project, _ = make_world()
        self.resolve.import_any_photo = True
        self.adapter, self.log = make_adapter(self.resolve,
                                              now=lambda: NOW)
        self.work = PhotoWork(now=lambda: NOW)
        self.adapter.photo_job(self.work.import_photos, list(PATHS))
        self.first_album = self.project.photo_albums[0]
        self._tmp = TempDir()
        self.folder = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)

    def tearDown(self):
        self.assertFalse(self.resolve.crashed, "the fake Resolve crashed")
        self.assertEqual(self.resolve.refusals, [])

    def export(self, ids):
        return self.adapter.export_photos(self.work, self.folder, list(ids))


class NoColorFileTests(DisplayPhotoCase):
    def test_png_jpg_and_raw_all_get_none(self):
        run = self.export(["p1", "p2", "p3", "p4"])
        self.assertIsNotNone(run.job)
        self.assertEqual(calls_named(self.resolve, "Graph", "SetLUT"), [])
        self.assertEqual(calls_named(self.resolve, "Project",
                                     "RefreshLUTList"), [])
        for item in self.first_album.items:
            self.assertFalse(item.GetNodeGraph().GetLUT(1))

    def test_raw_only_export_is_not_refused(self):
        run = self.export(["p3"])
        self.assertEqual([p[0] for p in run.photos], ["C.DNG"])

    def test_unknown_file_is_not_refused(self):
        from drs_companion.adapter import resolve_adapter as ra
        original = ra._pool_id
        ra._pool_id = lambda item: None
        self.addCleanup(setattr, ra, "_pool_id", original)
        run = self.export(["p1", "p3"])
        self.assertEqual(len(run.photos), 2)
        self.assertEqual(calls_named(self.resolve, "Graph", "SetLUT"), [])

    def test_pool_id_lives_in_the_adapter_and_photos_uses_it(self):
        from drs_companion.adapter import photos, resolve_adapter
        self.assertIs(photos._pool_id, resolve_adapter._pool_id)


class SessionTests(unittest.TestCase):
    def test_note_says_no_photo_gets_a_color_file(self):
        run = type("Run", (), {"photos": [1, 2], "album": "Album",
                               "albums": ["Album"]})()
        note = PhotoSession._export_note(run, "F:\\Out")
        self.assertIn("No color file is put on any photo", note)
        self.assertNotIn("PNG and JPG", note)


if __name__ == "__main__":
    unittest.main()
