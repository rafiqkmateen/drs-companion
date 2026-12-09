"""0.4.17: the small leftovers (items 12, 15a, 15e, 32, 33, 34).

12: a new start that finds a silent copy asks that copy's helper whether
DRS's window answers; only a clear "busy" leaves the question out.
15a: the helper never removes a newer helper's record.
15e: web\\photos.py no longer imports what it does not use.
32, 33: End DRS ends each copy in the list just read, one by one.
34: the helper reads a refused request's body before it replies.
Nothing here ends a real process: taskkill is never run for real.
"""

import io
import json
import os
import socket
import types
import unittest
from unittest import mock

from drs_companion import __main__ as entry
from drs_companion import rescue, startup
from tests.helpers import PROJECT_DIR, TempDir
from tests.test_044_rescue import ORIGIN, TOKEN, Clock


# ----- 12: a busy DRS is not offered the close --------------------------

class BusyTakeOverTests(unittest.TestCase):
    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.record = os.path.join(self.root, "helper.json")
        with open(self.record, "w", encoding="utf-8") as handle:
            json.dump({"helper_port": 4000, "token": TOKEN,
                       "companion_port": 5555, "companion_pid": 1}, handle)
        self.asked, self.sent = [], []

    def take_over(self, window):
        def helper(port, token, companion, do, timeout=5.0):
            self.sent.append(do)
            if do == "silent":
                return {"ok": True, "silent": True}
            if do == "drs_window":
                return window
            if do == "close_companion":
                return {"ok": True}
            raise AssertionError(do)

        def ask(text):
            self.asked.append(text)
            return False
        with mock.patch.object(rescue, "ask_helper", helper):
            return rescue.take_over(self.record, ask, lambda: True)

    def test_a_busy_window_gives_no_question(self):
        self.assertEqual(self.take_over({"ok": True, "busy": True,
                                         "crashed": False}), "busy")
        self.assertEqual(self.asked, [])
        self.assertNotIn("close_companion", self.sent)

    def test_anything_but_a_clear_busy_asks_as_now(self):
        for window in (None, {}, {"ok": True, "busy": False},
                       {"ok": True, "busy": "yes"}, {"ok": False},
                       {"ok": True, "busy": False, "crashed": True}):
            with self.subTest(window=window):
                self.asked = []
                self.assertEqual(self.take_over(window), "declined")
                self.assertEqual(len(self.asked), 1)

    def test_the_window_is_asked_only_after_silence(self):
        def helper(port, token, companion, do, timeout=5.0):
            self.sent.append(do)
            return {"ok": True, "silent": False}
        with mock.patch.object(rescue, "ask_helper", helper):
            self.assertIsNone(rescue.take_over(self.record, self.fail,
                                               lambda: True))
        self.assertEqual(self.sent, ["silent"])

    def test_busy_words_say_pause_error_box_and_close_drs(self):
        words = rescue.BUSY_TAKE_OVER
        for wanted in ("busy", "playing", "error box", "Pause",
                       "close DRS"):
            self.assertIn(wanted, words)


class MainBusyTests(unittest.TestCase):
    def setUp(self):
        self.alerts, self.ran = [], []
        patcher = mock.patch.object(
            entry, "main_web",
            lambda flags, **kw: self.ran.append(flags) or 0)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(lambda: startup._HELD.clear())

    def test_busy_starts_nothing_and_says_why(self):
        code = entry.main(["--no-window"], alert=self.alerts.append,
                          lock=lambda: False, takeover=lambda: "busy")
        self.assertEqual(code, 1)
        self.assertEqual(self.ran, [])
        self.assertEqual(self.alerts, [rescue.BUSY_TAKE_OVER])


# ----- 15a: a newer helper's record is never removed --------------------

class RecordRaceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.path = os.path.join(self.root, "helper.json")
        self.mine = {"helper_port": 2, "token": "m" * 32,
                     "companion_port": 3, "companion_pid": 4}
        self.newer = {"helper_port": 5, "token": "n" * 32,
                      "companion_port": 6, "companion_pid": 7}
        rescue._write_record(self.path, self.mine)

    def read(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                return json.load(handle)
        except OSError:
            return None

    def test_own_record_is_removed(self):
        rescue._remove_record(self.path, self.mine["token"])
        self.assertIsNone(self.read())
        self.assertEqual(os.listdir(self.root), [])

    def test_a_newer_record_written_during_the_removal_stays(self):
        # The take-over: the new helper writes its record just as the old
        # one, having found its own, removes it.
        real_remove = os.remove

        def racing_remove(path):
            rescue._write_record(self.path, self.newer)
            real_remove(path)
        with mock.patch.object(rescue.os, "remove", racing_remove):
            rescue._remove_record(self.path, self.mine["token"])
        self.assertEqual(self.read(), self.newer)
        self.assertEqual(os.listdir(self.root), ["helper.json"])

    def test_someone_elses_record_is_put_back(self):
        rescue._write_record(self.path, self.newer)
        rescue._remove_record(self.path, self.mine["token"])
        self.assertEqual(self.read(), self.newer)
        self.assertEqual(os.listdir(self.root), ["helper.json"])

    def test_a_start_in_the_moment_with_no_record_says_running(self):
        # Accepted: while the record is checked aside there is none, so a
        # start at that moment says Companion is already running.
        seen = []
        real_remove = os.remove

        def look_then_remove(path):
            seen.append(rescue.take_over(self.path, self.fail,
                                         lambda: True))
            real_remove(path)
        with mock.patch.object(rescue.os, "remove", look_then_remove):
            rescue._remove_record(self.path, self.mine["token"])
        self.assertEqual(seen, [None])

    def test_no_record_raises_nothing(self):
        os.remove(self.path)
        rescue._remove_record(self.path, self.mine["token"])
        self.assertEqual(os.listdir(self.root), [])


# ----- 15e: no unused import -------------------------------------------

class UnusedImportTests(unittest.TestCase):
    def test_photos_screen_imports_only_what_it_uses(self):
        with open(os.path.join(PROJECT_DIR, "drs_companion", "web",
                               "photos.py"), encoding="utf-8") as handle:
            source = handle.read()
        self.assertNotIn("PhotoRefused", source)


# ----- 32, 33: each copy in the list just read --------------------------

class EndEachCopyTests(unittest.TestCase):
    def run_end(self, copies, codes=None):
        ran = []
        codes = dict(codes or {})

        def fake_run(command, **_kwargs):
            ran.append(command[1:])
            pid = command[-1] if "/PID" in command else "all"
            return types.SimpleNamespace(returncode=codes.get(pid, 0))
        with mock.patch.object(rescue.subprocess, "run", fake_run):
            answer = rescue.end_drs(env={}, copies=copies)
        return ran, answer

    def test_each_copy_is_ended_on_its_own(self):
        ran, answer = self.run_end(lambda: [(11, False), (33, False)])
        self.assertEqual(ran, [["/F", "/PID", "11"], ["/F", "/PID", "33"]])
        self.assertEqual(answer, (True, rescue.ENDED))

    def test_ended_if_any_was_ended(self):
        # One copy exits by itself just before: the other was ended.
        ran, answer = self.run_end(lambda: [(11, False), (33, False)],
                                   {"11": rescue.TASKKILL_NOT_FOUND})
        self.assertEqual(len(ran), 2)
        self.assertEqual(answer, (True, rescue.ENDED))

    def test_none_found_says_not_running(self):
        _, answer = self.run_end(lambda: [(11, False)],
                                 {"11": rescue.TASKKILL_NOT_FOUND})
        self.assertEqual(answer, (False, rescue.NOT_RUNNING))

    def test_a_failure_says_not_ended(self):
        _, answer = self.run_end(lambda: [(11, False)], {"11": 1})
        self.assertEqual(answer, (False, rescue.NOT_ENDED))

    def test_only_the_list_just_read_is_ended(self):
        # A report window that opens afterwards is not in the list, and
        # no "every Resolve.exe" command is sent.
        ran, _ = self.run_end(lambda: [(11, False)])
        self.assertEqual(ran, [["/F", "/PID", "11"]])

    def test_report_spared(self):
        ran, answer = self.run_end(lambda: [(11, False), (22, True)])
        self.assertEqual(ran, [["/F", "/PID", "11"]])
        self.assertTrue(answer[0])

    def test_an_empty_list_ends_nothing(self):
        ran, answer = self.run_end(lambda: [])
        self.assertEqual((ran, answer), ([], (False, rescue.NOT_RUNNING)))

    def test_an_unreadable_list_ends_every_resolve_as_now(self):
        def broken():
            raise OSError("no list")
        ran, answer = self.run_end(broken)
        self.assertEqual(ran, [["/F", "/IM", "Resolve.exe"]])
        self.assertEqual(answer, (True, rescue.ENDED))

    def test_taskkill_that_cannot_run_says_not_ended(self):
        with mock.patch.object(rescue.subprocess, "run",
                               side_effect=OSError("gone")):
            self.assertEqual(rescue.end_drs(env={}, copies=lambda: [(5,
                                                                    False)]),
                             (False, rescue.NOT_ENDED))


# ----- 34: a refused request's body is read first -----------------------

class DrainTests(unittest.TestCase):
    def handler(self, method, body, length=None, origin=ORIGIN, host=None):
        """A RescueHandler run on bytes in memory (no socket)."""
        server = types.SimpleNamespace(port=4000, token=TOKEN,
                                       origins={ORIGIN})
        handler = rescue.RescueHandler.__new__(rescue.RescueHandler)
        handler.server = server
        handler.rfile = io.BytesIO(body)
        handler.wfile = io.BytesIO()
        handler.request_version = "HTTP/1.1"
        handler.requestline = "%s / HTTP/1.1" % method
        handler.command = method
        handler.client_address = ("127.0.0.1", 1)
        handler.close_connection = False
        headers = {"Host": host or "127.0.0.1:4000",
                   "Content-Length": str(len(body) if length is None
                                         else length)}
        if origin:
            headers["Origin"] = origin
        handler.headers = headers
        getattr(handler, "do_" + method)()
        return handler

    def test_a_refused_verb_reads_its_body(self):
        body = json.dumps({"token": TOKEN, "do": "end_drs"}).encode()
        for verb in ("GET", "PUT", "DELETE", "PATCH", "OPTIONS"):
            with self.subTest(verb=verb):
                got = self.handler(verb, body)
                self.assertEqual(got.rfile.tell(), len(body))
                self.assertIn(b" 405 ", got.wfile.getvalue())

    def test_a_wrong_host_or_origin_reads_its_body(self):
        body = b'{"do": "end_drs"}'
        for kw in ({"host": "evil:1"}, {"origin": "http://evil"}):
            with self.subTest(**kw):
                got = self.handler("POST", body, **kw)
                self.assertEqual(got.rfile.tell(), len(body))
                self.assertIn(b" 403 ", got.wfile.getvalue())

    def test_the_read_has_the_same_limit(self):
        body = b"x" * (16 * rescue.MAX_BODY + 1)
        got = self.handler("GET", body)
        self.assertEqual(got.rfile.tell(), 0)

    def test_a_body_that_never_comes_still_gets_a_reply(self):
        class Slow(io.BytesIO):
            def read(self, *args):
                raise socket.timeout("timed out")
        got = self.handler("GET", b"")
        got.rfile = Slow()
        got.headers["Content-Length"] = "10"
        got.wfile = io.BytesIO()
        got.do_GET()
        self.assertIn(b" 405 ", got.wfile.getvalue())


class DrainRepeatedTests(unittest.TestCase):
    """The case that failed once with error 10053, many times over."""

    def test_refused_verbs_with_a_body_never_reset(self):
        from tests.test_044_rescue import post
        server = rescue.RescueServer(
            TOKEN, 5555, end_drs=self.fail, close_companion=self.fail,
            silent=25, clock=Clock(), handler_timeout=2)
        server.start()
        self.addCleanup(server.stop)
        for round_ in range(60):
            for verb in ("GET", "OPTIONS", "PUT", "DELETE", "PATCH"):
                status, _, _ = post(server.port,
                                    {"token": TOKEN, "do": "end_drs"},
                                    method=verb)
                self.assertEqual(status, 405, (round_, verb))


if __name__ == "__main__":
    unittest.main()
