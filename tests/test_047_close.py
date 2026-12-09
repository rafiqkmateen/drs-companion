"""0.4.7 Close DRS: DRS handles let go before Quit; a shorter wait after a
crash record DRS writes while it closes. No real DRS, no real DRS log."""

import os
import queue
import threading
import types
import unittest
import weakref
from unittest import mock

from drs_companion.__main__ import build_web
from drs_companion.adapter import crashlog
from drs_companion.adapter.photos import PhotoWork
from drs_companion.adapter.resolve_adapter import AdapterError
from drs_companion.web import controller as wc
from tests.fake_world import make_adapter, make_world
from tests.helpers import TempDir, write_file
from tests.test_close_drs_screen import CloseCase

_PLAIN = (type(None), bool, int, float, str, bytes, dict, list, tuple, set,
          frozenset)


class Handout:
    """Hands out a fresh proxy for every DRS object; keeps only weakrefs."""

    def __init__(self):
        self.refs = []

    def wrap(self, target):
        proxy = Proxy(target, self)
        self.refs.append(weakref.ref(proxy))
        return proxy

    def alive(self):
        """Names of the DRS objects whose proxies are still held."""
        return [type(ref()._target).__name__ for ref in self.refs
                if ref() is not None]


class Proxy:
    """Stands in for one DRS object handed to Companion."""

    def __init__(self, target, handout):
        self._target, self._handout = target, handout

    def __getattr__(self, name):
        attr = getattr(self._target, name)
        if not callable(attr):
            return attr
        handout = self._handout

        def call(*args, **kwargs):
            args = [a._target if isinstance(a, Proxy) else a for a in args]
            result = attr(*args, **kwargs)
            if isinstance(result, _PLAIN):
                return result
            return handout.wrap(result)
        return call


class Module:
    def __init__(self, resolve, handout):
        self.resolve, self.handout = resolve, handout

    def scriptapp(self, name):
        return self.handout.wrap(self.resolve) if name == "Resolve" else None


class HandlesBeforeQuitTests(unittest.TestCase):
    def make(self, **kwargs):
        self.resolve, self.project, _ = make_world()
        self.handout = Handout()
        self.adapter, self.log = make_adapter(
            self.resolve, script_module=Module(self.resolve, self.handout),
            **kwargs)
        self.at_quit = []
        self.resolve.on_quit = lambda: self.at_quit.extend(
            self.handout.alive())

    def test_manager_and_project_are_let_go_before_quit(self):
        self.make()
        self.adapter.close_resolve()
        self.assertTrue(self.resolve.has_quit)
        self.assertNotIn("FakeProjectManager", self.at_quit)
        self.assertNotIn("FakeProject", self.at_quit)
        # Only the one being asked to quit.
        self.assertEqual(self.at_quit.count("FakeResolve"), 1)

    def test_resolve_is_let_go_once_quit_raises(self):
        seen = []

        def log(line):
            if "link to DRS ended" in line.message:
                seen.extend(self.handout.alive())
        self.make(log=log)
        self.resolve.quit_raises = RuntimeError("link gone")
        self.adapter.close_resolve()
        self.assertEqual(seen, [])

    def test_photo_render_timeline_is_let_go_ids_kept(self):
        self.make()
        timeline = type("Timeline", (), {})()
        self.adapter._switch_back["J1"] = (
            self.handout.wrap(timeline), "copy", {}, "Copy")
        self.adapter._still_theirs["J1"] = "their-id"
        self.adapter._render_watch["J1"] = [("Rendering", 5), 0.0, 1.0]
        self.adapter.close_resolve()
        self.assertTrue(self.resolve.has_quit)
        self.assertNotIn("Timeline", self.at_quit)
        self.assertEqual(self.adapter._still_theirs, {"J1": "their-id"})
        self.assertIn("J1", self.adapter._render_watch)

    def test_before_quit_runs_after_the_save_and_before_quit(self):
        self.make()
        order = []
        self.resolve.on_quit = lambda: order.append("quit")
        self.adapter.close_resolve(before_quit=lambda: order.append("drop"))
        self.assertEqual(order, ["drop", "quit"])

    def test_a_refused_close_keeps_everything(self):
        self.make()
        self.project.IsRenderingInProgress = lambda: True
        held = self.handout.wrap(self.project)
        self.adapter._switch_back["J1"] = (held, "copy", {}, "Copy")
        dropped = []
        with self.assertRaises(AdapterError):
            self.adapter.close_resolve(before_quit=lambda: dropped.append(1))
        self.assertIsNotNone(self.adapter._resolve)
        self.assertIs(self.adapter._switch_back["J1"][0], held)
        self.assertEqual(dropped, [])
        self.assertFalse(self.resolve.has_quit)


