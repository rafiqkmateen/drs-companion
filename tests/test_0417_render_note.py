"""0.4.17, item 19: a render note, so a new Companion can say how it ended.

When a render starts, a small note (project id and name, kind, every job
id and output file) is saved beside the settings file; it goes once the
result has been shown. A new Companion that finds one asks DRS for the
jobs' state (read only) and looks for the files, then says: finished;
failed or stopped; still rendering (the note stays); or cannot tell, check
the file. "Finished" only when DRS says Complete and every file is there.
Nothing is deleted or restarted. All on the fake DRS.
"""

import json
import os
import unittest
from unittest import mock

from drs_companion import startup
from drs_companion.__main__ import build_web
from drs_companion.adapter import resolve_adapter as ra
from drs_companion.adapter.resolve_adapter import AdapterError
from drs_companion.logic import render_note as rn
from drs_companion.testing import demo
from drs_companion.web import controller as wc
from tests.fake_world import calls_named
from tests.helpers import TempDir
from tests.test_adapter_build import BuildCase
from tests.test_photo_album_export import AlbumCase
from tests.test_still_render_back import BackCase

NOTE = {"project_id": "p-1", "project": "Trip", "kind": "video",
        "jobs": ["j1"], "files": ["X:\\out\\Trip.mp4"]}


class NoteFileTests(unittest.TestCase):
    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)

    def test_written_whole_and_read_back(self):
        self.assertTrue(rn.write_note(self.root, NOTE))
        self.assertEqual(os.listdir(self.root), [rn.NOTE_NAME])
        self.assertEqual(rn.read_note(self.root), NOTE)

    def test_removed(self):
        rn.write_note(self.root, NOTE)
        rn.remove_note(self.root)
        self.assertEqual(os.listdir(self.root), [])
        rn.remove_note(self.root)  # none there: nothing raised

    def test_missing_garbled_or_wrong_notes_read_as_none(self):
        self.assertIsNone(rn.read_note(self.root))
        bad = ["not json", json.dumps([1]),
               json.dumps(dict(NOTE, jobs="j1")),
               json.dumps(dict(NOTE, jobs=[])),
               json.dumps(dict(NOTE, jobs=[1])),
               json.dumps(dict(NOTE, files=[None])),
               json.dumps(dict(NOTE, project_id=5)),
               json.dumps(dict(NOTE, kind="audio"))]
        for text in bad:
            with self.subTest(text=text):
                with open(os.path.join(self.root, rn.NOTE_NAME), "w",
                          encoding="utf-8") as handle:
                    handle.write(text)
                self.assertIsNone(rn.read_note(self.root))

    def test_a_write_that_fails_raises_nothing(self):
        self.assertFalse(rn.write_note(os.path.join(self.root, "no", "such"),
                                       NOTE))

    def test_the_words(self):
        for answer, wanted in ((rn.FINISHED, "finished"),
                               (rn.FAILED, "failed or was stopped"),
                               (rn.RENDERING, "still rendering"),
                               (rn.UNKNOWN, "check the file")):
            with self.subTest(answer=answer):
                text = rn.words(answer, NOTE)
                self.assertIn(wanted, text)
                self.assertIn("Trip.mp4", text)
                self.assertIn("Trip", text)


class JudgeTests(unittest.TestCase):
    def judge(self, states, there):
        return ra.judge_render_note(states, there)

    def test_finished_only_when_complete_and_every_file_is_there(self):
        self.assertEqual(self.judge(["Complete"], [True]), rn.FINISHED)
        self.assertEqual(self.judge(["Complete", "Complete"], [True, True]),
                         rn.FINISHED)
        self.assertEqual(self.judge(["Complete"], [False]), rn.UNKNOWN)
        self.assertEqual(self.judge(["Complete"], [True, False]),
                         rn.UNKNOWN)
        self.assertEqual(self.judge(["Complete"], []), rn.UNKNOWN)

    def test_failed_or_stopped(self):
        for state in ra.FAILED_STATES:
            self.assertEqual(self.judge([state], [True]), rn.FAILED, state)
        self.assertEqual(self.judge(["Complete", "Failed"], [True]),
                         rn.FAILED)

    def test_still_rendering(self):
        self.assertEqual(self.judge(["Rendering"], [False]), rn.RENDERING)
        self.assertEqual(self.judge(["Complete", "Rendering"], [True]),
                         rn.RENDERING)

    def test_empty_or_unknown_state_cannot_tell(self):
        for states in ([""], ["Ready"], ["Unknown"], [None], [],
                       ["Failed", ""], ["Ready for background render"]):
            with self.subTest(states=states):
                self.assertEqual(self.judge(states, [True]), rn.UNKNOWN)


# ----- the adapter saves the note when a render starts ---------------------

