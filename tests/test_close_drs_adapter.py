"""Close DRS on the adapter side, with the fake.

close_resolve refuses when not connected or while DRS renders, saves the
open project with the same rules as create_project, then clears its link
and asks DRS to quit. A Quit that raises counts as closing; a Quit that
says False is an error. resolve_process_running makes no DRS call.
"""

import threading
import unittest

from drs_companion.adapter import api_table as api
from drs_companion.adapter.resolve_adapter import AdapterError, Status
from drs_companion.adapter.worker import ResolveWorker
from drs_companion.testing import fake_resolve as fk
from tests.fake_world import calls_named, make_adapter, make_world


def names(resolve):
    return [m for _c, m, _a in resolve.calls]


class TableTests(unittest.TestCase):
    def test_quit_is_in_the_table_and_status_has_closed(self):
        self.assertEqual(api.CALLS["Resolve"]["Quit"], ())
        self.assertFalse(Status(False).closed)


class CloseTests(unittest.TestCase):
    def setUp(self):
        self.resolve, self.project, _ = make_world()
        self.adapter, self.log = make_adapter(self.resolve)
        self.resolve.calls.clear()

    def test_not_connected_is_refused(self):
        self.adapter._resolve = None
        with self.assertRaises(AdapterError) as caught:
            self.adapter.close_resolve()
        self.assertEqual(str(caught.exception), "DRS is not connected, so "
                         "Companion cannot close it.")

    def test_rendering_is_refused_with_nothing_saved(self):
        self.resolve.rendering_elsewhere = True
        with self.assertRaises(AdapterError) as caught:
            self.adapter.close_resolve()
        self.assertEqual(str(caught.exception), "DaVinci Resolve is "
                         "rendering. Companion does not close it while it "
                         "renders; nothing was changed.")
        self.assertNotIn("SaveProject", names(self.resolve))
        self.assertNotIn("Quit", names(self.resolve))

    def test_album_job_not_over_is_refused(self):
        self.adapter._album_running = object()
        self.adapter._album_lock_over = lambda: False
        with self.assertRaises(AdapterError) as caught:
            self.adapter.close_resolve()
        self.assertIn("rendering", str(caught.exception))
        self.assertNotIn("Quit", names(self.resolve))

    def test_saves_then_quits_and_reports_closed(self):
        self.resolve.on_quit = lambda: self.adapter._resolve
        status = self.adapter.close_resolve()
        called = names(self.resolve)
        self.assertLess(called.index("SaveProject"), called.index("Quit"))
        self.assertEqual(self.resolve.quit_seen_resolve, [None])
        self.assertIsNone(self.adapter._resolve)
        self.assertEqual(self.adapter._clips, {})
        self.assertFalse(status.connected)
        self.assertTrue(status.closed)
        self.assertIsNone(status.resolve_running)
        self.assertEqual(status.message, "Companion closed DaVinci Resolve.")
        self.assertTrue(status.steps)
        self.assertIn("Closing DaVinci Resolve.", self.log.texts())
        self.assertFalse(self.adapter._was_lost)

    def test_failed_save_means_no_quit(self):
        self.resolve.failures["ProjectManager.SaveProject"] = False
        with self.assertRaises(AdapterError) as caught:
            self.adapter.close_resolve()
        self.assertEqual(str(caught.exception), "The open project could not "
                         "be saved, so DRS was not closed.")
        self.assertNotIn("Quit", names(self.resolve))
        self.assertIsNotNone(self.adapter._resolve)

    def test_never_saved_project_with_work_is_refused(self):
        unsaved = self.resolve.add_unsaved_project()
        unsaved.media_pool.CreateEmptyTimeline("Timeline 1")
        self.resolve.calls.clear()
        with self.assertRaises(AdapterError) as caught:
            self.adapter.close_resolve()
        self.assertIn("never been saved", str(caught.exception))
        self.assertNotIn("Quit", names(self.resolve))
        self.assertNotIn("SaveProject", names(self.resolve))

    def test_empty_untitled_project_closes_unsaved(self):
        self.resolve.add_unsaved_project()
        self.resolve.calls.clear()
        status = self.adapter.close_resolve()
        self.assertTrue(status.closed)
        self.assertNotIn("SaveProject", names(self.resolve))
        self.assertIn("Quit", names(self.resolve))

    def test_quit_raising_counts_as_closed(self):
        self.resolve.quit_raises = RuntimeError("link dropped")
        status = self.adapter.close_resolve()
        self.assertTrue(status.closed)
        self.assertFalse(self.adapter._was_lost)
        self.assertIn("The link to DRS ended as it closed.",
                      self.log.texts())
        self.assertFalse(any("stopped answering" in t
                             for t in self.log.texts()))

    def test_quit_saying_false_is_an_error(self):
        self.resolve.quit_result = False
        with self.assertRaises(AdapterError) as caught:
            self.adapter.close_resolve()
        self.assertEqual(str(caught.exception), "DRS did not agree to close. "
                         "Press Refresh to connect again.")
        self.assertFalse(self.adapter._was_lost)

    def test_fake_answers_nothing_after_quit(self):
        self.adapter.close_resolve()
        with self.assertRaises(fk.FakeResolveCrashed) as caught:
            self.resolve.GetProjectManager()
        self.assertIn("Resolve has quit", str(caught.exception))

    def test_create_project_keeps_its_texts(self):
        self.resolve.failures["ProjectManager.SaveProject"] = False
        with self.assertRaises(AdapterError) as caught:
            self.adapter.create_project("Harbour")
        self.assertEqual(str(caught.exception), "The open project could not "
                         "be saved, so no new project was made.")
        self.assertEqual(calls_named(self.resolve, "ProjectManager",
                                     "CreateProject"), [])


class ProcessCheckTests(unittest.TestCase):
    def test_process_check_makes_no_drs_call(self):
        resolve, _, _ = make_world()
        seen = []
        adapter, _ = make_adapter(resolve, process_check=lambda: (
            seen.append(1) or False))
        resolve.calls.clear()
        self.assertIs(adapter.resolve_process_running(), False)
        self.assertEqual(resolve.calls, [])
        self.assertEqual(seen, [1])

    def test_a_held_quit_holds_only_the_worker(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve, process_check=lambda: True)
        gate = threading.Event()
        resolve.quit_gate = gate
        worker = ResolveWorker(adapter)
        worker.start()
        try:
            future = worker.submit("close_resolve")
            for _ in range(200):
                if worker.current_job == "close_resolve" and \
                        "Quit" in names(resolve):
                    break
                threading.Event().wait(0.01)
            self.assertFalse(future.done())
            # another thread still gets an answer
            self.assertTrue(adapter.resolve_process_running())
            gate.set()
            self.assertTrue(future.result(5).closed)
        finally:
            gate.set()
            worker.stop()


if __name__ == "__main__":
    unittest.main()
