"""0.4.16: four fixes, every outside thing injected.

A: a folder or photo box sticking out of its monitor's work area (under
the taskbar) is moved inside. B: a DRS that already answered and then
stops (a quit) is not blamed on External scripting. D: after a crash, a
script server left from before the new DRS serves it, so Companion does
not wait 10 minutes. E: Delete and Open check the library and the last
saved date. No real window, process or DRS log is touched here.
"""

import os
import re
import threading
import unittest
from datetime import timedelta

from drs_companion.adapter import connection
from drs_companion.adapter import readiness as rd
from drs_companion.adapter.resolve_adapter import AdapterError, ResolveAdapter
from drs_companion.testing import demo
from drs_companion.testing import fake_resolve as fk
from drs_companion.web import launch
import tests.test_045_projects as tp
from tests.helpers import PROJECT_DIR
from tests.test_0413_helper import (MAIN_START, GateCase, Read,
                                    running_line, server_line)


def at(seconds):
    return MAIN_START + timedelta(seconds=seconds)


def page_at(when, number=1):
    return ("[0x1] | SyManager.Signals | INFO  | %s,000 | Main view page "
            "is changed to %d\n" % (when.strftime("%Y-%m-%d %H:%M:%S"),
                                    number))


# ----- A: the picker box is kept inside the work area --------------------

AREA = (0, 0, 1920, 1040)  # a 1920 x 1080 screen, taskbar 40 high


class FitTests(unittest.TestCase):
    def test_inside_is_left_alone(self):
        self.assertIsNone(launch.fit_rect((100, 100, 700, 600), AREA))
        self.assertIsNone(launch.fit_rect(AREA, AREA))

    def test_under_the_taskbar_moves_up(self):
        self.assertEqual(launch.fit_rect((100, 800, 700, 1300), AREA),
                         (100, 540, 700, 1040))

    def test_off_each_edge_moves_in(self):
        self.assertEqual(launch.fit_rect((-50, -20, 550, 480), AREA),
                         (0, 0, 600, 500))
        self.assertEqual(launch.fit_rect((1500, 10, 2100, 510), AREA),
                         (1320, 10, 1920, 510))

    def test_shrinks_only_when_bigger_than_the_area(self):
        self.assertEqual(launch.fit_rect((10, 10, 2000, 1200), AREA),
                         (0, 0, 1920, 1040))
        self.assertEqual(launch.fit_rect((300, 500, 900, 1600), AREA),
                         (300, 0, 900, 1040))

    def test_a_second_monitor_area(self):
        right = (1920, 0, 3840, 1080)
        self.assertEqual(launch.fit_rect((3500, 900, 4000, 1300), right),
                         (3340, 680, 3840, 1080))


class WatchCase(unittest.TestCase):
    TITLE = launch.PICKER_TITLES["folder"]

    def watch(self, lists, rects, looks=4, close_after=None):
        """Run the watcher on fake windows; return the moves made."""
        done = threading.Event()
        calls, moves = [], []

        def windows():
            calls.append(1)
            if close_after is not None and len(calls) >= close_after:
                done.set()
            return lists[min(len(calls), len(lists)) - 1]

        def place(hwnd):
            return rects[hwnd], AREA

        def move(hwnd, rect):
            moves.append((hwnd, rect))
            rects[hwnd] = rect
        launch.keep_picker_on_screen(
            self.TITLE, done, pid=10, windows=windows, place=place,
            move=move, looks=looks, pause=0)
        self.calls = len(calls)
        return moves