class VideoNoteTests(BuildCase):
    def test_a_started_render_saves_the_note(self):
        notes = []
        self.adapter.note_render = notes.append
        with TempDir() as out:
            result = self.adapter.build(self.three_cuts(), self.options(
                render=True, preset="Sample Video", output_folder=out))
            job = [j for j in self.project.GetRenderJobList()
                   if j["JobId"] == result.job_id][0]
            self.assertEqual(notes, [{
                "project_id": str(self.project.GetUniqueId()),
                "project": self.project.GetName(), "kind": "video",
                "jobs": [result.job_id],
                "files": [os.path.join(out, job["OutputFilename"])]}])

    def test_no_render_no_note(self):
        notes = []
        self.adapter.note_render = notes.append
        self.adapter.build(self.three_cuts(), self.options())
        self.assertEqual(notes, [])

    def test_a_note_that_cannot_be_saved_never_stops_the_render(self):
        def broken(note):
            raise OSError("disk full")
        self.adapter.note_render = broken
        with TempDir() as out:
            result = self.adapter.build(self.three_cuts(), self.options(
                render=True, preset="Sample Video", output_folder=out))
        self.assertTrue(result.job_id)
        self.assertEqual(self.resolve.started_jobs, [[result.job_id]])


class StillNoteTests(BackCase):
    def test_the_still_render_saves_the_note(self):
        notes = []
        self.adapter.note_render = notes.append
        result = self.export()
        self.assertTrue(result.job_id)
        self.assertEqual(len(notes), 1)
        self.assertEqual((notes[0]["kind"], notes[0]["jobs"],
                          notes[0]["files"]),
                         ("still", [result.job_id], [result.render_file]))


class PhotoNoteTests(AlbumCase):
    def test_the_album_export_saves_every_job_and_file(self):
        notes = []
        self.adapter.note_render = notes.append
        run = self.export()
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["kind"], "photo")
        self.assertEqual(notes[0]["jobs"], list(run.jobs))
        self.assertEqual(notes[0]["files"],
                         [os.path.join(self.folder, output)
                          for _, output, _ in run.photos])


# ----- the adapter's read-only check --------------------------------------

class CheckTests(BuildCase):
    def setUp(self):
        super().setUp()
        self.there = set()
        self.adapter._exists = lambda path: path in self.there
        self.note = dict(NOTE, project_id=str(self.project.GetUniqueId()),
                         project=self.project.GetName())

    def status(self, state):
        self.resolve.failures["Project.GetRenderJobStatus"] = \
            {"JobStatus": state} if state is not None else {}

    def asked(self):
        return calls_named(self.resolve, "Project", "GetRenderJobStatus")

    def test_finished(self):
        self.status("Complete")
        self.there.add(NOTE["files"][0])
        self.assertEqual(self.adapter.check_render_note(self.note),
                         rn.FINISHED)

    def test_complete_but_no_file_cannot_tell(self):
        self.status("Complete")
        self.assertEqual(self.adapter.check_render_note(self.note),
                         rn.UNKNOWN)

    def test_an_empty_status_cannot_tell(self):
        # A job already removed, or one from another project, reads empty.
        self.status(None)
        self.there.add(NOTE["files"][0])
        self.assertEqual(self.adapter.check_render_note(self.note),
                         rn.UNKNOWN)

    def test_another_project_open_asks_nothing(self):
        self.status("Complete")
        note = dict(self.note, project_id="someone-else")
        self.assertEqual(self.adapter.check_render_note(note), rn.UNKNOWN)
        self.assertEqual(self.asked(), [])

    def test_a_photo_album_current_asks_nothing(self):
        # A render call with an album current crashed DRS once.
        self.status("Complete")
        self.project.current_album = object()
        self.assertEqual(self.adapter.check_render_note(self.note),
                         rn.UNKNOWN)
        self.assertEqual(self.asked(), [])

    def test_rendering_with_a_render_copy_running(self):
        self.status("Rendering")
        self.adapter.render_copy_running = lambda: True
        self.assertEqual(self.adapter.check_render_note(self.note),
                         rn.RENDERING)

    def test_rendering_with_no_render_copy_cannot_tell(self):
        # Real DRS (2026-12-09): after a render copy was ended mid-render,
        # the next DRS still said "Rendering 3 %" with no copy running.
        self.status("Rendering")
        for running in (lambda: False, lambda: None, None):
            with self.subTest(running=running):
                self.adapter.render_copy_running = running
                self.assertEqual(self.adapter.check_render_note(self.note),
                                 rn.UNKNOWN)

    def test_a_copy_check_that_fails_cannot_tell(self):
        def broken():
            raise OSError("no list")
        self.status("Rendering")
        self.adapter.render_copy_running = broken
        self.assertEqual(self.adapter.check_render_note(self.note),
                         rn.UNKNOWN)

    def test_it_only_reads(self):
        self.status("Failed")
        self.assertEqual(self.adapter.check_render_note(self.note),
                         rn.FAILED)
        for method in ("DeleteRenderJob", "StartRendering", "AddRenderJob",
                       "StopRendering", "DeleteAllRenderJobs"):
            self.assertEqual(calls_named(self.resolve, "Project", method),
                             [], method)


# ----- the controller -------------------------------------------------------

