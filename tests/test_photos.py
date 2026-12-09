"""Photos: own album, ticks, thumbnails and export; no photo editing."""

import datetime
import os
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

from drs_companion.adapter.photos import PhotoWork, PhotoRefused
from drs_companion.adapter.resolve_adapter import ResolveAdapter
from drs_companion.web.photos import PhotoSession

NOW = datetime.datetime(2026, 11, 29, 11, 50, 7)
REMOVED_ACTIONS = ("photo_set", "photo_apply_to_ticked", "photo_reset")


class FakePhoto:
    """Stands for both the Media Pool photo and its album item."""

    def __init__(self, name, path=None):
        self.name = name
        self.path = path or "C:\\p\\" + name
        self.calls = []

    def GetName(self):
        return self.name

    def GetMediaPoolItem(self):
        return self

    def __getattr__(self, name):
        # Any other Resolve call (an edit) is recorded and refused.
        if name[:1].isupper():
            def call(*args):
                self.calls.append(name)
                return False
            return call
        raise AttributeError(name)


class FakeAlbum:
    def __init__(self, name, photos):
        self.name, self.photos = name, photos

    def GetName(self):
        return self.name

    def GetPhotoList(self):
        return list(self.photos)


class FakePool:
    def __init__(self, project):
        self.project = project

    def ImportMedia(self, infos):
        # Resolve 21.2.0.6: plain paths import; the dict form returns
        # nothing.
        if any(not isinstance(p, str) for p in infos):
            return []
        return [FakePhoto(os.path.basename(p), path=p) for p in infos]

    def CreatePhotoAlbumFromPhotos(self, name, clips):
        album = FakeAlbum(name, clips)
        self.project.albums.append(album)
        return album


class FakeProject:
    def __init__(self):
        self.albums = [FakeAlbum("Holiday", [FakePhoto("old.dng")])]
        self.pool = FakePool(self)
        self.uid = "project-1"

    def GetUniqueId(self):
        return self.uid

    def GetMediaPool(self):
        return self.pool

    def GetPhotoAlbumCount(self):
        return len(self.albums)

    def GetPhotoAlbumByIndex(self, index):
        return self.albums[index - 1]


class PhotoWorld(unittest.TestCase):
    def setUp(self):
        self.project = FakeProject()
        self.work = PhotoWork(now=lambda: NOW)
        self.threads = set()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.addCleanup(self.pool.shutdown)

        def submit(job, fn, *args):
            self.assertEqual(job, "photo_job")

            def run():
                self.threads.add(threading.get_ident())
                return fn(None, self.project, *args)
            return self.pool.submit(run)

        self.session = PhotoSession(submit=submit, work=self.work)
        ok, error = self.session.handle(
            "photo_import", {"paths": ["C:\\p\\a.dng", "C:\\p\\b.dng",
                                       "C:\\p\\c.dng", "C:\\p\\note.txt"]})
        self.assertTrue(ok, error)
        self.photos = self.project.albums[-1].photos

    def test_import_makes_new_album_and_leaves_others_alone(self):
        self.assertEqual(len(self.project.albums), 2)
        self.assertEqual(self.work.album_name,
                         "DRS Companion photos 2026-11-29 1150")
        self.assertEqual(self.project.albums[0].photos[0].calls, [])
        state = self.session.state()
        self.assertEqual([i["name"] for i in state["items"]],
                         ["a.dng", "b.dng", "c.dng"])
        self.assertEqual(len(self.threads), 1)
        self.assertNotIn(threading.get_ident(), self.threads)

    def test_ticks(self):
        self.session.handle("photo_tick_all", {})
        self.session.handle("photo_invert", {})
        self.assertFalse(any(i["ticked"]
                             for i in self.session.state()["items"]))
        self.session.handle("photo_tick", {"id": "p2", "ticked": True})
        self.assertEqual([i["ticked"] for i in self.session.state()["items"]],
                         [False, True, False])

    def test_edit_actions_are_gone(self):
        for name in REMOVED_ACTIONS:
            ok, error = self.session.handle(name, {"key": "shape",
                                                   "value": "4:5"})
            self.assertFalse(ok, name)
            self.assertIn("Unknown photo action", error)
        for photo in self.photos:  # only the picture and the id were read
            self.assertEqual(set(photo.calls) - {"ExportFrame",
                                                 "GetUniqueId"}, set())
        state = self.session.state()
        for key in ("shape", "look", "lut", "luts", "brightness", "color",
                    "autoColor", "straighten", "turn", "flip"):
            self.assertNotIn(key, state)
        for item in state["items"]:
            self.assertNotIn("edited", item)
            self.assertNotIn("grade", item)

    def test_export_note_stays_true_after_the_export_ends(self):
        # Real window: the note still said "Exporting 2 ticked
        # photos" beside the Done bar; it stays on screen after the end.
        class Run:
            photos = ["p0", "p1"]
            album = "DRS Companion export X"
        note = PhotoSession._export_note(Run, "C:\\out")
        self.assertFalse(note.startswith("Exporting"))
        self.assertIn("Started the export of 2 selected photos to C:\\out",
                      note)

    def test_photo_work_has_no_edit_steps(self):
        for name in ("edit", "apply_to", "reset", "list_luts",
                     "read_values"):
            self.assertFalse(hasattr(self.work, name), name)


class PageTests(unittest.TestCase):
    """Source checks of the Photos page (there is no browser harness)."""

    @staticmethod
    def read(name):
        path = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "drs_companion", "web", "static",
            name)
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def test_export_label_is_honest_and_note_always_shown(self):
        js = self.read("app.js")
        self.assertNotIn("whole album", js)  # only ticked photos export
        self.assertIn("'Export selected photos (' + nT", js)
        # The still-photo box names no preset; the person picks one.
        self.assertIn("'Also render with this render preset'", js)
        # Right after an import nothing is ticked yet: show all photos.
        self.assertIn("photo: { filter: 'all' }", js)
        self.assertIn("P.note ?", js)
        self.assertNotIn("'Edit and export '", js)

    def test_no_photo_edit_controls_left(self):
        js = self.read("app.js")
        for gone in ("photo_set", "photo_apply_to_ticked", "photo_reset",
                     "Edit this photo", "Straighten", "Reset edits",
                     "Color strength", "white balance", "Show original"):
            self.assertNotIn(gone, js)


class PhotoWiringTests(unittest.TestCase):
    def test_photo_job_is_a_worker_job(self):
        self.assertTrue(ResolveAdapter.photo_job.is_resolve_job)

    def test_session_without_resolve_says_so(self):
        session = PhotoSession()
        self.assertFalse(session.state()["available"])
        ok, error = session.handle("photo_import", {"paths": ["a.dng"]})
        self.assertFalse(ok)
        self.assertEqual(session.handle("bogus", {})[0], False)

    def test_refused_is_an_adapter_error(self):
        from drs_companion.adapter.resolve_adapter import AdapterError
        self.assertTrue(issubclass(PhotoRefused, AdapterError))


if __name__ == "__main__":
    unittest.main()