class WatcherTests(WatchCase):
    def test_a_low_box_is_moved_once(self):
        box = [(5, 10, self.TITLE, True)]
        moves = self.watch([[], [], box], {5: (100, 800, 700, 1300)})
        self.assertEqual(moves, [(5, (100, 540, 700, 1040))])
        self.assertEqual(self.calls, 2 + 4)  # waits, then a few looks

    def test_only_this_process_visible_box_with_the_title(self):
        others = [(1, 99, self.TITLE, True), (2, 10, self.TITLE, False),
                  (3, 10, "Other", True),
                  (4, 10, self.TITLE + " x", True)]
        low = (100, 800, 700, 1300)
        rects = {n: low for n in (1, 2, 3, 4)}
        self.assertEqual(self.watch([others], rects, close_after=6), [])

    def test_stops_when_the_box_closes(self):
        self.assertEqual(self.watch([[]], {}, close_after=3), [])
        self.assertEqual(self.calls, 3)

    def test_a_box_inside_is_never_moved(self):
        box = [(5, 10, self.TITLE, True)]
        self.assertEqual(self.watch([box], {5: (10, 10, 600, 500)}), [])

    def test_trouble_never_raises(self):
        def broken(*args):
            raise OSError("no")
        box = [(5, 10, self.TITLE, True)]
        done = threading.Event()
        for parts in (dict(windows=broken),
                      dict(windows=lambda: box, place=broken),
                      dict(windows=lambda: box,
                           place=lambda h: ((0, 900, 50, 1200), AREA),
                           move=broken)):
            options = dict(windows=lambda: box,
                           place=lambda h: ((0, 0, 5, 5), AREA),
                           move=lambda h, r: None)
            options.update(parts)
            launch.keep_picker_on_screen(self.TITLE, done, pid=10, pause=0,
                                         **options)

    def test_off_windows_does_nothing(self):
        real = launch.sys.platform
        self.addCleanup(setattr, launch.sys, "platform", real)
        launch.sys.platform = "linux"
        done = threading.Event()
        self.assertEqual(launch.keep_picker_on_screen(self.TITLE, done), 0)

    def test_the_picker_starts_and_stops_the_watcher(self):
        with open(os.path.join(PROJECT_DIR, "drs_companion", "web",
                               "launch.py"), encoding="utf-8") as handle:
            source = handle.read()
        body = source[source.index("def _ask("):
                      source.index("def pick_folder(")]
        self.assertIn("keep_picker_on_screen", body)
        self.assertIn("done.set()", body)


# ----- B: a DRS that answered before is not blamed on scripting ----------

class Switch(fk.FakeScriptModule):
    answer = True

    def scriptapp(self, name):
        return super().scriptapp(name) if self.answer else None


STOPPED = ("DaVinci Resolve stopped answering. If DRS is closing, wait: "
           "Companion says when it has closed. If DRS stays open, press "
           "Refresh.")


class AnsweredTests(unittest.TestCase):
    def setUp(self):
        self.module = Switch(demo.build_resolve())
        self.gate = rd.READY
        self.adapter = ResolveAdapter(script_module=self.module,
                                      process_check=lambda: True,
                                      ready_check=lambda: self.gate)

    def silent(self):
        self.module.answer = False
        self.gate = rd.READY
        return self.adapter.connect()

    def test_first_failure_still_gives_the_scripting_advice(self):
        status = self.silent()
        self.assertFalse(status.connected)
        self.assertIn("External scripting", status.message)

    def test_after_answering_a_silence_says_stopped(self):
        self.assertTrue(self.adapter.connect().connected)
        status = self.silent()
        self.assertFalse(status.connected)
        self.assertTrue(status.resolve_running)
        self.assertEqual(status.message, STOPPED)
        self.assertNotIn("External scripting", status.message)

    def test_a_lost_link_keeps_the_memory(self):
        self.assertTrue(self.adapter.connect().connected)
        self.adapter._lost(OSError("gone"))
        self.assertIsNone(self.adapter._resolve)
        self.assertEqual(self.silent().message, STOPPED)

    def test_starting_clears_the_memory(self):
        self.assertTrue(self.adapter.connect().connected)
        self.gate = rd.STARTING
        self.adapter.connect()
        self.assertIn("External scripting", self.silent().message)

    def test_not_running_clears_the_memory(self):
        self.assertTrue(self.adapter.connect().connected)
        self.gate = rd.NOT_RUNNING
        self.adapter.connect()
        self.assertIn("External scripting", self.silent().message)

    def test_a_quiet_look_while_starting_clears_it_too(self):
        self.assertTrue(self.adapter.connect().connected)
        for gate in (rd.STARTING, rd.NOT_RUNNING):
            self.module.answer = True
            self.gate = rd.READY
            self.assertTrue(self.adapter.connect().connected)
            self.gate = gate
            self.adapter.peek()
            self.assertIn("External scripting", self.silent().message)


# ----- D: a script server left from before the crash ---------------------

OLD = MAIN_START - timedelta(minutes=5)