class PhotoLinksTests(unittest.TestCase):
    def test_drop_links_keeps_the_list_but_no_drs_object(self):
        work = PhotoWork()
        album, item = object.__new__(type("A", (), {})), \
            object.__new__(type("I", (), {}))
        refs = [weakref.ref(album), weakref.ref(item)]
        work.album, work.album_name = album, "Import 1"
        work._items = {"p1": item}
        work._names, work._projects, work._pool_ids = \
            {"p1": "a.dng"}, {"p1": "proj"}, {"p1": "pool1"}
        del album, item
        work.drop_links()
        self.assertEqual([r() for r in refs], [None, None])
        self.assertIn("p1", work._items)
        self.assertIsNotNone(work._items.get("p1"))  # still listed
        self.assertEqual(work.album_name, "Import 1")
        self.assertEqual(work._pool_ids, {"p1": "pool1"})

    def test_close_drs_drops_the_photo_objects_before_quit(self):
        case = _Close()
        case.setUp()
        self.addCleanup(case.doCleanups)
        c = case.c
        thing = type("Item", (), {})()
        ref = weakref.ref(thing)
        c.photos.work.album = thing
        c.photos.work._items = {"p1": thing}
        del thing
        alive = []
        case.resolve.on_quit = lambda: alive.append(ref() is not None)
        case.act("close_resolve")
        self.assertEqual(alive, [False])


class _Close(CloseCase):
    def runTest(self):
        pass


# ----- Change 2: the crash record -------------------------------------


class CrashLogTests(unittest.TestCase):
    def setUp(self):
        self._tmp = TempDir()
        self.folder = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.debug = write_file(os.path.join(self.folder, crashlog.DEBUG_NAME),
                                "started\n")
        self.record = crashlog.CrashRecord(self.folder)

    def add(self, text):
        with open(self.debug, "a", encoding="utf-8") as handle:
            handle.write(text)

    def test_a_marker_before_the_baseline_does_not_count(self):
        self.add("old CRASH DUMP line\n")
        write_file(os.path.join(self.folder, "old.dmp"), binary=b"x" * 9)
        base = self.record.baseline()
        self.add("more lines\n")
        self.assertEqual(self.record.look(base), (False, {}))

    def test_a_new_marker_and_new_dump_are_seen(self):
        base = self.record.baseline()
        self.add("... CRASH DUMP written ...\n")
        write_file(os.path.join(self.folder, "new.dmp"), binary=b"x" * 7)
        self.assertEqual(self.record.look(base), (True, {"new.dmp": 7}))

    def test_doubt_is_none(self):
        base = self.record.baseline()
        with open(self.debug, "w", encoding="utf-8") as handle:
            handle.write("")  # smaller than the baseline
        self.assertIsNone(self.record.look(base))
        os.remove(self.debug)
        self.assertIsNone(self.record.look(base))
        self.assertIsNone(self.record.baseline())
        self.assertIsNone(self.record.look(None))
        self.assertIsNone(crashlog.CrashRecord(None).baseline())
        self.assertIsNone(crashlog.CrashRecord(
            os.path.join(self.folder, "missing")).baseline())


class ScriptedCrash:
    """A crash check whose looks are given in order (the last repeats)."""

    def __init__(self, looks, base=("base",)):
        self.looks, self.base, self.calls = list(looks), base, 0

    def baseline(self):
        return self.base

    def look(self, base):
        self.calls += 1
        if isinstance(self.looks[0], Exception):
            raise self.looks[0]
        return self.looks.pop(0) if len(self.looks) > 1 else self.looks[0]


