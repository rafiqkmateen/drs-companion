"""DRS refuses an album of old photo items (seen 21.2.0.6).

"Make the album only" and the export must use the photos read again from
the Media Pool, not the items held since the list was filled.
"""

import datetime
import unittest

from drs_companion.adapter.photos import PhotoWork
from tests.fake_world import make_adapter, make_world

NOW = datetime.datetime(2026, 12, 3, 7, 5)


class Old:
    """A photo item DRS no longer accepts for an album."""

    def __init__(self, clip):
        self.clip = clip

    def __getattr__(self, name):
        return getattr(self.clip, name)


class OldItemTests(unittest.TestCase):
    def setUp(self):
        self.resolve, self.project, _ = make_world()
        self.resolve.import_any_photo = True
        self.adapter, _ = make_adapter(self.resolve)
        self.work = PhotoWork(now=lambda: NOW)
        found = self.adapter.photo_job(self.work.import_photos,
                                       ["X:\\P\\A.DNG", "X:\\P\\B.DNG"])
        self.ids = [f["id"] for f in found]
        self.real = [self.work._items[i].GetMediaPoolItem()
                     for i in self.ids]
        for uid in self.ids:
            item = self.work._items[uid]
            clip = item.GetMediaPoolItem()
            item.GetMediaPoolItem = lambda clip=clip: Old(clip)

    def test_export_items_are_read_again_from_the_pool(self):
        items = self.adapter.photo_job(self.work.export_items, self.ids)
        self.assertEqual([c for _, c in items], self.real)
        self.assertFalse(any(isinstance(c, Old) for _, c in items))

    def test_found_also_when_another_bin_is_current(self):
        pool = self.project.GetMediaPool()
        class Empty:
            def GetClipList(self):
                return []

            def GetSubFolderList(self):
                return []

        pool.GetCurrentFolder = lambda: Empty()
        items = self.adapter.photo_job(self.work.export_items, self.ids)
        self.assertFalse(any(isinstance(c, Old) for _, c in items))


if __name__ == "__main__":
    unittest.main()