class ControllerCase(unittest.TestCase):
    answer = rn.FINISHED

    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.places = startup.Places.sandbox(self.root)
        self.folder = os.path.dirname(self.places.config_path)
        os.makedirs(self.folder, exist_ok=True)
        self.prepare()
        self.c = build_web(self.places, demo=demo.build_resolve(),
                           start_worker=False)
        self.addCleanup(self.c.shutdown)
        self.addCleanup(self.c.wait_idle)
        self.checked = []

        def check(note):
            self.checked.append(note)
            return self.answer
        self.c.adapter.check_render_note = check
        self.c.first_start = False
        self.c.begin()
        self.assertTrue(self.c.wait_idle())
        self.c.pump()

    def prepare(self):
        """Before Companion starts."""

    def texts(self):
        return [line["text"] for line in self.c.state()["log"]]


class WiringTests(ControllerCase):
    def test_the_adapter_saves_beside_the_settings(self):
        self.c.adapter.note_render(NOTE)
        self.assertEqual(rn.read_note(self.folder), NOTE)

    def test_the_adapter_asks_for_a_running_render_copy(self):
        from drs_companion.adapter import connection
        self.assertFalse(self.c.adapter.render_copy_running())  # not wired
        for found, wanted in (([connection.Copy(7, None, "writing")], True),
                              ([], False)):
            self.c._look_copies = lambda: connection.Look(found, [], True)
            self.assertIs(self.c.adapter.render_copy_running(), wanted)
        self.c._look_copies = lambda: None
        self.assertFalse(self.c.adapter.render_copy_running())

    def test_no_note_no_check(self):
        self.assertEqual(self.checked, [])

    def test_the_note_goes_once_the_result_is_shown(self):
        rn.write_note(self.folder, NOTE)
        with self.c.lock:
            self.c.render_percent = 0
            self.c._poll_render("no-such-job", "T")  # the fake: stopped
        self.c.wait_idle()
        self.c.pump()
        self.assertEqual(self.c.state()["result"]["title"], "Render stopped")
        self.assertIsNone(rn.read_note(self.folder))

    def test_the_note_goes_after_render_unknown_too(self):
        rn.write_note(self.folder, NOTE)

        def broken(job):
            raise AdapterError("no answer")
        self.c.adapter.render_progress = broken
        with self.c.lock:
            self.c.render_percent = 0
            self.c._poll_render("j1", "T")
        self.c.wait_idle()
        self.c.pump()
        self.assertEqual(self.c.state()["result"]["title"], "Render unknown")
        self.assertIsNone(rn.read_note(self.folder))


class FoundNoteTests(ControllerCase):
    def prepare(self):
        rn.write_note(self.folder, NOTE)

    def test_a_new_companion_checks_and_says_it_once(self):
        self.assertEqual(self.checked, [NOTE])
        self.assertIn(rn.words(rn.FINISHED, NOTE), self.texts())
        self.assertIsNone(rn.read_note(self.folder))
        self.c.action("refresh", {})
        self.c.wait_idle()
        self.c.pump()
        self.assertEqual(len(self.checked), 1)


class CheckBeforeRestoreTests(ControllerCase):
    def test_the_note_is_checked_before_the_photos_are_restored(self):
        # Audit finding 5: restoring the photos can make an album current,
        # and the check then could only say "cannot tell".
        order = []
        c = self.c
        c._note_looked = False
        with mock.patch.object(c, "_project_changed",
                               lambda status, was=True: True), \
                mock.patch.object(c, "_restore_photos",
                                  lambda: order.append("restore")), \
                mock.patch.object(c, "_look_at_render_note",
                                  lambda: order.append("note")), \
                mock.patch.object(c, "run_job", lambda *a, **k: None):
            with c.lock:
                c._connected(c.status)
        self.assertEqual(order, ["note", "restore"])


class StillRenderingTests(ControllerCase):
    answer = rn.RENDERING

    def prepare(self):
        rn.write_note(self.folder, NOTE)

    def test_still_rendering_keeps_the_note(self):
        self.assertIn(rn.words(rn.RENDERING, NOTE), self.texts())
        self.assertEqual(rn.read_note(self.folder), NOTE)


class CannotTellTests(ControllerCase):
    answer = rn.UNKNOWN

    def prepare(self):
        rn.write_note(self.folder, NOTE)

    def test_cannot_tell_is_said_once_and_the_note_goes(self):
        self.assertIn(rn.words(rn.UNKNOWN, NOTE), self.texts())
        self.assertIsNone(rn.read_note(self.folder))


class CheckFailsTests(ControllerCase):
    def prepare(self):
        rn.write_note(self.folder, NOTE)

    def setUp(self):
        self.answer = None
        super().setUp()

    def test_a_check_that_fails_says_cannot_tell(self):
        # check_render_note answered None (not one of the four): said as
        # "cannot tell".
        self.assertIn(rn.words(rn.UNKNOWN, NOTE), self.texts())


if __name__ == "__main__":
    unittest.main()
