"""Counts, still photos and pictures on the screen side (fake DRS only).

Videos and photos are counted apart. The still photo's Done bar
names the files, with or without a render. Cut pictures are asked at
480 px and large views are never cropped.
"""

import os
import unittest

from drs_companion.web import controller as wc
from tests.helpers import choose_demo
from tests.test_connect_notice import WebCase, page_has


class CountTests(WebCase):
    def test_videos_and_photos_are_counted_apart(self):
        state = self.c.state()
        self.assertEqual(state["videoCount"], self.c.status.video_count)
        self.assertEqual(state["photoCount"], self.c.status.photo_count)
        self.assertGreater(state["videoCount"], 0)
        self.assertGreater(state["photoCount"], 0)
        page_has(self, "n('videoCount', 'video') + ' · ' + "
                 "n('photoCount', 'photo')")


class StillPhotoResultTests(WebCase):
    def setUp(self):
        super().setUp()
        self.export = os.path.join(self.root, "Exports")
        os.makedirs(self.export)
        self.c.settings.export_folder = self.export
        choose_demo(self.c)

    def test_saved_photo_without_render_gets_a_done_bar(self):
        self.assertEqual(self.act("export_photo"), (True, None))
        self.assertTrue(self.c.wait_idle(20))
        result = self.c.state()["result"]
        self.assertEqual(result["kind"], "done")
        self.assertIn("Saved the photo Photo ", result["text"])
        self.assertIn(".png", result["text"])
        self.assertNotIn("timeline", result["text"].lower())

    def test_rendered_photo_names_both_files(self):
        self.act("set_talk", alsoRender=True)
        self.assertEqual(self.act("export_photo"), (True, None))
        for _ in range(10):
            self.c.wait_idle(20)
            if self.c.state()["result"]:
                break
        result = self.c.state()["result"]
        self.assertIsNotNone(result)
        self.assertEqual(result["kind"], "done", result)
        self.assertIn("Saved the photo", result["text"])
        self.assertIn("Rendered", result["text"])
        self.assertNotIn("New timeline: photo", result["text"])
        self.assertTrue(result["path"].endswith("Pictures"))


class SharperPictureTests(unittest.TestCase):
    def test_cut_pictures_are_asked_at_480(self):
        self.assertEqual(wc.CUT_PICTURE_WIDTH, 480)

    def test_large_views_are_not_cropped(self):
        page_has(self, ".frame .layer img,.pic img{object-fit:contain}",
                 "app.css")
        page_has(self, ".ph img,.frame .layer img{width:100%;height:100%",
                 "app.css")


if __name__ == "__main__":
    unittest.main()
