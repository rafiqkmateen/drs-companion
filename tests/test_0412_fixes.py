"""0.4.12: four faults fixed and the version moved on.

R3: a new start finds the one-copy lock held by a Companion stalled by a
DRS call that hangs. It asks that copy's helper whether Companion has gone
silent; only then it asks the person, and on yes the helper closes that copy
and the new start goes on. A copy that answers is never closed. The real
helper is only ever aimed at stand-ins these tests start; no test takes the
real one-copy lock or shows a real box.

R1: Delete and Open check each project's creation date from DRS against the
date listed, so a same-named project in another folder is never acted on.
R2: deleting a project forgets only the notes recorded for that project
(same folder, name and creation date).
R4: photos with the same file name but different endings, exported
together, each give their own file; none replaces another or a file there.
R5: the version is 0.4.12.
"""

import json
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

from drs_companion import __main__ as entry
from drs_companion import rescue, startup
from drs_companion.adapter.photos import PhotoWork
from drs_companion.adapter.resolve_adapter import AdapterError
from drs_companion.logic.settings import (Settings, load_settings,
                                          save_settings)
from drs_companion.testing import fake_resolve as fk
from drs_companion.web import controller as wc
from tests.fake_world import calls_named, make_adapter, make_world
from tests.helpers import PROJECT_DIR, TempDir, write_file
from tests.test_photo_album_export import NOW, STAMP, AlbumCase
from tests.test_044_rescue import (ORIGIN, TOKEN, WINDOWS, Clock,
                                   ProcessCase, post, read_line, wait_for)
from tests.test_045_projects import AdapterCase as ProjectsCase
from tests.test_045_projects import ControllerCase, change_calls


# ----- R3: the helper answers "is Companion silent?" ----------------------

class SilentQuestionTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.done = []
        self.server = rescue.RescueServer(
            TOKEN, 5555, end_drs=lambda: self.done.append("end"),
            close_companion=lambda: self.done.append("close"),
            silent=25, clock=self.clock, handler_timeout=2)
        self.server.start()
        self.addCleanup(self.server.stop)

    def ask(self, token=TOKEN, origin=ORIGIN):
        status, _, body = post(self.server.port,
                               {"token": token, "do": "silent"},
                               origin=origin)
        try:
            return status, json.loads(body)
        except ValueError:
            return status, None

    def test_not_silent_while_companion_beats(self):
        status, reply = self.ask()
        self.assertEqual(status, 200)
        self.assertEqual((reply["ok"], reply["silent"]), (True, False))
        self.assertEqual(self.done, [])

    def test_silent_after_the_quiet_time_and_nothing_is_done(self):
        self.clock.now += 26
        status, reply = self.ask()
        self.assertEqual((status, reply["silent"]), (200, True))
        self.assertEqual(self.done, [])

    def test_a_wrong_token_or_origin_is_refused(self):
        self.clock.now += 26
        self.assertEqual(self.ask(token="x" * 32)[0], 403)
        self.assertEqual(self.ask(origin="http://127.0.0.1:1")[0], 403)
        self.assertEqual(self.done, [])


# ----- R3: the helper's record, so a new start can find it ----------------

