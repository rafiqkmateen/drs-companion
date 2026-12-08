"""0.4.6: the GPU crash fixes (fake DRS only; no real DRS is touched).

1 photo pictures come from the JPEG stored inside each photo file, never
  from DRS; 2 the first empty clip-picture answer stops asking; 3 every
  clip-picture request is logged; 4 Refresh asks blank clips again;
5 Close DRS ends DRS when it does not exit (the force-end is stubbed here,
  never real); 6 a DRS window that answers gives "busy", not "not
  answering"; 7 a saved on/off setting for photo previews.
"""

import base64
import os
import struct
import tempfile
import unittest
from unittest import mock

from drs_companion.adapter import photos as photos_module
from drs_companion.adapter import worker as worker_module
from drs_companion.logic import dngpreview
from drs_companion.logic import settings as settings_logic
from drs_companion.testing import demo
from drs_companion.web import controller as controller_module
from tests.fake_world import make_adapter, make_world
from tests.test_left_alone_faults import WorldCase


def jpeg(sof=b"\xc0", size=300, fill=b"\x11"):
    """A fake JPEG: start marker, a frame header, padding, end marker."""
    head = b"\xff\xd8\xff" + sof + struct.pack(">HBHHB", 11, 8, 16, 16, 1)
    head += b"\x01\x11\x00"
    return head + fill * (size - len(head) - 2) + b"\xff\xd9"


def tiff(*, preview, raw=None, preview_style="tag"):
    """A little-endian TIFF: IFD0 -> SubIFD holding preview and raw."""
    blobs = []

    def entry(tag, typ, count, value):
        return struct.pack("<HHII", tag, typ, count, value)

    def ifd(entries, nxt=0):
        entries = sorted(entries)
        body = struct.pack("<H", len(entries)) + b"".join(entries)
        return body + struct.pack("<I", nxt)
    # layout: header(8) | IFD0 | SubIFD preview | SubIFD raw | data
    ifd0_at = 8
    ifd0_len = 2 + 12 + 4
    sub1_at = ifd0_at + ifd0_len + 8  # SubIFD offsets array (2 longs) first
    n1 = 3 if preview_style == "tag" else 5
    sub1_len = 2 + 12 * n1 + 4
    sub2_at = sub1_at + sub1_len
    sub2_len = 2 + 12 * 4 + 4
    data_at = sub2_at + sub2_len
    prev_at = data_at
    raw_at = data_at + len(preview)
    ifd0 = ifd([entry(330, 4, 2, ifd0_at + ifd0_len)])
    subs = struct.pack("<II", sub1_at, sub2_at)
    if preview_style == "tag":
        e1 = [entry(259, 3, 1, 7), entry(513, 4, 1, prev_at),
              entry(514, 4, 1, len(preview))]
    else:  # strips
        e1 = [entry(256, 4, 1, 960), entry(257, 4, 1, 540),
              entry(259, 3, 1, 7), entry(273, 4, 1, prev_at),
              entry(279, 4, 1, len(preview))]
    sub1 = ifd(e1)
    raw = raw or b""
    sub2 = ifd([entry(256, 4, 1, 12288), entry(259, 3, 1, 7),
                entry(273, 4, 1, raw_at), entry(279, 4, 1, len(raw))])
    return (b"II*\x00" + struct.pack("<I", ifd0_at) + ifd0 + subs + sub1 +
            sub2 + preview + raw)


class Temp(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)

    def write(self, name, data):
        path = os.path.join(self._dir.name, name)
        with open(path, "wb") as handle:
            handle.write(data)
        return path


