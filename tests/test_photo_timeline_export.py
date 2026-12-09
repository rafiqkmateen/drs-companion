"""The old timeline photo route is gone.

Photo export works only the album way (tests\\test_photo_album_export.py).
The timeline way (one new timeline and render job per photo with the
"Sample Still" preset) failed on Resolve 21.2.0.6 and was
never used by the screens; it was removed with what only it used. Its
tests of shared behaviour were moved to the album export tests.
"""

import datetime
import unittest

from drs_companion.adapter import photos as photo_adapter
from drs_companion.adapter import resolve_adapter
from drs_companion.adapter.photos import PhotoRefused, PhotoWork
from drs_companion.logic import luts, naming
from tests.fake_world import make_adapter, make_world

NOW = datetime.datetime(2026, 11, 29, 20, 30, 15)


class OldRouteGoneTests(unittest.TestCase):
    def test_route_and_its_helpers_are_gone(self):
        adapter = resolve_adapter.ResolveAdapter
        for name in ("export_photo_timelines", "_queue_photo",
                     "_set_photo_size", "_queue_photo_job", "_put_back",
                     "_photo_cleanup"):
            self.assertFalse(hasattr(adapter, name), name)
        self.assertFalse(hasattr(resolve_adapter, "PhotoExportRun"))
        self.assertFalse(hasattr(luts, "PHOTO_RENDER_KIND"))
        self.assertNotIn("photo_export", naming.TIMELINE_LABELS)

    def test_what_others_use_stays(self):
        adapter = resolve_adapter.ResolveAdapter
        for name in ("export_photos", "photo_export_progress",
                     "after_photo_export", "export_photo", "_photo_job"):
            self.assertTrue(hasattr(adapter, name), name)
        self.assertTrue(hasattr(resolve_adapter, "PhotoAlbumRun"))
        self.assertFalse(hasattr(luts, "PHOTO_RENDER_PRESET"))

    def test_export_needs_the_ticked_photos(self):
        resolve, project, _ = make_world()
        resolve.import_any_photo = True
        adapter, _ = make_adapter(resolve)
        work = PhotoWork(now=lambda: NOW)
        adapter.photo_job(work.import_photos, ["X:\\Photos\\SHOT_0004.DNG"])
        with self.assertRaises(PhotoRefused) as caught:
            work.export_items(resolve, project, None)
        self.assertIn("Select", str(caught.exception))
        self.assertFalse(hasattr(work, "_project_id"))
        with open(photo_adapter.__file__, encoding="utf-8") as handle:
            self.assertNotIn("export_photo_timelines", handle.read())

    def test_progress_of_an_unknown_run_is_refused(self):
        resolve, _project, _ = make_world()
        adapter, _ = make_adapter(resolve)
        with self.assertRaises(resolve_adapter.AdapterError):
            adapter.photo_export_progress(object())


if __name__ == "__main__":
    unittest.main()
