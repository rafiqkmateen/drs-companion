"""Import folder also fills Photos, without a second import.

import_folder hands back the imported photo items; PhotoWork.adopt makes
the app's own album of them.
"""

import datetime
import os
import unittest

from drs_companion.adapter.photos import PhotoRefused, PhotoWork
from drs_companion.logic import photos as photo_logic
from tests.fake_world import (calls_named, fake_previews, make_adapter,
                              make_world)
from tests.helpers import TempDir, write_file

NOW = datetime.datetime(2026, 12, 3, 7, 5)
CHANGING = ("SetCurrentPhotoAlbum", "SetRenderSettings", "AddRenderJob",
            "SetPhotoRenderSettings", "SetLUT", "AddVersion", "ImportMedia")


@fake_previews
class AdoptTests(unittest.TestCase):
    def setUp(self):
        self.resolve, self.project, _ = make_world()
        self.adapter, _ = make_adapter(self.resolve)
        self.work = PhotoWork(now=lambda: NOW)
        tmp = TempDir()
        root = tmp.__enter__()
        self.addCleanup(tmp.__exit__, None, None, None)
        names = ("a.mp4", "SHOT_0004.DNG", "SHOT_0005.JPG")
        for name in names:
            write_file(os.path.join(root, name))
        self.resolve.importable.update(os.path.join(root, n) for n in names)
        self.result = self.adapter.import_folder(root)

    def test_import_folder_returns_count_and_photo_items_only(self):
        self.assertEqual(self.result.count, 3)
        self.assertEqual(sorted(p.GetName() for p in self.result.photos),
                         ["SHOT_0004.DNG", "SHOT_0005.JPG"])

    def test_adopt_makes_the_own_album_without_importing_again(self):
        self.resolve.calls.clear()
        found = self.adapter.photo_job(self.work.adopt, self.result.photos)
        self.assertEqual([f["name"] for f in found],
                         ["SHOT_0004.DNG", "SHOT_0005.JPG"])
        self.assertTrue(all(f["id"] for f in found))
        album = self.project.photo_albums[-1]
        self.assertEqual(album.name, photo_logic.album_name(NOW, []))
        self.assertEqual(self.work.album_name, album.name)
        names = {c[1] for c in self.resolve.calls}
        self.assertFalse(names & set(CHANGING), names & set(CHANGING))

    def test_adopted_photos_export_and_get_thumbnails(self):
        found = self.adapter.photo_job(self.work.adopt, self.result.photos)
        ids = [f["id"] for f in found]
        items = self.adapter.photo_job(self.work.export_items, ids)
        self.assertEqual([c for _, c in items], list(self.result.photos))
        self.assertEqual(set(self.adapter.photo_job(self.work.thumbnails)),
                         set(ids))

    def test_adopt_keeps_photos_listed_before(self):
        self.resolve.import_any_photo = True
        first = self.adapter.photo_job(self.work.import_photos,
                                       ["X:\\P\\EARLIER.DNG"])
        found = self.adapter.photo_job(self.work.adopt, self.result.photos)
        both = [f["id"] for f in first + found]
        self.assertEqual(len(set(both)), 3)
        self.assertEqual(len(self.adapter.photo_job(self.work.export_items,
                                                    both)), 3)

    def test_album_is_made_from_the_pool_items_read_again(self):
        """Seen on DRS 21.2.0.6: the items ImportMedia returned are refused
        for an album a few jobs later; the same photos read again from the
        bin are accepted."""
        class Old:
            def __init__(self, clip):
                self.clip = clip

            def GetUniqueId(self):
                return self.clip.GetUniqueId()

            def __getattr__(self, name):
                return getattr(self.clip, name)

        pool = self.project.GetMediaPool()
        real = pool.CreatePhotoAlbumFromPhotos
        given = []

        def create(name, clips):
            given.extend(clips)
            return None if any(isinstance(c, Old) for c in clips) \
                else real(name, clips)

        pool.CreatePhotoAlbumFromPhotos = create
        old = tuple(Old(c) for c in self.result.photos)
        found = self.adapter.photo_job(self.work.adopt, old)
        self.assertEqual(len(found), 2)
        self.assertEqual(given, list(self.result.photos))

    def test_no_album_from_resolve_is_refused(self):
        with self.assertRaises(PhotoRefused):
            self.adapter.photo_job(self.work.adopt, ())
        self.assertEqual(self.work.album_name, "")


if __name__ == "__main__":
    unittest.main()
