"""The photo export uses the Media Pool id saved when the photo was listed.

A held album item can stop naming its Media Pool photo (guessed: after a
later import). The photo is found again by its saved id, or the export is
refused plainly; it is never matched by name (two photos can share one).
"""

import datetime
import unittest

from drs_companion.adapter.photos import PhotoRefused, PhotoWork
from drs_companion.testing import fake_resolve as fk
from tests.fake_world import make_adapter, make_world

NOW = datetime.datetime(2026, 12, 4, 7, 5)


class SavedIdTests(unittest.TestCase):
    def setUp(self):
        self.resolve, self.project, _ = make_world()
        self.resolve.import_any_photo = True
        self.adapter, _ = make_adapter(self.resolve)
        self.work = PhotoWork(now=lambda: NOW)
        found = self.adapter.photo_job(self.work.import_photos,
                                       ["X:\\P\\A.DNG", "X:\\P\\B.DNG"])
        self.ids = [f["id"] for f in found]
        self.clips = [self.work._items[i].clip for i in self.ids]

    def items(self, ids=None):
        return self.adapter.photo_job(self.work.export_items,
                                      ids or self.ids)

    def test_held_item_with_no_pool_item_still_finds_the_photo(self):
        self.resolve.failures["PhotoAlbumItem.GetMediaPoolItem"] = None
        found = self.items()
        self.assertEqual([c for _, c in found], self.clips)
        self.assertEqual([n for n, _ in found], ["A.DNG", "B.DNG"])

    def test_held_item_that_raises_still_finds_the_photo(self):
        def broken(item, **kwargs):
            raise RuntimeError("stale")
        self.resolve.failures["PhotoAlbumItem.GetMediaPoolItem"] = broken
        found = self.items()
        self.assertEqual([c for _, c in found], self.clips)

    def test_a_later_import_does_not_change_the_photo(self):
        self.adapter.photo_job(self.work.import_photos, ["X:\\Q\\A.DNG"])
        self.resolve.failures["PhotoAlbumItem.GetMediaPoolItem"] = None
        found = self.items([self.ids[0]])
        self.assertIs(found[0][1], self.clips[0])

    def test_photo_gone_from_the_pool_is_refused_not_guessed(self):
        # Another photo of the same name stays in the pool.
        folder = self.project.media_pool.current_folder
        twin = folder.add_clip(fk.FakeMediaPoolItem(self.resolve, {
            "Clip Name": "A.DNG", "Type": "Still", "Frames": "1"}))
        for each in list(folder.clips):
            if each is self.clips[0]:
                folder.clips.remove(each)
        with self.assertRaises(PhotoRefused) as caught:
            self.items([self.ids[0]])
        text = str(caught.exception)
        self.assertIn("A.DNG is no longer in the Media Pool", text)
        self.assertIn("nothing was exported", text)
        self.assertIsNotNone(twin)

    def test_no_saved_id_is_refused(self):
        self.work._pool_ids[self.ids[0]] = None
        with self.assertRaises(PhotoRefused) as caught:
            self.items([self.ids[0]])
        self.assertIn("did not say which file A.DNG is", str(caught.exception))

    def test_clear_forgets_the_saved_ids(self):
        self.work.clear()
        self.assertEqual(self.work._pool_ids, {})


if __name__ == "__main__":
    unittest.main()
