"""The photo list comes back from DRS, and "album only" works.

restore_latest reads the newest album Companion made for imported photos
(never an export album) and creates or selects nothing. album_only makes a
new album of the ticked photos: no color file, no render, no export.
Restored photos export like freshly imported ones.
"""

import datetime
import unittest

from drs_companion.adapter.photos import PhotoRefused, PhotoWork
from drs_companion.logic import photos as photo_logic
from tests.fake_world import LUT, fake_previews, make_adapter, make_world
from tests.helpers import TempDir

EARLY = datetime.datetime(2026, 12, 2, 9, 0)
LATE = datetime.datetime(2026, 12, 3, 7, 5)
CHANGING = ("Create", "Set", "Add", "Import", "Start", "Save", "Load",
            "Delete", "Open", "Export")


class RestoreCase(unittest.TestCase):
    def setUp(self):
        self.resolve, self.project, _ = make_world()
        self.resolve.import_any_photo = True
        self.adapter, self.log = make_adapter(self.resolve)
        old = PhotoWork(now=lambda: EARLY)
        self.adapter.photo_job(old.import_photos, ["X:\\P\\OLD.DNG"])
        new = PhotoWork(now=lambda: LATE)
        self.adapter.photo_job(new.import_photos,
                               ["X:\\P\\A.DNG", "X:\\P\\B.DNG"])
        self.newest = self.project.photo_albums[-1]
        # An export album made after the import album must be passed over.
        pool = self.project.media_pool
        pool.CreatePhotoAlbumFromPhotos(
            photo_logic.export_album_name("2026-12-03 080000", []),
            [self.newest.items[0].clip])
        self.work = PhotoWork(now=lambda: LATE)

    def tearDown(self):
        self.assertFalse(self.resolve.crashed, "the fake Resolve crashed")
        self.assertEqual(self.resolve.refusals, [])

    def changing_calls(self):
        return [c[1] for c in self.resolve.calls
                if c[1].startswith(CHANGING) and c[1] != "ExportFrame"]


@fake_previews
class RestoreTests(RestoreCase):
    def test_restores_the_newest_own_import_album_read_only(self):
        self.resolve.calls.clear()
        found = self.adapter.photo_job(self.work.restore_latest)
        self.assertEqual([f["name"] for f in found], ["A.DNG", "B.DNG"])
        self.assertEqual(self.work.album_name, self.newest.name)
        self.assertEqual(self.changing_calls(), [])
        self.assertIsNone(self.project.current_album)

    def test_newest_by_name_whatever_order_drs_lists_them(self):
        """DRS 21.2.0.6 did not list albums oldest first."""
        self.project.photo_albums.reverse()
        found = self.adapter.photo_job(self.work.restore_latest)
        self.assertEqual([f["name"] for f in found], ["A.DNG", "B.DNG"])
        self.assertEqual(self.work.album_name, self.newest.name)

    def test_none_found_gives_an_empty_list(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        work = PhotoWork()
        self.assertEqual(adapter.photo_job(work.restore_latest), [])
        self.assertEqual(work.album_name, "")

    def test_restore_replaces_the_list(self):
        # The import makes the newest own album; restoring lists it again
        # under new ids, and the earlier ids are gone.
        first = self.adapter.photo_job(self.work.import_photos,
                                       ["X:\\P\\C.DNG"])
        found = self.adapter.photo_job(self.work.restore_latest)
        self.assertEqual([f["name"] for f in found], ["C.DNG"])
        self.assertNotEqual(found[0]["id"], first[0]["id"])
        self.assertEqual(set(self.adapter.photo_job(self.work.thumbnails)),
                         {found[0]["id"]})

    def test_ticked_restored_photos_export_correctly(self):
        found = self.adapter.photo_job(self.work.restore_latest)
        with TempDir() as folder:
            run = self.adapter.export_photos(self.work, folder,
                                             [found[1]["id"]], LUT)
        album = self.project.photo_albums[-1]
        self.assertEqual(album.name, run.album)
        self.assertEqual([i.clip for i in album.items],
                         [self.newest.items[1].clip])
        self.assertEqual([p[0] for p in run.photos], ["B.DNG"])

    def test_restored_list_from_another_project_is_not_exported(self):
        found = self.adapter.photo_job(self.work.restore_latest)
        self.resolve.add_project("Other")
        with self.assertRaises(PhotoRefused):
            self.adapter.photo_job(self.work.export_items,
                                   [found[0]["id"]])

    def test_clear_forgets_the_list(self):
        found = self.adapter.photo_job(self.work.restore_latest)
        self.work.clear()
        self.assertEqual(self.work.album_name, "")
        self.assertEqual(self.adapter.photo_job(self.work.thumbnails), {})
        with self.assertRaises(PhotoRefused):
            self.adapter.photo_job(self.work.export_items, [found[0]["id"]])


class AlbumOnlyTests(RestoreCase):
    def test_new_album_of_the_ticked_photos_and_nothing_else(self):
        found = self.adapter.photo_job(self.work.restore_latest)
        count = len(self.project.photo_albums)
        self.resolve.calls.clear()
        name = self.adapter.photo_job(self.work.album_only,
                                      [found[1]["id"]])
        self.assertEqual(len(self.project.photo_albums), count + 1)
        album = self.project.photo_albums[-1]
        self.assertEqual(album.name, name)
        self.assertEqual([i.clip for i in album.items],
                         [self.newest.items[1].clip])
        self.assertEqual(self.changing_calls(),
                         ["CreatePhotoAlbumFromPhotos"])
        self.assertIsNone(self.project.current_album)
        self.assertFalse(self.project.jobs)

    def test_album_only_album_is_not_restored_later(self):
        found = self.adapter.photo_job(self.work.restore_latest)
        self.adapter.photo_job(self.work.album_only, [found[0]["id"]])
        again = PhotoWork()
        self.adapter.photo_job(again.restore_latest)
        self.assertEqual(again.album_name, self.newest.name)

    def test_nothing_ticked_is_refused(self):
        self.adapter.photo_job(self.work.restore_latest)
        count = len(self.project.photo_albums)
        with self.assertRaises(PhotoRefused):
            self.adapter.photo_job(self.work.album_only, [])
        self.assertEqual(len(self.project.photo_albums), count)


if __name__ == "__main__":
    unittest.main()
