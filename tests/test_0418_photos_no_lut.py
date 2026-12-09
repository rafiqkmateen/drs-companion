"""0.4.18 (Tier 3): photos never get a color file from the app.

No photo of any type (DNG, TIF, PNG, JPG) gets SetLUT or RefreshLUTList;
a photo that already carries a color file keeps it and is named (read
only). The photo color file setting, picker and refusals are gone; old
settings files that have ``photo_lut`` still load. Fake Resolve only.
"""

import inspect
import os
import unittest

from drs_companion.adapter.photos import PhotoWork
from drs_companion.adapter.resolve_adapter import ResolveAdapter
from drs_companion.logic import settings as st
from tests.fake_world import calls_named
from tests.test_photo_album_export import NOW, AlbumCase

ROOT = os.path.dirname(os.path.dirname(__file__))
APP_JS = os.path.join(ROOT, "drs_companion", "web", "static", "app.js")
TYPES = ["X:\\Mixed\\" + n for n in ("a.dng", "b.tif", "c.png", "d.jpg")]


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class NoPhotoLutTests(AlbumCase):
    def export(self, ids=("p1", "p2", "p3")):
        return self.adapter.export_photos(self.work, self.folder, list(ids))

    def test_no_photo_type_ever_gets_setlut_or_refresh(self):
        self.resolve.photo_sizes.update({os.path.basename(p): "100x80"
                                         for p in TYPES})
        work = PhotoWork(now=lambda: NOW)
        self.adapter.photo_job(work.import_photos, list(TYPES))
        self.resolve.calls.clear()
        run = self.adapter.export_photos(work, self.folder,
                                         ["p1", "p2", "p3", "p4"])
        self.assertEqual(len(run.photos), 4)
        self.assertEqual(calls_named(self.resolve, "Graph", "SetLUT"), [])
        self.assertEqual(calls_named(self.resolve, "Project",
                                     "RefreshLUTList"), [])

    def test_no_lut_needed_to_export_raw(self):
        run = self.export()
        self.assertEqual(len(run.photos), 3)
        self.assertEqual(calls_named(self.resolve, "Graph", "SetLUT"), [])
        self.assertTrue(any("Started the photo render" in t
                            for t in self.log.texts()))

    def test_photo_with_existing_lut_keeps_it_and_is_noted(self):
        self.project.RefreshLUTList()
        self.graph_of(1).SetLUT(1, "Other\\Warm look.cube")
        self.resolve.calls.clear()
        run = self.export()
        self.assertEqual(self.graph_of(1).GetLUT(1), "Other\\Warm look.cube")
        self.assertFalse(self.graph_of(0).GetLUT(1))
        notes = " ".join(run.notes)
        self.assertIn("SHOT_0023.DNG already had the color file", notes)
        self.assertIn("Warm look", notes)
        self.assertEqual(calls_named(self.resolve, "Graph", "SetLUT"), [])

    def test_note_read_fault_is_ignored(self):
        def broken(fake, nodeIndex):
            raise RuntimeError("no answer")
        self.resolve.failures["Graph.GetLUT"] = broken
        run = self.export()
        self.assertEqual(run.notes, [])
        self.assertEqual(len(run.photos), 3)

    def test_save_still_comes_before_the_album_render_settings(self):
        self.export()
        names = [c[1] for c in self.resolve.calls]
        self.assertLess(names.index("SaveProject"),
                        names.index("SetPhotoRenderSettings"))

    def test_export_photos_takes_no_lut(self):
        params = list(inspect.signature(
            ResolveAdapter.export_photos).parameters)
        self.assertNotIn("lut", params)
        self.assertFalse(hasattr(ResolveAdapter, "_photo_color_file"))


class NoCarryTextTests(unittest.TestCase):
    def test_no_carry_text_anywhere(self):
        for rel in ("drs_companion\\adapter\\resolve_adapter.py",
                    "drs_companion\\web\\photos.py",
                    "drs_companion\\web\\controller.py"):
            text = read(os.path.join(ROOT, rel))
            self.assertNotIn("now carry the color file", text, rel)
            self.assertNotIn("could not tell what file", text, rel)
            self.assertNotIn("No color file (LUT) is chosen for the photos",
                             text, rel)


class SettingsTests(unittest.TestCase):
    def test_old_settings_file_with_photo_lut_loads_and_drops_it(self):
        loaded, warnings = st.Settings.from_dict({
            "photo_lut": "Maker\\Maker Log to Rec.709 V1.cube",
            "lut": "Maker\\A.cube"})
        self.assertEqual(loaded.lut, "Maker\\A.cube")
        self.assertEqual(warnings, [])
        self.assertNotIn("photo_lut", loaded.to_dict())
        self.assertFalse(hasattr(loaded, "photo_lut"))


class PageTests(unittest.TestCase):
    def setUp(self):
        from drs_companion import startup
        from drs_companion.__main__ import build_web
        from tests.helpers import TempDir
        self._tmp = TempDir()
        root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.c = build_web(startup.Places.sandbox(root), demo=True,
                           start_worker=False)
        self.addCleanup(self.c.shutdown)
        self.addCleanup(self.c.wait_idle)
        self.c.first_start = False
        self.c.begin()
        self.assertTrue(self.c.wait_idle())

    def test_state_has_no_photoLut(self):
        self.assertNotIn("photoLut", self.c.state()["export"])
        ok, error = self.c.action("set_photo_lut", {"lut": "x"})
        self.assertFalse(ok)

    def test_photos_tab_text_says_no_color_file(self):
        page = read(APP_JS)
        self.assertNotIn("photoLut", page)
        self.assertNotIn("set_photo_lut", page)
        self.assertIn("No color file is put on any photo", page)
        readme = read(os.path.join(ROOT, "README.md"))
        self.assertIn("no color file", readme.lower())
        self.assertIn("DJI conversion", readme)


if __name__ == "__main__":
    unittest.main()
