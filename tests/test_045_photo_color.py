"""0.4.5: a PNG or JPG photo gets no color file (fake DRS only).

A photo whose file is a PNG or JPG is already a finished picture, so the
photo export puts no color file on it. An export of only those needs no
color file chosen; a raw photo (for example a DNG) still needs one.
Album photos are matched to their files by Media Pool id, never by name
or place.
"""

import datetime
import unittest

from drs_companion.adapter.photos import PhotoWork
from drs_companion.adapter.resolve_adapter import AdapterError
from drs_companion.web.photos import PhotoSession
from tests.fake_world import LUT, calls_named, make_adapter, make_world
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

    def export(self, ids, lut):
        return self.adapter.export_photos(self.work, self.folder,
                                          list(ids), lut)

    def set_luts(self):
        return calls_named(self.resolve, "Graph", "SetLUT")

    def graph(self, index):
        return self.first_album.items[index].GetNodeGraph()


class NoColorFileTests(DisplayPhotoCase):
    def test_png_and_jpg_only_export_needs_no_color_file(self):
        run = self.export(["p1", "p2", "p4"], None)
        self.assertIsNotNone(run.job)
        self.assertEqual(self.set_luts(), [])
        self.assertEqual(calls_named(self.resolve, "Project",
                                     "RefreshLUTList"), [])
        self.assertEqual(run.colored, [])

    def test_png_with_a_color_file_chosen_still_gets_none(self):
        self.export(["p1"], LUT)
        self.assertEqual(self.set_luts(), [])
        self.assertFalse(self.graph(0).GetLUT(1))

    def test_mixed_export_sets_the_color_file_on_the_raw_photo_only(self):
        run = self.export(["p2", "p3"], LUT)
        self.assertEqual(len(self.set_luts()), 1)
        self.assertFalse(self.graph(1).GetLUT(1))
        self.assertTrue(self.graph(2).GetLUT(1))
        self.assertEqual(run.colored, ["C.DNG"])

    def test_mixed_export_with_none_chosen_is_refused_naming_the_raw(self):
        with self.assertRaises(AdapterError) as caught:
            self.export(["p2", "p3"], None)
        text = str(caught.exception)
        self.assertIn("color file", text)
        self.assertIn("C.DNG", text)
        self.assertNotIn("B.jpg", text)
        self.assertEqual(len(self.project.photo_albums), 1)
        self.assertEqual(calls_named(self.resolve, "Resolve", "OpenPage"),
                         [])

    def test_upper_case_jpeg_counts(self):
        self.export(["p4"], None)
        self.assertEqual(self.set_luts(), [])

    def unknown_file(self):
        # DRS does not say which file an album photo is.
        from drs_companion.adapter import resolve_adapter as ra
        original = ra._pool_id
        ra._pool_id = lambda item: None
        self.addCleanup(setattr, ra, "_pool_id", original)

    def test_unknown_file_png_by_its_name_gets_none(self):
        self.unknown_file()
        self.export(["p1", "p2"], LUT)
        self.assertEqual(self.set_luts(), [])

    def test_unknown_file_png_by_its_name_needs_no_color_file_chosen(self):
        self.unknown_file()
        run = self.export(["p1"], None)
        self.assertIsNotNone(run.job)

    def test_unknown_file_raw_by_its_name_gets_the_color_file(self):
        self.unknown_file()
        self.export(["p3"], LUT)
        self.assertEqual(len(self.set_luts()), 1)

    def test_unknown_file_with_no_file_type_is_refused_and_never_colored(self):
        self.unknown_file()
        self.first_album.items[0].clip.properties["Clip Name"] = \
            "Holiday picture"
        album_count = len(self.project.photo_albums)
        with self.assertRaises(AdapterError) as caught:
            self.export(["p1"], LUT)
        self.assertIn("could not tell what file", str(caught.exception))
        self.assertIn("Holiday picture", str(caught.exception))
        self.assertEqual(self.set_luts(), [])
        self.assertGreaterEqual(len(self.project.photo_albums), album_count)

    def test_pool_id_lives_in_the_adapter_and_photos_uses_it(self):
        from drs_companion.adapter import photos, resolve_adapter
        self.assertIs(photos._pool_id, resolve_adapter._pool_id)


class SessionTests(unittest.TestCase):
    def test_session_sends_an_export_with_no_color_file(self):
        sent = []

        class Done:
            def result(self, wait):
                raise RuntimeError("stop here")

        session = PhotoSession(submit=lambda *a: sent.append(a) or Done(),
                               lut=lambda: None)
        session.items = [{"id": "1", "name": "a.png", "ticked": True,
                          "thumb": "", "camera": ""}]
        with TempDir() as folder:
            session.folder = folder
            session.handle("photo_export", {})
        self.assertEqual(len(sent), 1)
        self.assertIsNone(sent[0][-1])

    def test_note_says_png_and_jpg_get_none(self):
        class Run:
            photos = [1, 2]
            album = "Album"
        text = PhotoSession._export_note(Run(), "F:\\Out")
        self.assertIn("PNG and JPG photos get no color file", text)

    def test_page_label_names_the_photos_that_get_one(self):
        from tests.test_connect_notice import read_js
        js = read_js()
        self.assertTrue("Color file (LUT) for raw photos" in js)
        self.assertFalse("for photos with none" in js)


if __name__ == "__main__":
    unittest.main()
