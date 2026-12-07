"""Plain messages: no raw Python error text on screen; "1 photo".

The raw error still goes to DRS_Companion.log (stderr), so a fault can be
looked into.
"""

import contextlib
import io
import unittest

from drs_companion import startup
from drs_companion.__main__ import build_web
from drs_companion.adapter.resolve_adapter import AdapterError
from drs_companion.logic.messages import count
from drs_companion.testing import demo
from drs_companion.web.photos import PhotoSession
from tests.fake_world import make_adapter, make_world
from tests.helpers import TempDir


class CountTests(unittest.TestCase):
    def test_one_and_many(self):
        self.assertEqual(count(1, "photo"), "1 photo")
        self.assertEqual(count(0, "photo"), "0 photos")
        self.assertEqual(count(2, "selected photo"), "2 selected photos")


class Run:
    def __init__(self, n):
        self.photos = [("A", "A.png", None)] * n
        self.album = "Album"


class PhotoNoteTests(unittest.TestCase):
    def test_one_photo_notes(self):
        session = PhotoSession()
        session._work.album_name = "Album"
        session.add([{"id": "p1", "name": "A.JPG"}])
        self.assertIn("with 1 photo.", session.note)
        self.assertIn("export of 1 selected photo to",
                      PhotoSession._export_note(Run(1), "C:\\out"))
        self.assertIn("export of 2 selected photos to",
                      PhotoSession._export_note(Run(2), "C:\\out"))

    def test_a_raw_error_is_not_shown(self):
        session = PhotoSession(submit=lambda *a: (_ for _ in ()).throw(
            KeyError("internal key")))
        session.items = [{"id": "p1", "name": "A", "ticked": True,
                          "thumb": "", "camera": ""}]
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            ok, text = session.handle("photo_album_only", {})
        self.assertFalse(ok)
        self.assertNotIn("internal key", text)
        self.assertIn("DRS_Companion.log", text)
        self.assertIn("internal key", stderr.getvalue())


class AdapterTests(unittest.TestCase):
    def test_lost_message_has_no_raw_text_but_the_log_does(self):
        resolve, _, _ = make_world()
        adapter, log = make_adapter(resolve)

        def gone(item, **kwargs):
            resolve.failures["Resolve.GetProjectManager"] = None
            raise RuntimeError("pipe closed")
        resolve.failures["MediaPoolItem.GetClipProperty"] = gone
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            with self.assertRaises(AdapterError) as caught:
                adapter.list_clips()
        self.assertEqual(str(caught.exception),
                         "DaVinci Resolve stopped answering. If DRS has "
                         "closed, press Launch DRS; if it is still open, "
                         "press Refresh.")
        self.assertFalse(any("pipe closed" in t for t in log.texts()))
        self.assertIn("pipe closed", stderr.getvalue())


class ControllerTests(unittest.TestCase):
    def test_screen_error_is_plain(self):
        with TempDir() as root:
            c = build_web(startup.Places.sandbox(root),
                          demo=demo.build_resolve(), start_worker=False)
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                c._show_error(TypeError("'NoneType' object is not callable"))
            self.assertNotIn("NoneType", c.notice)
            self.assertIn("The app hit an error", c.notice)
            self.assertIn("NoneType", stderr.getvalue())
            c.shutdown()


if __name__ == "__main__":
    unittest.main()
