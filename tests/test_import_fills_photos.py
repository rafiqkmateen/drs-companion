"""Import folder also fills the Photos list (fake DRS only).

The photos are imported once; their album is made by a later job, never
from inside the import's own callback, and the previews come after it.
"""

import os
import unittest

from drs_companion.logic import photos as photo_logic
from tests.fake_world import fake_previews
from tests.helpers import write_file
from tests.test_project_change_reset import WorldCase


@fake_previews
class ImportFolderPhotosTests(WorldCase):
    def prepare(self):
        self.resolve.import_any_photo = True

    def folder_with(self, *names):
        folder = os.path.join(self.root, "Card")
        for name in names:
            write_file(os.path.join(folder, name), "x")
        self.c.pick_folder = lambda start=None: folder
        return folder

    def own_albums(self):
        project = self.resolve.project_manager.current
        return [a for a in project.photo_albums
                if a.GetName().startswith(photo_logic.ALBUM_STEM)]

    def pool_paths(self):
        project = self.resolve.project_manager.current
        return [c.properties.get("File Path")
                for c in project.media_pool.current_folder.clips]

    def test_photos_of_the_folder_reach_the_photos_list(self):
        folder = self.folder_with("SHOT_0301.DNG", "SHOT_0302.DNG")
        before = len(self.own_albums())
        ok, error = self.act("import_folder")
        self.assertTrue(ok, error)
        self.assertTrue(self.c.wait_idle(30))
        names = [i["name"] for i in self.c.state()["photos"]["items"]]
        self.assertEqual(names, ["SHOT_0301.DNG", "SHOT_0302.DNG"])
        self.assertEqual(len(self.own_albums()), before + 1)
        for name in ("SHOT_0301.DNG", "SHOT_0302.DNG"):  # imported once
            self.assertEqual(
                self.pool_paths().count(os.path.join(folder, name)), 1)
        items = self.c.state()["photos"]["items"]
        self.assertTrue(all(i["thumb"] for i in items))
        self.assertFalse(any(i["ticked"] for i in items))

    def test_the_import_callback_does_not_wait_for_the_album(self):
        self.folder_with("SHOT_0301.DNG")
        calls = []
        session = self.c.photos
        session._run = lambda *a: calls.append(a)  # a blocking call
        self.assertEqual(self.act("import_folder"), (True, None))
        self.assertTrue(self.c.wait_idle(30))
        self.assertEqual(calls, [])
        self.assertEqual(len(self.c.state()["photos"]["items"]), 1)

    def test_a_folder_without_photos_makes_no_album(self):
        self.folder_with("notes.txt")
        before = len(self.own_albums())
        self.act("import_folder")
        self.assertTrue(self.c.wait_idle(30))
        self.assertEqual(len(self.own_albums()), before)
        self.assertEqual(self.c.state()["photos"]["items"], [])


if __name__ == "__main__":
    unittest.main()
