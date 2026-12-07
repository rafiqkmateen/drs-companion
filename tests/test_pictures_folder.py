"""Pictures go to <export folder>\\Pictures unless Photos Browse says.

The folder follows the export folder until the Photos Browse button is
used, and is made only when a picture is exported (fake DRS only).
"""

import os
import unittest

from drs_companion.web.photos import PhotoSession
from tests.helpers import TempDir, choose_demo
from tests.test_connect_notice import WebCase, page_has

PHOTOS = ["X:\\Shots\\SHOT_0201.JPG", "X:\\Shots\\SHOT_0202.JPG"]


class PicturesFolderTests(WebCase):
    def setUp(self):
        super().setUp()
        self.export = os.path.join(self.root, "Exports")
        os.makedirs(self.export)
        self.c.settings.export_folder = self.export
        choose_demo(self.c)
        self.pictures = os.path.join(self.export, "Pictures")

    def test_default_follows_the_export_folder_and_is_not_made_early(self):
        self.assertEqual(self.c.state()["photos"]["folder"], self.pictures)
        other = os.path.join(self.root, "Other")
        os.makedirs(other)
        self.c.pick_folder = lambda start=None: other
        self.assertEqual(self.act("browse_export_folder"), (True, None))
        self.assertEqual(self.c.state()["photos"]["folder"],
                         os.path.join(other, "Pictures"))
        self.assertFalse(os.path.exists(self.pictures))
        self.assertFalse(os.path.exists(os.path.join(other, "Pictures")))

    def test_photos_browse_wins_over_the_export_folder(self):
        chosen = os.path.join(self.root, "Chosen")
        os.makedirs(chosen)
        self.assertEqual(self.act("photo_browse_folder", folder=chosen),
                         (True, None))
        other = os.path.join(self.root, "Other")
        os.makedirs(other)
        self.c.pick_folder = lambda start=None: other
        self.act("browse_export_folder")
        self.assertEqual(self.c.state()["photos"]["folder"],
                         os.path.abspath(chosen))

    def test_photo_export_makes_the_pictures_folder_then(self):
        self.assertEqual(self.act("photo_import", paths=PHOTOS)[0], True)
        ids = [i["id"] for i in self.c.state()["photos"]["items"]]
        self.act("photo_tick", id=ids[0], ticked=True)
        self.assertFalse(os.path.exists(self.pictures))
        ok, error = self.c.action("photo_export", {})
        self.assertTrue(ok, error)
        self.assertTrue(os.path.isdir(self.pictures))
        self.assertTrue(self.c.wait_idle(20))
        self.assertEqual(self.c.state()["result"]["path"], self.pictures)

    def test_still_photo_goes_to_pictures(self):
        self.assertFalse(os.path.exists(self.pictures))
        ok, error = self.act("export_photo")
        self.assertTrue(ok, error)
        self.assertTrue(self.c.wait_idle(20))
        self.assertTrue(os.path.isdir(self.pictures))
        made = [n for n in os.listdir(self.pictures) if n.endswith(".png")]
        self.assertEqual(len(made), 1, os.listdir(self.pictures))
        self.assertEqual(os.listdir(self.export), ["Pictures"])

    def test_still_photo_follows_photos_browse(self):
        chosen = os.path.join(self.root, "Chosen")
        os.makedirs(chosen)
        self.act("photo_browse_folder", folder=chosen)
        ok, error = self.act("export_photo")
        self.assertTrue(ok, error)
        self.assertTrue(self.c.wait_idle(20))
        self.assertTrue(any(n.endswith(".png") for n in os.listdir(chosen)))
        self.assertFalse(os.path.exists(self.pictures))


class NoteKindTests(unittest.TestCase):
    def test_errors_and_plain_notes_differ(self):
        session = PhotoSession(submit=lambda *a: None)
        ok, _ = session.handle("photo_export", {})
        self.assertFalse(ok)
        self.assertEqual(session.state()["noteKind"], "error")
        note = session.state()["note"]
        with TempDir() as folder:  # an action that writes no note
            self.assertEqual(session.handle("photo_browse_folder",
                                            {"folder": folder}), (True, None))
        self.assertEqual(session.state()["note"], note)  # kept, still red
        self.assertEqual(session.state()["noteKind"], "error")
        session.add([{"id": "p1", "name": "a.dng"}])  # a new plain note
        self.assertEqual(session.state()["noteKind"], "info")

    def test_page_draws_the_note_by_its_kind(self):
        page_has(self, "P.noteKind === 'error' ? 'warnline'")


if __name__ == "__main__":
    unittest.main()
