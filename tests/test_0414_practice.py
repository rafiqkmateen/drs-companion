"""0.4.14: practice mode shows its photo pictures.

Since 0.4.6 a photo's picture is read from its file, and the practice
photos have no files, so every tile was blank. Practice mode now draws
them itself. The real reader is not replaced anywhere else.
"""

import unittest

from drs_companion.testing import demo
from tests import test_web_controller as web


class PracticePictureTests(unittest.TestCase):
    setUp = web.WebControllerTest.setUp
    act = web.WebControllerTest.act

    def test_practice_photos_have_pictures(self):
        self.assertTrue(demo.preload_photos(self.c, timeout=20))
        items = self.c.state()["photos"]["items"]
        self.assertEqual(len(items), len(demo.DEMO_PHOTOS))
        self.assertTrue(all(i["thumb"] for i in items), items)
        data = self.c.thumb(items[0]["thumb"].rsplit("/", 1)[-1])
        self.assertEqual(data[:4], b"\x89PNG")

    def test_pictures_differ(self):
        first, second = demo.DEMO_PHOTOS[:2]
        self.assertNotEqual(demo.photo_picture(first),
                            demo.photo_picture(second))


if __name__ == "__main__":
    unittest.main()