def read_record(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


@unittest.skipUnless(WINDOWS, "Windows processes")
class RecordTests(ProcessCase):
    def helper_with_record(self, pid, silent, record):
        proc = self.spawn([sys.executable, "-I", rescue.__file__],
                          stdin=subprocess.PIPE)
        proc.stdin.write(json.dumps({
            "pid": pid, "port": 1, "token": TOKEN, "silent": silent,
            "record": record}).encode() + b"\n")
        proc.stdin.flush()
        return proc, int(read_line(proc.stdout))

    def test_helper_writes_its_record_and_removes_it_on_exit(self):
        stand, _ = self.standin()
        record = os.path.join(self.root, "helper.json")
        proc, port = self.helper_with_record(stand.pid, 25, record)
        self.assertTrue(wait_for(lambda: read_record(record) is not None))
        self.assertEqual(read_record(record), {
            "helper_port": port, "token": TOKEN, "companion_port": 1,
            "companion_pid": stand.pid})
        helper = self.watch(proc.pid)
        proc.stdin.close()
        self.assertTrue(helper.gone_within(10))
        self.assertFalse(os.path.exists(record))
        self.assertTrue(stand.alive())

    def test_a_record_written_by_another_helper_is_left(self):
        stand, _ = self.standin()
        record = os.path.join(self.root, "helper.json")
        proc, _ = self.helper_with_record(stand.pid, 25, record)
        self.assertTrue(wait_for(lambda: read_record(record) is not None))
        newer = {"helper_port": 2, "token": "n" * 32,
                 "companion_port": 3, "companion_pid": 4}
        with open(record, "w", encoding="utf-8") as handle:
            json.dump(newer, handle)
        helper = self.watch(proc.pid)
        proc.stdin.close()
        self.assertTrue(helper.gone_within(10))
        self.assertEqual(read_record(record), newer)

    def test_no_record_unless_one_is_named(self):
        stand, _ = self.standin()
        before = set(os.listdir(self.root))
        proc, _ = self.helper(stand.pid, silent=25)
        time.sleep(0.5)
        self.assertEqual(set(os.listdir(self.root)), before)


class StarterRecordTests(unittest.TestCase):
    def test_config_carries_the_record_only_when_given(self):
        from tests.test_044_rescue import FakeHelper
        for record in (None, "C:\\x\\helper.json"):
            with self.subTest(record=record):
                helper = FakeHelper()
                starter = rescue.Rescue(
                    7, pid=9, popen=lambda *a, **k: helper, beat=None,
                    record=record).start()
                self.addCleanup(starter.close)
                self.assertTrue(wait_for(lambda: b"\n" in helper.stdin.data))
                first = json.loads(helper.stdin.data.split(b"\n")[0])
                self.assertEqual(first.get("record"), record)

    def test_the_real_start_names_the_usual_record(self):
        with mock.patch.object(rescue.Rescue, "start", lambda self: self):
            made = rescue.start_rescue(4321)
        self.assertEqual(made.record, rescue.record_path())
        self.assertEqual(os.path.dirname(rescue.record_path()),
                         __import__("tempfile").gettempdir())


# ----- R3: a new start takes over from a silent copy ----------------------

@unittest.skipUnless(WINDOWS, "Windows processes")
class TakeOverTests(ProcessCase):
    def setUp(self):
        super().setUp()
        self.record = os.path.join(self.root, "helper.json")
        self.asked = []

    def old_copy(self, silent):
        """A stand-in for the old Companion and its real helper."""
        stand, _ = self.standin()
        proc = self.spawn([sys.executable, "-I", rescue.__file__],
                          stdin=subprocess.PIPE)
        proc.stdin.write(json.dumps({
            "pid": stand.pid, "port": 1, "token": TOKEN, "silent": silent,
            "record": self.record}).encode() + b"\n")
        proc.stdin.flush()
        read_line(proc.stdout)
        self.assertTrue(wait_for(
            lambda: read_record(self.record) is not None))
        return stand

    def answer(self, yes):
        def ask(text):
            self.asked.append(text)
            return yes
        return ask

    def take_over(self, yes=True, lock=None, wait=10.0):
        return rescue.take_over(self.record, self.answer(yes),
                                lock or (lambda: True), wait=wait)

    def test_a_silent_copy_is_closed_after_yes_and_the_start_goes_on(self):
        stand = self.old_copy(silent=0.3)
        time.sleep(0.6)
        result = self.take_over(lock=lambda: not stand.alive())
        self.assertEqual(result, "started")
        self.assertTrue(stand.gone_within(10))
        self.assertEqual(len(self.asked), 1)
        self.assertIn("not answered", self.asked[0])

    def test_no_keeps_the_copy(self):
        stand = self.old_copy(silent=0.3)
        time.sleep(0.6)
        self.assertEqual(self.take_over(yes=False), "declined")
        time.sleep(0.5)
        self.assertTrue(stand.alive())

    def test_a_copy_that_answers_is_never_asked_about_or_closed(self):
        stand = self.old_copy(silent=25)
        self.assertIsNone(self.take_over())
        self.assertEqual(self.asked, [])
        self.assertTrue(stand.alive())

    def test_a_lock_still_held_after_the_close_is_the_old_message(self):
        stand = self.old_copy(silent=0.3)
        time.sleep(0.6)
        self.assertIsNone(self.take_over(lock=lambda: False, wait=0.5))
        self.assertTrue(stand.gone_within(10))

    def test_missing_garbled_or_stale_records_change_nothing(self):
        stand = self.old_copy(silent=0.3)
        time.sleep(0.6)
        good = read_record(self.record)
        bad = [None, "not json", json.dumps([1]),
               json.dumps(dict(good, token="w" * 32)),
               json.dumps(dict(good, helper_port=1)),
               json.dumps(dict(good, helper_port="x")),
               json.dumps(dict(good, companion_port=0))]
        for text in bad:
            with self.subTest(text=text):
                if text is None:
                    os.remove(self.record)
                else:
                    with open(self.record, "w", encoding="utf-8") as h:
                        h.write(text)
                self.assertIsNone(self.take_over())
        self.assertEqual(self.asked, [])
        self.assertTrue(stand.alive())


class MainTakeOverTests(unittest.TestCase):
    def setUp(self):
        self.alerts = []
        self.ran = []
        patcher = mock.patch.object(
            entry, "main_web",
            lambda flags, **kw: self.ran.append(flags) or 0)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(lambda: startup._HELD.clear())

    def main(self, takeover, lock=lambda: False, argv=("--no-window",)):
        return entry.main(list(argv), alert=self.alerts.append, lock=lock,
                          takeover=takeover)

    def test_a_take_over_that_started_runs_the_app(self):
        self.assertEqual(self.main(lambda: "started"), 0)
        self.assertEqual(self.ran, [["--no-window"]])
        self.assertEqual(self.alerts, [])

    def test_no_take_over_says_already_running_as_before(self):
        self.assertEqual(self.main(lambda: None), 1)
        self.assertEqual(self.ran, [])
        self.assertEqual(self.alerts, [startup.ALREADY_RUNNING_TEXT])

    def test_declined_starts_nothing_and_says_nothing_more(self):
        self.assertEqual(self.main(lambda: "declined"), 1)
        self.assertEqual((self.ran, self.alerts), ([], []))

    def test_a_free_lock_never_asks(self):
        def boom():
            raise AssertionError("asked")
        self.assertEqual(self.main(boom, lock=lambda: True), 0)
        self.assertEqual(self.ran, [["--no-window"]])

    def test_check_never_takes_over(self):
        def boom():
            raise AssertionError("asked")
        with mock.patch.object(startup, "check_ready", lambda: 0):
            self.assertEqual(self.main(boom, argv=["--check"]), 0)

    def test_the_default_take_over_uses_the_record_and_the_lock(self):
        # The real lock is replaced here, so no real lock is ever taken.
        seen = []

        def fake(record, ask, lock, **kw):
            seen.append((record, ask, lock))
            return None

        def held():
            return False
        with mock.patch.object(rescue, "take_over", fake), \
                mock.patch.object(startup, "hold_single_lock", held):
            self.assertEqual(entry.main([], alert=self.alerts.append), 1)
        self.assertEqual(seen[0][0], rescue.record_path())
        self.assertIs(seen[0][1], entry.ask_yes_no)
        self.assertIs(seen[0][2], held)

    def test_a_test_lock_never_meets_the_real_record(self):
        called = []
        with mock.patch.object(rescue, "take_over",
                               lambda *a, **k: called.append(1)):
            self.assertEqual(entry.main([], alert=self.alerts.append,
                                        lock=lambda: False), 1)
        self.assertEqual(called, [])
        self.assertEqual(self.alerts, [startup.ALREADY_RUNNING_TEXT])


# ----- R1: Delete and Open act only on the project that was listed --------
# Proven on DRS 21.2.1.7 (probe 2026-12-07): GetProjectAttributesInCurrent
# Folder gives {name: {creationDate, ...}} for the listed names, to the
# second, and a creationDate stays through save, rename and reopen.

STRANGER_DATE = "2030-01-01T00:00:00+00:00"


class FakeDateTests(unittest.TestCase):
    def test_the_fake_gives_each_saved_project_its_own_date(self):
        resolve = fk.FakeResolve()
        first = resolve.add_project("A", open=False)
        second = resolve.add_project("B", open=False)
        dates = resolve.project_manager.GetProjectAttributesInCurrentFolder()
        self.assertEqual(sorted(dates), ["A", "B"])
        self.assertEqual(dates["A"]["creationDate"], first.created)
        self.assertNotEqual(first.created, second.created)
        self.assertEqual(set(dates["A"]), {
            "creationDate", "lastModifiedDate", "notes",
            "liveCollaborationMode"})

    def test_a_never_saved_project_is_not_in_it(self):
        resolve = fk.FakeResolve()
        resolve.add_unsaved_project()
        self.assertEqual(
            resolve.project_manager.GetProjectAttributesInCurrentFolder(),
            {})


class SameNameElsewhereTests(ProjectsCase):
    """DRS switched to a same-named folder with a same-named project."""

    def stranger(self, name="Beach Day"):
        other = fk.FakeProject(self.resolve, name)
        other.created = STRANGER_DATE
        self.manager.projects[name] = other
        return other

    def listing(self):
        found = self.adapter.list_projects()
        self.resolve.calls.clear()
        return found

    def test_the_list_gives_each_projects_creation_date(self):
        found = self.listing()
        self.assertEqual(found["created"]["Beach Day"], self.b.created)
        self.assertEqual(found["created"]["City Weekend"],
                         self.project.created)

    def test_delete_refuses_and_changes_nothing(self):
        shown = self.listing()
        other = self.stranger()
        for names in (["Beach Day"], ["City Weekend", "Beach Day"]):
            with self.subTest(names=names):
                with self.assertRaises(AdapterError) as caught:
                    self.adapter.delete_projects(names, shown["folder"], {},
                                                 shown["created"])
                self.assertIn("Beach Day", str(caught.exception))
                self.assertEqual(change_calls(self.resolve), [])
                self.assertIs(self.manager.projects["Beach Day"], other)
                self.assertIs(self.manager.current, self.project)

    def test_open_refuses_and_changes_nothing(self):
        shown = self.listing()
        self.stranger()
        with self.assertRaises(AdapterError):
            self.adapter.open_project("Beach Day", shown["folder"],
                                      shown["created"])
        self.assertEqual(change_calls(self.resolve), [])
        self.assertIs(self.manager.current, self.project)

    def test_the_listed_project_itself_still_opens_and_deletes(self):
        shown = self.listing()
        self.assertEqual(self.adapter.open_project(
            "Old Test", shown["folder"], shown["created"]), "Old Test")
        shown = self.listing()
        result = self.adapter.delete_projects(["Beach Day"],
                                              shown["folder"], {},
                                              shown["created"])
        self.assertEqual(result["deleted"], ["Beach Day"])

    def test_dates_that_cannot_be_read_refuse_both(self):
        def raises(fake):
            raise RuntimeError("no such call")
        answers = [None, [], {}, {"Beach Day": {}},
                   {"Beach Day": {"creationDate": 5}},
                   {"Beach Day": {"creationDate": ""}}, raises]
        key = "ProjectManager.GetProjectAttributesInCurrentFolder"
        for answer in answers:
            with self.subTest(answer=answer):
                shown = self.listing()
                self.resolve.failures[key] = answer
                with self.assertRaises(AdapterError):
                    self.adapter.delete_projects(["Beach Day"],
                                                 shown["folder"], {},
                                                 shown["created"])
                with self.assertRaises(AdapterError):
                    self.adapter.open_project("Beach Day", shown["folder"],
                                              shown["created"])
                del self.resolve.failures[key]
                self.assertEqual(change_calls(self.resolve), [])

    def test_no_listed_date_refuses_both(self):
        shown = self.listing()
        for created in (None, {}, {"Beach Day": ""}):
            with self.subTest(created=created):
                with self.assertRaises(AdapterError):
                    self.adapter.delete_projects(["Beach Day"],
                                                 shown["folder"], {},
                                                 created)
                with self.assertRaises(AdapterError):
                    self.adapter.open_project("Beach Day", shown["folder"],
                                              created)
        self.assertEqual(change_calls(self.resolve), [])

    def refusals(self, created):
        texts = []
        for act in (lambda c: self.adapter.delete_projects(
                        ["Beach Day"], "", {}, c),
                    lambda c: self.adapter.open_project("Beach Day", "", c)):
            with self.assertRaises(AdapterError) as caught:
                act(created)
            texts.append(str(caught.exception))
        return texts

    def test_no_usable_dates_say_so_plainly_and_send_to_drs(self):
        # Audit: "Open Projects again" loops when DRS gives no dates.
        shown = self.listing()
        key = "ProjectManager.GetProjectAttributesInCurrentFolder"
        cases = [(shown["created"], None), ({}, None)]
        for created, answer in cases:
            with self.subTest(created=created):
                if answer is None and created:
                    self.resolve.failures[key] = None
                for text in self.refusals(created):
                    self.assertIn("creation dates", text)
                    self.assertIn("nothing was changed", text)
                    self.assertIn("in DRS itself", text)
                    self.assertNotIn("Open Projects again", text)
                    self.assertNotIn("another folder", text)
                self.resolve.failures.pop(key, None)
        self.assertEqual(change_calls(self.resolve), [])

    def test_a_different_date_still_names_the_other_folder(self):
        shown = self.listing()
        self.stranger()
        for text in self.refusals(shown["created"]):
            self.assertIn("another folder", text)
            self.assertNotIn("creation dates", text)

    def test_the_closed_open_project_needs_a_matching_record(self):
        # Audit: the open project's own id was dropped with no record.
        uid = self.project.uid
        self.adapter._own_projects.add(uid)
        result = self.delete(["City Weekend"])
        self.assertTrue(result["closed"])
        self.assertEqual(result["deleted"], ["City Weekend"])
        self.assertEqual(result["forgotten_ids"], [])
        self.assertIn(uid, self.adapter._own_projects)

    def test_the_closed_open_project_with_its_record_is_forgotten(self):
        uid = self.project.uid
        self.adapter._own_projects.add(uid)
        result = self.delete(["City Weekend"],
                             forget={"City Weekend": [uid]})
        self.assertTrue(result["closed"])
        self.assertEqual(result["forgotten_ids"], [uid])
        self.assertNotIn(uid, self.adapter._own_projects)

    def test_a_same_name_open_elsewhere_keeps_its_id(self):
        elsewhere = self.resolve.add_unsaved_project("Beach Day")
        result = self.delete(["Beach Day"],
                             forget={"Beach Day": [self.b.uid]})
        self.assertFalse(result["closed"])
        self.assertEqual(result["forgotten_ids"], [self.b.uid])
        self.assertNotIn(elsewhere.uid, result["forgotten_ids"])

    def test_a_list_with_unreadable_dates_still_shows(self):
        key = "ProjectManager.GetProjectAttributesInCurrentFolder"
        self.resolve.failures[key] = None
        found = self.adapter.list_projects()
        self.assertIn("Beach Day", found["names"])
        self.assertEqual(found["created"], {})


class ControllerSameNameTests(ControllerCase):
    def test_a_stranger_after_the_list_is_refused_from_the_page(self):
        for action, args in (("delete_projects", {"names": ["Beach Day"]}),
                             ("open_project", {"name": "Beach Day"})):
            with self.subTest(action=action):
                shown = self.listing()
                other = fk.FakeProject(self.resolve, "Beach Day")
                self.manager.projects["Beach Day"] = other
                ok, error = self.act(action, version=shown["version"],
                                     **args)
                self.assertTrue(ok, error)  # queued; refused in the job
                self.assertIs(self.manager.projects["Beach Day"], other)
                self.assertIn("Beach Day", self.c.state()["notice"])
        self.assertEqual(self.deletes(), [])
        self.assertEqual(calls_named(self.resolve, "ProjectManager",
                                     "LoadProject"), [])


# ----- R2: deleting a project forgets only that project's notes -----------

class ForgetOnlyThatProjectTests(ControllerCase):
    def note(self, key, name, created=None, ticks=("Push",)):
        settings = self.c.settings
        settings.ticks_by_project[key] = {"builtins": list(ticks),
                                          "extra": []}
        record = {"name": name, "folder": ""}
        if created is not None:
            record["created"] = created
        settings.project_names[key] = record
        self.c.save_settings()

    def delete(self, name):
        shown = self.listing()
        ok, error = self.act("delete_projects", names=[name],
                             version=shown["version"])
        self.assertTrue(ok, error)

    def test_a_renamed_project_keeps_its_ticks(self):
        # Its record still holds the old name: Companion was closed while
        # it was renamed in DRS, then a new project took the old name.
        beach = self.manager.projects.pop("Beach Day")
        self.note(beach.uid, "Beach Day", beach.created)
        beach.name = "Beach Day renamed"
        self.manager.projects[beach.name] = beach
        newer = self.resolve.add_project("Beach Day", open=False)
        self.assertNotEqual(newer.created, beach.created)
        self.delete("Beach Day")
        self.assertEqual(self.deletes(), ["Beach Day"])
        settings = self.c.settings
        self.assertEqual(settings.ticks_by_project[beach.uid]["builtins"],
                         ["Push"])
        self.assertIn(beach.uid, settings.project_names)
        with open(self.places.config_path, encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertIn(beach.uid, saved["ticks_by_project"])

    def test_the_deleted_projects_own_notes_are_forgotten(self):
        beach = self.manager.projects["Beach Day"]
        self.note(beach.uid, "Beach Day", beach.created)
        self.delete("Beach Day")
        self.assertNotIn(beach.uid, self.c.settings.ticks_by_project)
        self.assertNotIn(beach.uid, self.c.settings.project_names)

    def test_a_record_with_no_date_keeps_its_notes(self):
        beach = self.manager.projects["Beach Day"]
        self.note(beach.uid, "Beach Day")  # an older settings file
        self.delete("Beach Day")
        self.assertIn(beach.uid, self.c.settings.ticks_by_project)

    def test_deleting_the_open_project_forgets_its_matching_record(self):
        key = self.c.status.project_id
        self.note(key, "Sample Trip", self.manager.current.created)
        self.delete("Sample Trip")
        self.assertNotIn(key, self.c.settings.ticks_by_project)
        self.assertNotIn(key, self.c.settings.project_names)

    def test_deleting_the_open_project_keeps_an_unsure_record(self):
        # Changed on purpose after the 0.4.12 audit: the open project's
        # own id is no longer forgotten without a matching record. (A
        # record with no date gets the open project's date when noted,
        # so "unsure" is the record that cannot match.)
        key = self.c.status.project_id
        self.act("set_transition", name="Cross Dissolve", on=True)
        self.manager.current.created = STRANGER_DATE
        self.assertEqual(self.act("refresh"), (True, None))
        self.assertEqual(self.c.settings.project_names[key]["created"],
                         wc.UNSURE_DATE)
        self.delete("Sample Trip")
        self.assertEqual(self.deletes()[-1], "Sample Trip")
        self.assertIn(key, self.c.settings.ticks_by_project)
        self.assertIn(key, self.c.settings.project_names)

    def test_the_open_project_is_recorded_with_its_date(self):
        key = self.c.status.project_id
        project = self.manager.current
        self.act("set_transition", name="Cross Dissolve", on=True)
        self.c.save_settings()
        self.assertEqual(self.c.settings.project_names[key], {
            "name": "Sample Trip", "folder": "",
            "created": project.created})

    def test_a_recorded_date_is_never_replaced_by_another(self):
        key = self.c.status.project_id
        project = self.manager.current
        self.act("set_transition", name="Cross Dissolve", on=True)
        project.created = STRANGER_DATE
        self.assertEqual(self.act("refresh"), (True, None))
        self.c.save_settings()
        record = self.c.settings.project_names[key]
        self.assertNotEqual(record["created"], STRANGER_DATE)
        self.assertEqual(record["created"], wc.UNSURE_DATE)
        # An unsure record never matches a listed date, so it is kept.
        shown = self.listing()
        self.assertNotIn(wc.UNSURE_DATE, shown.get("created", {}).values())


class NamesRecordTests(unittest.TestCase):
    DATE = "2026-12-07T18:03:46-05:00"

    def test_the_date_is_kept_and_round_trips(self):
        data = {"project_names": {"u1": {"name": "A", "folder": "",
                                         "created": self.DATE}}}
        loaded, warnings = Settings.from_dict(data)
        self.assertEqual(warnings, [])
        self.assertEqual(loaded.project_names["u1"]["created"], self.DATE)
        with TempDir() as root:
            path = os.path.join(root, "config.json")
            save_settings(path, loaded)
            again, _ = load_settings(path)
        self.assertEqual(again.project_names, data["project_names"])

    def test_an_older_file_without_a_date_still_loads(self):
        data = {"project_names": {"u1": {"name": "A", "folder": "F"}}}
        loaded, warnings = Settings.from_dict(data)
        self.assertEqual(warnings, [])
        self.assertEqual(loaded.project_names,
                         {"u1": {"name": "A", "folder": "F"}})

    def test_a_bad_date_is_left_out_and_the_record_kept(self):
        for bad in (5, "", None, ["x"]):
            with self.subTest(bad=bad):
                loaded, _ = Settings.from_dict({"project_names": {
                    "u1": {"name": "A", "folder": "", "created": bad}}})
                self.assertEqual(loaded.project_names,
                                 {"u1": {"name": "A", "folder": ""}})


# ----- R4: photos with the same name export together ---------------------
#
# Seen on DRS 21.2.1.7 (probe 2026-12-07): one album job holding a.jpg and
# a.tif with CustomName "%{Source Name} ..." wrote ONE file (the second
# replaced the first). Two albums, one job each, the second CustomName
# ending " (2)", started together by one StartRendering call, wrote both.

SAME = {"a.jpg": "4000x3000", "a.tif": "4000x3000", "b.DNG": "8056x6040"}
SAME_PATHS = ["X:\\Photos\\" + name for name in SAME]
FIRST = "a DRS %s.png" % STAMP
SECOND = "a DRS %s (2).png" % STAMP


class SameStemCase(AlbumCase):
    def setUp(self):
        self.resolve, self.project, _ = make_world()
        self.resolve.import_any_photo = True
        self.resolve.photo_sizes = dict(SAME)
        self.time = [1000.0]
        self.adapter, self.log = make_adapter(
            self.resolve, clock=lambda: self.time[0], now=lambda: NOW)
        self.work = PhotoWork(now=lambda: NOW)
        self.adapter.photo_job(self.work.import_photos, list(SAME_PATHS))
        self.first_album = self.project.photo_albums[0]
        self._tmp = TempDir()
        self.folder = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)

    def files(self):
        return sorted(os.listdir(self.folder))


class SameStemExportTests(SameStemCase):
    def test_both_photos_give_their_own_file(self):
        run = self.export()
        self.assertTrue(self.finish(run).done)
        self.assertEqual(self.files(),
                         sorted([FIRST, SECOND, "b DRS %s.png" % STAMP]))
        self.assertEqual([o for _, o, _ in run.photos],
                         [FIRST, SECOND, "b DRS %s.png" % STAMP])

    def test_two_albums_two_jobs_started_together(self):
        run = self.export()
        self.assertEqual(len(run.jobs), 2)
        self.assertEqual(run.job, run.jobs[0])
        self.assertEqual(self.resolve.started_jobs, [run.jobs])
        albums = self.project.photo_albums[1:]
        self.assertEqual([[i.name for i in a.items] for a in albums],
                         [["a.jpg", "b.DNG"], ["a.tif"]])
        self.assertEqual(run.albums, [a.name for a in albums])
        self.assertEqual(run.album, albums[0].name)
        sent = calls_named(self.resolve, "Project", "SetPhotoRenderSettings")
        self.assertEqual([s[2][0]["CustomName"] for s in sent],
                         ["%{Source Name} DRS " + STAMP,
                          "%{Source Name} DRS " + STAMP + " (2)"])

    def test_a_file_already_there_is_never_replaced(self):
        for name in (FIRST, SECOND):
            with self.subTest(name=name):
                self.setUp()
                write_file(os.path.join(self.folder, name), "his")
                text = self.refused()
                self.assertIn(name, text)
                self.assertIn("nothing was exported", text)
                self.assertEqual(len(self.project.photo_albums), 1)
                self.assertEqual(self.project.jobs, {})

    def test_no_clash_keeps_one_album_and_one_job(self):
        run = self.export(ids=["p1", "p3"])
        self.assertEqual(run.jobs, [run.job])
        self.assertEqual(run.albums, [run.album])
        self.assertEqual(self.resolve.started_jobs, [[run.job]])

    def test_a_second_job_refused_drops_the_first(self):
        real = fk.FakeProject.AddRenderJob.__wrapped__
        made = []

        def AddRenderJob(fake):  # noqa: N802 - the API's own name
            made.append(1)
            return real(fake) if len(made) == 1 else ""
        with mock.patch.object(fk.FakeProject, "AddRenderJob",
                               fk.api_call(AddRenderJob)):
            text = self.refused()
        self.assertIn("did not add", text)
        self.assertEqual(self.project.jobs, {})
        self.assertEqual(self.resolve.started_jobs, [])

    def test_not_done_until_every_job_ended(self):
        run = self.export()
        self.project.jobs[run.jobs[1]] = {"JobStatus": "Rendering",
                                          "CompletionPercentage": 0}
        self.project.jobs[run.jobs[0]] = {"JobStatus": "Complete",
                                          "CompletionPercentage": 100}

        def GetRenderJobStatus(fake, jobId):  # noqa: N802,N803 - API
            return dict(fake.jobs.get(jobId, {}))
        with mock.patch.object(fk.FakeProject, "GetRenderJobStatus",
                               fk.api_call(GetRenderJobStatus)):
            progress = self.adapter.photo_export_progress(run)
            self.assertFalse(progress.done or progress.failed)
            with self.assertRaises(AdapterError) as caught:
                self.export(ids=["p3"])
        self.assertIn("still rendering", str(caught.exception))

    def test_each_album_is_current_when_its_photos_get_the_color(self):
        self.export()
        names = [c[1] for c in self.resolve.calls]
        opens = [i for i, n in enumerate(names)
                 if n == "SetCurrentPhotoAlbum"]
        saves = [i for i, n in enumerate(names) if n == "SaveProject"]
        # 0.4.18: no color file on any photo; each album is still made
        # current and saved before the first render job is added.
        self.assertEqual(names.count("SetLUT"), 0)
        self.assertGreaterEqual(len(opens), 2)
        self.assertLess(opens[0], saves[0])
        self.assertLess(opens[1], names.index("AddRenderJob"))

    def test_an_album_short_of_photos_is_said_plainly(self):
        real = fk.FakePhotoAlbum.GetPhotoList.__wrapped__

        def GetPhotoList(fake):  # noqa: N802 - the API's own name
            return real(fake)[:-1] if fake.name.endswith("(2)") \
                else real(fake)
        with mock.patch.object(fk.FakePhotoAlbum, "GetPhotoList",
                               fk.api_call(GetPhotoList)):
            text = self.refused()
        self.assertIn("the album holds 0 photos, not 1", text)
        self.assertEqual(self.project.jobs, {})

    def test_both_finished_jobs_are_removed_after(self):
        self.theirs()
        run = self.export()
        self.assertTrue(self.finish(run).done)
        self.adapter.after_photo_export(run)
        self.assertEqual(sorted(self.resolve.deleted_jobs),
                         sorted(run.jobs))


class FakeSameStemTests(SameStemCase):
    def test_one_album_job_writes_one_file_as_drs_did(self):
        mp = self.project.media_pool
        album = mp.CreatePhotoAlbumFromPhotos(
            "x", [i.clip for i in self.first_album.items[:2]])
        self.project.SetCurrentPhotoAlbum(album)
        self.resolve.OpenPage("deliver")
        self.project.SetPhotoRenderSettings({
            "TargetDir": self.folder, "CustomName": "%{Source Name} y",
            "Format": self.resolve.PHOTO_FORMAT_PNG})
        job = self.project.AddRenderJob()
        self.project.StartRendering([job])
        for _ in range(3):
            self.project.GetRenderJobStatus(job)
        self.assertEqual(self.files(), ["a y.png"])


# The version and README pins moved to test_0413_helper.py in 0.4.13.


if __name__ == "__main__":
    unittest.main()
