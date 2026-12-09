"""Sharper pictures (cuts about 480 px, photos about 1280 px)."""

import unittest

from drs_companion.adapter.photos import PhotoWork
from tests.fake_world import calls_named, make_adapter, make_world, settings


class SizeTests(unittest.TestCase):
    def test_default_picture_sizes(self):
        resolve, _, _ = make_world()
        resolve.import_any_photo = True
        adapter, _ = make_adapter(resolve)
        uids = [f.uid for f in adapter.list_clips()]
        adapter.cut_pictures(adapter.plan_cuts("marked", uids,
                                               settings()).cut_list)
        work = PhotoWork()
        adapter.photo_job(work.import_photos, ["X:\\P\\A.DNG"])
        adapter.photo_job(work.thumbnails)
        sizes = [c[2][-1]["maxDimension"] for c in
                 calls_named(resolve, "MediaPoolItem", "ExportFrame") +
                 calls_named(resolve, "PhotoAlbumItem", "ExportFrame")]
        self.assertEqual(sorted(set(sizes)), [480])  # photos: no DRS picture


if __name__ == "__main__":
    unittest.main()