class HeldServerTests(GateCase):
    def check(self, text, held=True, read=None):
        check = self.make(read or Read([MAIN_START], helpers=1), text)
        self.asked = []

        def old_server(run):
            self.asked.append(run)
            return held
        check.old_server = old_server
        return check

    def test_ready_once_the_first_page_is_past(self):
        text = running_line(at(1)) + page_at(at(40)) + page_at(at(41), 12)
        self.now = at(40 + rd.PAGE_PAST_SECONDS)
        check = self.check(text)
        self.assertEqual(check(), rd.READY)
        self.assertEqual(self.asked, [MAIN_START])

    def test_never_asked_before_the_first_page_is_past(self):
        text = running_line(at(1)) + page_at(at(40))
        self.now = at(40 + rd.PAGE_PAST_SECONDS - 1)
        check = self.make(Read([MAIN_START], helpers=1), text)
        check.old_server = lambda run: self.fail("asked too soon")
        self.assertEqual(check(), rd.STARTING)
        self.text = running_line(at(1))
        self.now = at(300)
        self.assertEqual(check(), rd.STARTING)  # no page at all

    def test_no_old_server_keeps_waiting(self):
        text = running_line(at(1)) + page_at(at(40))
        self.now = at(100)
        self.assertEqual(self.check(text, held=False)(), rd.STARTING)

    def test_a_server_line_takes_the_usual_way(self):
        text = running_line(at(1)) + server_line(at(30)) + page_at(at(40))
        self.now = at(100)
        check = self.check(text)
        self.assertEqual(check(), rd.READY)
        self.assertEqual(self.asked, [])

    def test_no_running_line_for_this_run_keeps_waiting(self):
        text = running_line(OLD) + page_at(at(40))
        self.now = at(100)
        self.assertEqual(self.check(text)(), rd.STARTING)
        self.assertEqual(self.asked, [])

    def test_a_copy_not_read_in_full_keeps_waiting(self):
        text = running_line(at(1)) + page_at(at(40))
        self.now = at(100)
        for read in (Read([MAIN_START], complete=False), [MAIN_START]):
            self.assertEqual(self.check(text, read=read)(), rd.STARTING)
        self.assertEqual(self.asked, [])

    def test_a_failing_look_is_no(self):
        text = running_line(at(1)) + page_at(at(40))
        self.now = at(100)
        check = self.make(Read([MAIN_START], helpers=1), text)

        def broken(run):
            raise OSError("no")
        check.old_server = broken
        self.assertEqual(check(), rd.STARTING)

    def test_off_unless_the_real_start_wires_it(self):
        check = self.make(Read([MAIN_START]), "")
        self.assertIsNone(check.old_server)
        with open(os.path.join(PROJECT_DIR, "drs_companion", "__main__.py"),
                  encoding="utf-8") as handle:
            source = handle.read().replace("\\\n", "")
        source = re.sub(r"= +connection", "= connection", source)
        wire = "_ready_check.old_server = connection.older_script_server"
        self.assertEqual(source.count(wire), 1)
        self.assertGreater(source.index(wire), source.index("    else:\n"))


class OlderServerTests(unittest.TestCase):
    def found(self, records):
        asked = []

        def processes(name, classify):
            asked.append((name, classify))
            return records
        got = connection.older_script_server(MAIN_START, processes=processes)
        self.assertEqual(asked[0][0], "fuscript.exe")
        self.classify = asked[0][1]
        return got

    def test_an_older_server_counts(self):
        self.assertIs(self.found([(4, OLD, True)]), True)

    def test_newer_unread_or_not_a_server_is_no(self):
        for record in ((4, at(5), True), (4, None, True), (4, OLD, None),
                       (4, OLD, False)):
            self.assertIs(self.found([record]), False, record)
        self.assertIs(self.found([]), False)

    def test_failing_read_is_no(self):
        def broken(*args):
            raise OSError("no")
        self.assertIs(connection.older_script_server(
            MAIN_START, processes=broken), False)

    def test_the_server_argument(self):
        self.found([])
        exe = r'"C:\Program Files\Blackmagic Design\DaVinci Resolve' \
            r'\fuscript.exe"'
        self.assertIs(self.classify(exe + " -s 119524"), True)
        self.assertIs(self.classify(exe + " -S"), True)
        self.assertIs(self.classify(exe + " -x -s"), False)
        self.assertIs(self.classify(exe), False)
        self.assertIsNone(self.classify(None))


# ----- E: Delete and Open check the library and the last saved date -------
# Real DRS (2026-12-08): an exported and imported copy of a never-changed
# project can keep its creationDate; its lastModifiedDate is the import.

NEW_DATE = "2026-12-08T10:00:00-05:00"
LIBRARY = "ProjectManager.GetCurrentProjectLibrary"


def raises(fake):
    raise RuntimeError("no such call")