class CrashWatchTests(unittest.TestCase):
    WAIT = 1.5

    def make(self, crash, running_polls=None, wired=True):
        """``running_polls``: DRS exits by itself after that many polls."""
        state = {"ended": [], "polls": 0}
        started = wc._clock()

        def running():
            state["polls"] += 1
            if state["ended"]:
                return False
            return not (running_polls and state["polls"] > running_polls)

        def force_end():
            state["ended"].append(wc._clock() - started)
            return True, "ended"
        c = wc.WebController.__new__(wc.WebController)
        c.adapter = types.SimpleNamespace(resolve_process_running=running)
        c.stopping, c._exit_done = threading.Event(), queue.Queue()
        c._force_end = force_end if wired else None
        c._crash_check = crash
        c._crash_base = crash.baseline() if crash and wired else None
        return c, state

    def run_watch(self, c):
        with mock.patch.object(wc, "EXIT_WAIT_SECONDS", self.WAIT), \
                mock.patch.object(wc, "EXIT_POLL_SECONDS", 0.01), \
                mock.patch.object(wc, "FORCE_WAIT_SECONDS", 0.3), \
                mock.patch.object(wc, "CRASH_MIN_SECONDS", 0.1), \
                mock.patch.object(wc, "CRASH_NO_DUMP_SECONDS", 0.4):
            c._watch_exit()
            return c._exit_done.get(timeout=10)

    def test_marker_then_drs_exits_by_itself_is_gone(self):
        c, state = self.make(ScriptedCrash([(True, {})]), running_polls=3)
        self.assertEqual(self.run_watch(c), "gone")
        self.assertEqual(state["ended"], [])

    def test_no_dump_is_forced_after_the_cap(self):
        c, state = self.make(ScriptedCrash([(False, {}), (True, {})]))
        self.assertEqual(self.run_watch(c), "ended")
        self.assertEqual(len(state["ended"]), 1)
        self.assertGreaterEqual(state["ended"][0], 0.4)
        self.assertLess(state["ended"][0], self.WAIT)
        self.assertTrue(c._crash_noted)

    def test_a_settled_dump_is_forced_not_before_the_minimum(self):
        c, state = self.make(ScriptedCrash([(True, {"a.dmp": 5})]))
        self.assertEqual(self.run_watch(c), "ended")
        self.assertGreaterEqual(state["ended"][0], 0.1)
        self.assertLess(state["ended"][0], 0.4)

    def test_a_growing_dump_waits_the_full_time(self):
        sizes = [(True, {"a.dmp": n}) for n in range(1, 10000)]
        c, state = self.make(ScriptedCrash(sizes))
        self.assertEqual(self.run_watch(c), "ended")
        self.assertGreaterEqual(state["ended"][0], self.WAIT)

    def test_an_empty_dump_is_not_settled(self):
        c, state = self.make(ScriptedCrash([(True, {"a.dmp": 0})]))
        self.run_watch(c)
        self.assertGreaterEqual(state["ended"][0], self.WAIT)

    def test_doubt_waits_the_full_time(self):
        for looks in ([None], [(True, {}), None],
                      [RuntimeError("unreadable")]):
            c, state = self.make(ScriptedCrash(looks))
            self.assertEqual(self.run_watch(c), "ended")
            self.assertGreaterEqual(state["ended"][0], self.WAIT, looks)

    def test_no_baseline_waits_the_full_time(self):
        crash = ScriptedCrash([(True, {})], base=None)
        c, state = self.make(crash)
        self.run_watch(c)
        self.assertGreaterEqual(state["ended"][0], self.WAIT)

    def test_no_force_end_no_shortcut(self):
        crash = ScriptedCrash([(True, {})])
        c, state = self.make(crash, wired=False)
        c._crash_base = crash.baseline()  # even with a baseline
        started = wc._clock()
        self.assertEqual(self.run_watch(c), "late")
        self.assertGreaterEqual(wc._clock() - started, self.WAIT)
        self.assertEqual(crash.calls, 0)

    def test_a_real_record_with_an_old_marker_waits_the_full_time(self):
        with TempDir() as folder:
            write_file(os.path.join(folder, crashlog.DEBUG_NAME),
                       "CRASH DUMP from last time\n")
            record = crashlog.CrashRecord(folder)
            c, state = self.make(record)
            self.run_watch(c)
        self.assertGreaterEqual(state["ended"][0], self.WAIT)

    def test_a_missing_log_folder_waits_the_full_time(self):
        with TempDir() as folder:
            record = crashlog.CrashRecord(os.path.join(folder, "none"))
            c, state = self.make(record)
            self.run_watch(c)
        self.assertGreaterEqual(state["ended"][0], self.WAIT)


class CrashWiringTests(CloseCase):
    def test_tests_never_get_a_crash_check(self):
        self.assertIsNone(self.c._crash_check)

    def test_baseline_taken_before_the_close_and_line_said(self):
        quit_seen = []

        class Crash(ScriptedCrash):
            def baseline(inner):
                quit_seen.append(self.resolve.has_quit)
                return ("base",)
        state = {"running": True}
        self.c.adapter.resolve_process_running = lambda: state["running"]

        def force_end():
            state["running"] = False
            return True, "ended"
        self.c._force_end = force_end
        self.c._crash_check = Crash([(True, {"a.dmp": 3})])
        with mock.patch.object(wc, "CRASH_MIN_SECONDS", 0.05):
            self.act("close_resolve")
            self.assertTrue(self.wait_for(
                lambda: not self.c.state()["drsClosing"]))
        self.assertEqual(quit_seen, [False])
        texts = [line["text"] for line in self.c.state()["log"]]
        self.assertIn(wc.CRASH_SEEN_TEXT, texts)
        self.assertIn(wc.EXIT_ENDED_TEXT, texts)
        self.assertIn("Companion ended it", wc.EXIT_ENDED_TEXT)

    def test_no_force_end_takes_no_baseline(self):
        crash = ScriptedCrash([(True, {})])
        crash.baseline = lambda: self.fail("baseline taken")
        self.c._crash_check = crash
        self.act("close_resolve")
        self.assertIsNone(self.c._crash_base)


if __name__ == "__main__":
    unittest.main()