class EmbeddedPreviewTests(Temp):
    def test_the_small_preview_is_chosen_not_the_lossless_raw(self):
        small = jpeg(b"\xc0", 3000)
        raw = jpeg(b"\xc3", 90000)  # lossless raw: bigger, cannot be shown
        path = self.write("a.dng", tiff(preview=small, raw=raw))
        self.assertEqual(dngpreview.embedded_preview(path), small)

    def test_a_preview_stored_as_a_strip_is_found(self):
        small = jpeg(b"\xc0", 2000)
        path = self.write("b.dng", tiff(preview=small, raw=jpeg(b"\xc3", 500),
                                        preview_style="strips"))
        self.assertEqual(dngpreview.embedded_preview(path), small)

    def test_a_preview_with_padding_after_its_end_marker_is_found(self):
        padded = jpeg(b"\xc0", 2000) + b"\x00" * 40  # as some cameras write
        path = self.write("p.dng", tiff(preview=padded))
        self.assertEqual(dngpreview.embedded_preview(path),
                         jpeg(b"\xc0", 2000))

    def test_no_preview_gives_none(self):
        path = self.write("c.dng", tiff(preview=b"junk", raw=jpeg(b"\xc3")))
        self.assertIsNone(dngpreview.embedded_preview(path))

    def test_bad_files_give_none_and_never_raise(self):
        good = tiff(preview=jpeg(), raw=b"")
        cases = [b"", b"II*\x00", b"MM\x00*\x00\x00\x00\x08", b"\x00" * 50,
                 good[:60], good[:len(good) // 2],
                 b"II*\x00" + struct.pack("<I", 8) + b"\xff" * 100]
        for index, data in enumerate(cases):
            path = self.write("bad%d.dng" % index, data)
            self.assertIsNone(dngpreview.embedded_preview(path))
        self.assertIsNone(dngpreview.embedded_preview(
            os.path.join(self._dir.name, "missing.dng")))

    def test_a_loop_of_directories_ends(self):
        # IFD0 whose next-IFD pointer points at itself.
        data = (b"II*\x00" + struct.pack("<I", 8) + struct.pack("<H", 0) +
                struct.pack("<I", 8))
        path = self.write("loop.dng", data)
        self.assertIsNone(dngpreview.embedded_preview(path))

    def test_too_big_a_preview_is_not_taken(self):
        big = jpeg(b"\xc0", 3000)
        path = self.write("d.dng", tiff(preview=big))
        self.assertIsNone(dngpreview.embedded_preview(path, max_bytes=1000))

    def test_a_small_plain_jpg_is_shown_as_it_is_a_big_one_is_not(self):
        small = self.write("s.jpg", jpeg(b"\xc0", 1500))
        self.assertEqual(dngpreview.embedded_preview(small),
                         jpeg(b"\xc0", 1500))
        big = self.write("b.jpg", jpeg(b"\xc0", 5000))
        self.assertIsNone(dngpreview.embedded_preview(big, max_bytes=4000))


class Item:
    def __init__(self, name, clip):
        self.name, self.clip = name, clip

    def GetName(self):
        return self.name

    def GetMediaPoolItem(self):
        return self.clip


class Clip:
    def __init__(self, uid, path):
        self.uid, self.path, self.calls = uid, path, []

    def GetUniqueId(self):
        return self.uid

    def GetClipProperty(self, key=None):
        self.calls.append(("GetClipProperty", key))
        return self.path if key == "File Path" else ""

    def ExportFrame(self, *args):
        raise AssertionError("photo pictures must never ask DRS")


class Folder:
    def __init__(self, clips):
        self.clips = clips

    def GetClipList(self):
        return list(self.clips)

    def GetSubFolderList(self):
        return []


class Pool:
    def __init__(self, clips):
        self.folder = Folder(clips)

    def GetCurrentFolder(self):
        return self.folder

    def GetRootFolder(self):
        return self.folder


class Album:
    def __init__(self, items):
        self.items = items

    def GetPhotoList(self):
        return list(self.items)


class Project:
    def __init__(self, clips):
        self.pool = Pool(clips)

    def GetUniqueId(self):
        return "proj-1"

    def GetMediaPool(self):
        return self.pool


class PhotoPictureTests(Temp):
    def work(self, names_and_data):
        clips, items = [], []
        for index, (name, data) in enumerate(names_and_data):
            path = self.write(name, data) if data is not None else \
                os.path.join(self._dir.name, "gone-" + name)
            clips.append(Clip("u%d" % index, path))
            items.append(Item(name, clips[-1]))
        project = Project(clips)
        work = photos_module.PhotoWork()
        work._remember(project, Album(items))
        return work, project, clips

    def test_pictures_come_from_the_files_and_drs_is_never_asked(self):
        small = jpeg(b"\xc0", 2000)
        work, project, clips = self.work([
            ("a.dng", tiff(preview=small, raw=jpeg(b"\xc3", 800))),
            ("b.dng", tiff(preview=small))])
        got = work.thumbnails(None, project)  # ExportFrame would raise
        self.assertEqual(set(got), {"p1", "p2"})
        self.assertEqual(base64.b64decode(got["p1"]), small)

    def test_a_photo_without_a_preview_or_a_file_has_no_picture(self):
        work, project, _ = self.work([
            ("a.dng", tiff(preview=jpeg(b"\xc0", 900))),
            ("b.dng", tiff(preview=b"x")), ("c.dng", None)])
        self.assertEqual(set(work.thumbnails(None, project)), {"p1"})

    def test_the_off_setting_gives_no_pictures_and_reads_no_file(self):
        work, project, clips = self.work([
            ("a.dng", tiff(preview=jpeg(b"\xc0", 900)))])
        work.previews_on = False
        self.assertEqual(work.thumbnails(None, project), {})
        self.assertEqual(clips[0].calls, [])

    def test_a_photo_already_pictured_is_not_read_again(self):
        work, project, clips = self.work([
            ("a.dng", tiff(preview=jpeg(b"\xc0", 900)))])
        work.thumbnails(None, project)
        clips[0].calls.clear()
        self.assertEqual(work.thumbnails(None, project), {})
        self.assertEqual(clips[0].calls, [])


class ClipPictureStopTests(unittest.TestCase):
    def setUp(self):
        self.resolve, self.project, self.clips = make_world()
        self.adapter, self.log = make_adapter(self.resolve)
        self.adapter.list_clips()
        self.uids = [c.GetUniqueId() for c in self.clips]
        self.log.clear()

    def calls(self):
        return [c for c in self.resolve.calls if c[1] == "ExportFrame"]

    def test_the_first_empty_answer_stops_the_turn(self):
        self.clips[0].export_picture = lambda frame, options: {
            "success": False, "error": "gpu"}
        got = self.adapter.clip_pictures_now(self.uids)
        self.assertEqual(got, {self.uids[0]: None})
        self.assertEqual(len(self.calls()), 1)  # the second clip not asked

    def test_every_request_is_logged_with_answer_time_and_sizes(self):
        self.adapter.clip_pictures_now(self.uids[:1], size=160)
        text = " ".join(self.log.texts())
        self.assertIn("SHOT_0041.MP4", text)
        self.assertIn("160 px", text)
        self.assertIn("KB", text)
        self.assertIn(" s", text)

    def test_an_empty_answer_is_logged_as_the_stop(self):
        self.clips[0].export_picture = lambda frame, options: {
            "success": False, "error": "gpu"}
        self.adapter.clip_pictures_now(self.uids)
        text = " ".join(self.log.texts())
        self.assertIn("no picture", text)
        self.assertIn("Refresh", text)


class Base(WorldCase):
    """A started controller on the practice DRS, idle turns quick."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(worker_module, "IDLE_SECONDS", 0.05)
        patcher.start()
        self.addCleanup(patcher.stop)

    def start(self):
        from drs_companion.__main__ import build_web
        c = build_web(self.places, demo=demo.build_resolve(),
                      start_worker=False, auto_watch=True)
        self.addCleanup(c.shutdown)
        c.first_start = False
        c.begin()
        self.assertTrue(c.wait_idle())
        return c


class ClipPictureControllerTests(Base):
    def test_an_empty_answer_stops_asking_until_refresh(self):
        c = self.start()
        c._pictures_came({c.facts[0].uid: None})
        c._want_pictures()
        self.assertEqual(c._pictures_wanted, ())
        self.assertTrue(c._pictures_stopped)

    def test_refresh_asks_blank_clips_again_and_resets_the_budget(self):
        c = self.start()
        c._pictures_came({c.facts[0].uid: None})
        c._pictures_spent = 999.0
        c.do_refresh()
        c.wait_idle()
        self.assertFalse(c._pictures_stopped)
        self.assertEqual(c._pictures_blank, set())
        self.assertEqual(c._pictures_spent, 0.0)
        c._want_pictures()
        self.assertIn(c.facts[0].uid, c._pictures_wanted)

    def test_refresh_keeps_the_pictures_already_made(self):
        c = self.start()
        uid = c.facts[0].uid
        c._pictures_came({uid: base64.b64encode(b"\x89PNGx").decode()})
        c._retry_pictures()
        self.assertIn(uid, c._clip_pictures)


class CloseDrsEndsDrsTests(unittest.TestCase):
    def make(self, still_running_until_ended):
        resolve, project, clips = make_world()
        adapter, _ = make_adapter(resolve)
        state = {"ended": 0, "running": True}
        adapter.resolve_process_running = lambda: state["running"]

        def force_end():
            state["ended"] += 1
            if still_running_until_ended:
                state["running"] = False
            return True, "ended"
        c = controller_module.WebController.__new__(
            controller_module.WebController)
        c.adapter, c.stopping = adapter, __import__("threading").Event()
        c._exit_done = __import__("queue").Queue()
        c._force_end = force_end
        return c, state

    def run_watch(self, c):
        with mock.patch.object(controller_module, "EXIT_WAIT_SECONDS", 0.2), \
                mock.patch.object(controller_module, "EXIT_POLL_SECONDS",
                                  0.02), \
                mock.patch.object(controller_module, "FORCE_WAIT_SECONDS",
                                  0.3):
            c._watch_exit()
            return c._exit_done.get(timeout=5)

    def test_a_drs_that_does_not_exit_is_force_ended(self):
        c, state = self.make(True)
        self.assertEqual(self.run_watch(c), "ended")
        self.assertEqual(state["ended"], 1)

    def test_a_drs_that_exits_by_itself_is_left_alone(self):
        c, state = self.make(True)
        state["running"] = False
        self.assertEqual(self.run_watch(c), "gone")
        self.assertEqual(state["ended"], 0)

    def test_a_force_end_that_does_not_work_says_late(self):
        c, state = self.make(False)
        self.assertEqual(self.run_watch(c), "late")
        self.assertEqual(state["ended"], 1)

    def test_no_force_end_is_wired_in_tests_by_default(self):
        from drs_companion.__main__ import build_web
        from tests.test_left_alone_faults import WorldCase

        class Case(WorldCase):
            def runTest(self):
                pass
        case = Case()
        case.setUp()
        c = build_web(case.places, demo=demo.build_resolve(),
                      start_worker=False)
        try:
            self.assertIsNone(c._force_end)
        finally:
            c.shutdown()
            case._tmp.__exit__(None, None, None)


class BusyMessageTests(Base):
    def hung(self, c, responding):
        c._window_probe = lambda: responding
        c._hung_call = lambda: True
        c._not_answering = False
        c._check_answering()
        return c.notice

    def test_a_window_that_answers_says_busy_without_the_error_box(self):
        c = self.start()
        text = self.hung(c, True)
        self.assertEqual(text, controller_module.BUSY_TEXT)
        self.assertIn("busy", text)
        self.assertNotIn("error box", text)
        self.assertNotIn("End DRS", text)

    def test_a_window_that_does_not_answer_keeps_the_old_words(self):
        c = self.start()
        self.assertEqual(self.hung(c, False),
                         controller_module.NOT_ANSWERING_TEXT)

    def test_an_unknown_window_state_keeps_the_old_words(self):
        c = self.start()
        self.assertEqual(self.hung(c, None),
                         controller_module.NOT_ANSWERING_TEXT)


class RegressionTests(Base):
    def test_a_lost_link_after_a_busy_card_is_marked_gone(self):
        c = self.start()
        c.status = controller_module.Status(
            False, resolve_running=True, message=controller_module.BUSY_TEXT)
        c._peek_seen(("lost",))
        self.assertEqual(c.notice, controller_module.LOST_TEXT)

    def test_the_page_script_has_no_syntax_error(self):
        import shutil
        import subprocess
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed")
        path = os.path.join(os.path.dirname(controller_module.__file__),
                            "static", "app.js")
        done = subprocess.run([node, "--check", path], capture_output=True,
                              text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_window_probe_matches_resolve_by_file_name(self):
        from drs_companion import rescue
        with open(rescue.__file__, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn('basename(buffer.value).lower() != "resolve.exe"', text)


class HelperBusyQuestionTests(unittest.TestCase):
    def ask(self, probe, do="drs_window"):
        import json
        import threading
        import urllib.request
        from drs_companion import rescue
        server = rescue.RescueServer("tok", 5555, lambda: (True, "x"),
                                     lambda: True, window_probe=probe,
                                     crash_probe=lambda: False)
        server.start()
        self.addCleanup(server.stop)
        request = urllib.request.Request(
            "http://127.0.0.1:%d/" % server.port, method="POST",
            data=json.dumps({"token": "tok", "do": do}).encode(),
            headers={"Origin": "http://127.0.0.1:5555",
                     "Content-Type": "text/plain"})
        try:
            with urllib.request.urlopen(request, timeout=5) as reply:
                return reply.status, json.loads(reply.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def test_a_window_that_answers_is_reported_busy_and_nothing_is_done(self):
        status, body = self.ask(lambda: True)
        self.assertEqual((status, body["busy"]), (200, True))

    def test_a_silent_or_unknown_window_is_not_busy(self):
        self.assertFalse(self.ask(lambda: False)[1]["busy"])
        self.assertFalse(self.ask(lambda: None)[1]["busy"])

    def test_a_probe_that_raises_is_not_busy(self):
        def boom():
            raise OSError("x")
        self.assertFalse(self.ask(boom)[1]["busy"])

    def test_the_question_still_needs_the_token(self):
        import json
        import urllib.request
        from drs_companion import rescue
        server = rescue.RescueServer("tok", 5555, lambda: (True, "x"),
                                     lambda: True,
                                     window_probe=lambda: True)
        server.start()
        self.addCleanup(server.stop)
        request = urllib.request.Request(
            "http://127.0.0.1:%d/" % server.port, method="POST",
            data=json.dumps({"token": "wrong", "do": "drs_window"}).encode(),
            headers={"Origin": "http://127.0.0.1:5555"})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=5)
        self.assertEqual(caught.exception.code, 403)


class PreviewSettingTests(Base):
    def test_default_is_on_and_a_bad_value_falls_back(self):
        self.assertTrue(settings_logic.Settings().photo_previews)
        got, warnings = settings_logic.Settings.from_dict(
            {"photo_previews": "maybe"})
        self.assertTrue(got.photo_previews)
        self.assertTrue(warnings)
        got, _ = settings_logic.Settings.from_dict({"photo_previews": False})
        self.assertFalse(got.photo_previews)

    def test_the_action_saves_and_the_page_state_shows_it(self):
        c = self.start()
        self.assertTrue(c._export()["photoPreviews"])
        c.do_set_photo_previews(False)
        self.assertFalse(c.settings.photo_previews)
        self.assertFalse(c._export()["photoPreviews"])
        self.assertFalse(c.photos.work.previews_on)
        reloaded, _ = settings_logic.load_settings(self.places.config_path)
        self.assertFalse(reloaded.photo_previews)


if __name__ == "__main__":
    unittest.main()
