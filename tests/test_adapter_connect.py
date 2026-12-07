"""Connecting, the status readout, launching Resolve and the worker thread.

On the fake Resolve.
"""

import threading
import unittest

from drs_companion.adapter import connection
from drs_companion.adapter.resolve_adapter import AdapterError, ResolveAdapter
from drs_companion.adapter.worker import ResolveWorker
from drs_companion.logic import paths
from drs_companion.logic.messages import SCRIPTING_STEPS
from drs_companion.testing import fake_resolve as fk
from tests.fake_world import ENV, LogSink, make_adapter, make_world


class ConnectTests(unittest.TestCase):
    def test_connected_status_readout(self):
        resolve, project, _ = make_world()
        adapter, log = make_adapter(resolve)
        status = adapter.status()
        self.assertTrue(status.connected)
        self.assertEqual(status.product, "DaVinci Resolve Studio")
        self.assertEqual(status.version, "21.2.0.6")
        self.assertTrue(status.studio)
        self.assertEqual(status.project, "City Weekend")
        self.assertEqual(status.timeline, "")
        self.assertEqual(status.clip_count, 2)
        self.assertTrue(any("Connected to DaVinci Resolve Studio 21.2.0.6"
                            in t for t in log.texts()))

    def test_timeline_name_in_readout(self):
        resolve, project, _ = make_world()
        project.media_pool.CreateEmptyTimeline("Timeline 1")
        adapter, _ = make_adapter(resolve)
        self.assertEqual(adapter.status().timeline, "Timeline 1")

    def test_cannot_connect_shows_the_scripting_steps(self):
        log = LogSink()
        adapter = ResolveAdapter(script_module=fk.FakeScriptModule(None),
                                 env=ENV, log=log,
                                 process_check=lambda: False)
        status = adapter.connect()
        self.assertFalse(status.connected)
        self.assertEqual(status.steps, SCRIPTING_STEPS)
        self.assertFalse(status.resolve_running)
        self.assertTrue(log.texts("warning"))

    def test_running_but_not_reachable(self):
        adapter = ResolveAdapter(script_module=fk.FakeScriptModule(None),
                                 env=ENV, log=LogSink(),
                                 process_check=lambda: True)
        status = adapter.connect()
        self.assertTrue(status.resolve_running)
        self.assertIn("scripting", status.message)

    def test_library_that_will_not_load_is_reported_plainly(self):
        def loader(env):
            raise ImportError("fusionscript.dll not found")

        adapter = ResolveAdapter(module_loader=loader, env=ENV, log=LogSink(),
                                 process_check=lambda: False)
        status = adapter.connect()
        self.assertFalse(status.connected)
        self.assertIn("fusionscript.dll not found", status.message)

    def test_no_open_project(self):
        resolve = fk.FakeResolve()
        adapter, _ = make_adapter(resolve)
        status = adapter.status()
        self.assertTrue(status.connected)
        self.assertEqual((status.project, status.clip_count), ("", 0))
        with self.assertRaises(AdapterError) as caught:
            adapter.list_clips()
        self.assertIn("Open a project", str(caught.exception))

    def test_calls_while_disconnected_say_so(self):
        adapter = ResolveAdapter(script_module=fk.FakeScriptModule(None),
                                 env=ENV, log=LogSink(),
                                 process_check=lambda: False)
        adapter.connect()
        with self.assertRaises(AdapterError) as caught:
            adapter.list_clips()
        self.assertIn("Not connected", str(caught.exception))

    def test_resolve_that_stops_answering_disconnects(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        resolve.failures["Resolve.GetProjectManager"] = None
        with self.assertRaises(AdapterError) as caught:
            adapter.list_clips()
        self.assertIn("stopped answering", str(caught.exception))
        self.assertFalse(adapter.status().connected)

    def test_app_error_is_reported_as_an_app_error(self):
        # A fault inside the app while Resolve still answers is told
        # truthfully, in plain words (the raw text goes to the log file
        # only), and the connection is kept.
        resolve, _, _ = make_world()
        adapter, log = make_adapter(resolve)

        def broken(item, **kwargs):
            raise ValueError("bad clip data")

        resolve.failures["MediaPoolItem.GetClipProperty"] = broken
        with self.assertRaises(AdapterError) as caught:
            adapter.list_clips()
        text = str(caught.exception)
        self.assertNotIn("bad clip data", text)
        self.assertNotIn("ValueError", text)
        self.assertIn("The app hit an error", text)
        self.assertIn("DRS_Companion.log", text)
        self.assertFalse(any("bad clip data" in t for t in log.texts()))
        self.assertNotIn("stopped answering", text)
        # status() reads clip types too, so the fault is taken away first.
        del resolve.failures["MediaPoolItem.GetClipProperty"]
        self.assertTrue(adapter.status().connected)
        self.assertFalse(any("Lost the connection" in t for t in log.texts()))

    def test_error_with_resolve_gone_is_a_lost_connection(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)

        def gone(item, **kwargs):
            resolve.failures["Resolve.GetProjectManager"] = None
            raise RuntimeError("pipe closed")

        resolve.failures["MediaPoolItem.GetClipProperty"] = gone
        with self.assertRaises(AdapterError) as caught:
            adapter.list_clips()
        self.assertIn("stopped answering", str(caught.exception))
        self.assertFalse(adapter.status().connected)

    def test_free_version_is_blocked(self):
        # Changed on purpose in 0.4.8: flagged before, blocked now.
        resolve = fk.FakeResolve(product="DaVinci Resolve")
        adapter, log = make_adapter(resolve)
        status = adapter.connect()
        self.assertTrue(status.blocked)
        self.assertFalse(status.connected)
        self.assertIn("not Studio", status.have)
        self.assertFalse(adapter.status().connected)


class LaunchTests(unittest.TestCase):
    def test_launch_starts_resolve_exe(self):
        started = []
        adapter = ResolveAdapter(script_module=fk.FakeScriptModule(None),
                                 env=ENV, log=LogSink(),
                                 starter=started.append,
                                 exists=lambda path: True)
        adapter.launch_resolve()
        self.assertEqual(started, [paths.resolve_executable(ENV)])
        self.assertTrue(started[0].endswith("Resolve.exe"))

    def test_missing_resolve_exe_is_plain_error(self):
        started = []
        adapter = ResolveAdapter(script_module=fk.FakeScriptModule(None),
                                 env=ENV, log=LogSink(),
                                 starter=started.append,
                                 exists=lambda path: False)
        with self.assertRaises(AdapterError) as caught:
            adapter.launch_resolve()
        self.assertIn("could not be found", str(caught.exception))
        self.assertEqual(started, [])

    def test_tasklist_parsing(self):
        self.assertTrue(connection.parse_tasklist(
            "Resolve.exe                  1234 Console    1  2,000,000 K"))
        self.assertFalse(connection.parse_tasklist(
            "INFO: No tasks are running which match the specified criteria."))


class WorkerTests(unittest.TestCase):
    def test_calls_run_on_the_one_worker_thread(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        worker = ResolveWorker(adapter)
        worker.start()
        try:
            clips = worker.submit("list_clips").result(timeout=10)
            self.assertEqual(len(clips), 2)
            ident = worker.submit("thread_ident").result(timeout=10)
            self.assertNotEqual(ident, threading.get_ident())
            self.assertEqual(ident, worker.thread_ident)
        finally:
            worker.stop()

    def test_window_thread_calls_are_refused_once_bound(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        worker = ResolveWorker(adapter)
        worker.start()
        try:
            with self.assertRaises(AdapterError) as caught:
                adapter.list_clips()
            self.assertIn("worker thread", str(caught.exception))
        finally:
            worker.stop()

    def test_errors_come_back_through_the_future(self):
        adapter = ResolveAdapter(script_module=fk.FakeScriptModule(None),
                                 env=ENV, log=LogSink(),
                                 process_check=lambda: False)
        worker = ResolveWorker(adapter)
        worker.start()
        try:
            future = worker.submit("list_clips")
            with self.assertRaises(AdapterError):
                future.result(timeout=10)
        finally:
            worker.stop()

    def test_busy_flag_reports_changes(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        changes = []
        worker = ResolveWorker(adapter, on_busy=changes.append)
        worker.start()
        try:
            worker.submit("list_clips").result(timeout=10)
        finally:
            worker.stop()
        self.assertEqual(changes[:2], [True, False])
        self.assertFalse(worker.busy)

    def test_unknown_job_is_refused(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        worker = ResolveWorker(adapter)
        with self.assertRaises(AdapterError):
            worker.submit("_private")


if __name__ == "__main__":
    unittest.main()
