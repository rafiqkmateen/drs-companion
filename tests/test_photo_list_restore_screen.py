"""The Photos list comes back, and "album only" makes an album.

On connect or a project change the list is filled from the project's
newest own import album, none ticked (fake DRS only).
"""

import unittest

from drs_companion.logic import photos as photo_logic
from tests.test_connect_notice import page_has
from tests.test_project_change_reset import WorldCase

OLD = photo_logic.ALBUM_STEM + " 2026-12-01 1000"
NEW = photo_logic.ALBUM_STEM + " 2026-12-02 1000"
EXPORT = photo_logic.EXPORT_ALBUM_STEM + " 2026-12-03 1000"


class RestoreTests(WorldCase):
    def prepare(self):
        project = self.resolve.project_manager.current
        pool = project.media_pool
        stills = [c for c in pool.current_folder.clips
                  if c.properties.get("Type") == "Still"]
        self.assertGreaterEqual(len(stills), 4)
        pool.CreatePhotoAlbumFromPhotos(OLD, stills[:1])
        pool.CreatePhotoAlbumFromPhotos(NEW, stills[1:4])
        pool.CreatePhotoAlbumFromPhotos(EXPORT, stills[:2])

    def names(self):
        return [i["name"] for i in self.c.state()["photos"]["items"]]

    def albums(self):
        project = self.resolve.project_manager.current
        return {a.GetName(): a for a in project.photo_albums}

    def test_connect_lists_the_newest_import_album_none_ticked(self):
        items = self.c.state()["photos"]["items"]
        self.assertEqual(len(items), 3)
        self.assertFalse(any(i["ticked"] for i in items))

    def test_refresh_keeps_the_ticks(self):
        first = self.c.state()["photos"]["items"][0]["id"]
        self.act("photo_tick", id=first, ticked=True)
        self.assertEqual(self.act("refresh"), (True, None))
        items = self.c.state()["photos"]["items"]
        self.assertEqual(len(items), 3)
        self.assertTrue(items[0]["ticked"])

    def test_same_project_after_a_lost_connection_lists_again(self):
        first = self.c.state()["photos"]["items"][0]["id"]
        self.act("photo_tick", id=first, ticked=True)
        self.act("set_timing", total=33)
        from drs_companion.adapter.resolve_adapter import Status
        with self.c.lock:
            self.c._connected(Status(False, message="Resolve closed."))
        self.assertEqual(self.act("refresh"), (True, None))
        items = self.c.state()["photos"]["items"]
        self.assertEqual(len(items), 3)
        self.assertFalse(any(i["ticked"] for i in items))
        self.assertNotIn(first, [i["id"] for i in items])  # new items
        self.assertEqual(self.c.state()["timing"]["total"], 33)  # no reset

    def test_new_project_lists_its_own_albums_only(self):
        self.assertEqual(self.act("new_project", name="Empty trip"),
                         (True, None))
        self.assertEqual(self.names(), [])

    def test_album_only_makes_an_album_of_the_ticked(self):
        before = set(self.albums())
        ok, error = self.act("photo_album_only")
        self.assertFalse(ok)  # nothing ticked
        self.assertEqual(set(self.albums()), before)
        ids = [i["id"] for i in self.c.state()["photos"]["items"]]
        self.act("photo_tick", id=ids[0], ticked=True)
        self.act("photo_tick", id=ids[2], ticked=True)
        ok, error = self.act("photo_album_only")
        self.assertTrue(ok, error)
        made = set(self.albums()) - before
        self.assertEqual(len(made), 1)
        album = self.albums()[made.pop()]
        self.assertEqual(len(album.GetPhotoList()), 2)
        note = self.c.state()["photos"]["note"]
        self.assertIn(album.GetName(), note)
        self.assertIsNone(self.c.state()["job"])
        self.assertIsNone(self.c.render_percent)

    def test_album_only_button_is_off_with_none_ticked(self):
        page_has(self, "btn('Make the album only', () => "
                 "act('photo_album_only'), '', o || !nT)")


if __name__ == "__main__":
    unittest.main()