class SurerProjectTests(tp.AdapterCase):
    def listing(self):
        found = self.adapter.list_projects()
        self.resolve.calls.clear()
        return found

    def refused(self, shown, name="Beach Day"):
        for act in (lambda: self.adapter.delete_projects(
                        [name], shown["folder"], {}, shown["created"]),
                    lambda: self.adapter.open_project(
                        name, shown["folder"], shown["created"])):
            with self.assertRaises(AdapterError) as caught:
                act()
            self.assertIn("could not confirm that %s" % name,
                          str(caught.exception))
        self.assertEqual(tp.change_calls(self.resolve), [])

    def opens(self, shown, name="Beach Day"):
        self.assertEqual(self.adapter.open_project(
            name, shown["folder"], shown["created"]), name)

    def test_the_fake_gives_dates_and_the_library(self):
        dates = self.manager.GetProjectAttributesInCurrentFolder()
        self.assertEqual(dates["Beach Day"]["lastModifiedDate"],
                         self.b.modified)
        self.b.modified = NEW_DATE
        dates = self.manager.GetProjectAttributesInCurrentFolder()
        self.assertEqual(dates["Beach Day"]["lastModifiedDate"], NEW_DATE)
        self.assertEqual(dates["Beach Day"]["creationDate"], self.b.created)
        before = self.project.modified
        self.assertTrue(self.manager.SaveProject())
        self.assertNotEqual(self.project.modified, before)
        library = self.manager.GetCurrentProjectLibrary()
        self.assertEqual(set(library),
                         {"ProjectLibraryType", "ProjectLibraryName"})

    def test_an_imported_copy_with_the_same_creation_date_is_refused(self):
        shown = self.listing()
        self.b.modified = NEW_DATE
        self.refused(shown)

    def test_another_library_is_refused(self):
        shown = self.listing()
        self.manager.library = {"ProjectLibraryType": "Network",
                                "ProjectLibraryName": "Studio",
                                "IpAddress": "10.0.0.5"}
        self.refused(shown)

    def test_a_library_read_at_one_time_only_is_refused(self):
        for listed, now in ((None, raises), (raises, None), (None, {}),
                            ({}, None)):
            with self.subTest(listed=listed, now=now):
                self.resolve.failures.pop(LIBRARY, None)
                if listed is not None:
                    self.resolve.failures[LIBRARY] = listed
                shown = self.listing()
                self.resolve.failures.pop(LIBRARY, None)
                if now is not None:
                    self.resolve.failures[LIBRARY] = now
                self.refused(shown)
        self.resolve.failures.pop(LIBRARY, None)

    def test_a_library_missing_both_times_changes_nothing(self):
        self.resolve.failures[LIBRARY] = None
        shown = self.listing()
        self.opens(shown)

    def test_the_listed_project_still_opens(self):
        self.opens(self.listing())

    def test_live_save_of_the_project_open_at_listing_is_not_refused(self):
        shown = self.listing()
        self.project.modified = NEW_DATE  # Live Save moved it
        result = self.adapter.delete_projects(
            ["City Weekend"], shown["folder"], {}, shown["created"])
        self.assertEqual(result["deleted"], ["City Weekend"])

    def test_the_project_open_now_is_not_refused(self):
        shown = self.listing()
        self.manager.current = self.b
        self.b.modified = NEW_DATE
        self.opens(shown)

    def test_companions_own_save_before_a_switch_is_not_refused(self):
        shown = self.listing()
        self.opens(shown, "Old Test")  # saves City Weekend first
        self.assertNotEqual(self.project.modified, self.project.created)
        result = self.adapter.delete_projects(
            ["City Weekend"], shown["folder"], {}, shown["created"])
        self.assertEqual(result["deleted"], ["City Weekend"])

    def test_the_same_refusal_words_as_before(self):
        shown = self.listing()
        self.b.modified = NEW_DATE
        with self.assertRaises(AdapterError) as caught:
            self.adapter.delete_projects(["Beach Day"], shown["folder"], {},
                                         shown["created"])
        self.assertIn("another folder of the same name", str(caught.exception))
        self.assertIn("nothing was deleted. Open Projects again.",
                      str(caught.exception))

    def test_the_time_call_drs_answers_none_is_not_used(self):
        with open(os.path.join(PROJECT_DIR, "drs_companion", "adapter",
                               "resolve_adapter.py"),
                  encoding="utf-8") as handle:
            self.assertNotIn("GetProjectLastModifiedTime", handle.read())


if __name__ == "__main__":
    unittest.main()
