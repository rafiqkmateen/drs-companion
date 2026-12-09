"""0.4.8: the DRS version block, the newer-Companion notice, a public copy.

Fake DRS only: no real DRS is touched, and nothing here reaches the
internet (every newer-version request is answered by a stand-in).
"""

import http.client
import io
import json
import os
import re
import threading
import time
import unittest
import urllib.error
from unittest import mock

from drs_companion import __main__ as entry
from drs_companion import __version__, newer, startup
from drs_companion.__main__ import build_web
from drs_companion.adapter import worker as worker_module
from drs_companion.logic import requirements as req
from drs_companion.logic import settings as settings_logic
from drs_companion.testing import demo
from drs_companion.web import controller as wc
from drs_companion.web import launch
from drs_companion.web.server import CompanionServer
from tests.fake_world import ENV, LogSink, make_world
from tests.helpers import PROJECT_DIR, TempDir
from tests.test_connect_notice import page_has

IDENTITY = {("Resolve", "GetProductName"), ("Resolve", "GetVersionString"),
            ("Resolve", "IsStudio")}
FREE = "DaVinci Resolve"
NEEDED = "DaVinci Resolve Studio 21.2 or newer"
# The two agreed addresses, written out here as well (R2).
API = (
    "https://api.github.com/repos/rafiqkmateen/drs-companion/releases/latest")
PAGE = "https://github.com/rafiqkmateen/drs-companion/releases/latest"


def only_identity(resolve):
    """The DRS calls made that are not product, version or Studio."""
    return [c for c in resolve.calls if (c[0], c[1]) not in IDENTITY]


def raising(*args, **kwargs):
    raise RuntimeError("no answer")


# ----- the rule itself -------------------------------------------------

class RuleTests(unittest.TestCase):
    def test_version_numbers_are_compared_as_numbers(self):
        self.assertEqual(req.version_numbers("21.2.1.7"), (21, 2))
        self.assertEqual(req.version_numbers("21.10"), (21, 10))
        for bad in ("", "abc", "21", "21.x.1", None, 21.2, " ", "v21.2"):
            with self.subTest(bad=bad):
                self.assertIsNone(req.version_numbers(bad))

    def test_studio_21_2_or_newer_qualifies(self):
        for version in ("21.2", "21.2.0.6", "21.2.1.7", "21.10.0", "22.0",
                        "30.0.0.1"):
            with self.subTest(version=version):
                self.assertTrue(req.drs_qualifies(version, True))

    def test_anything_else_does_not(self):
        cases = [("21.1.3.5", True), ("20.9", True), ("2.12", True),
                 ("21.2.1.7", False), ("", True), ("abc", True),
                 ("21.2.1.7", None), ("21.2.1.7", 1), ("21.2.1.7", "yes"),
                 (None, True)]
        for version, studio in cases:
            with self.subTest(version=version, studio=studio):
                self.assertFalse(req.drs_qualifies(version, studio))

    def test_have_text_says_what_they_have_plainly(self):
        self.assertEqual(req.have_text(FREE, "20.2.1", False),
                         "DaVinci Resolve 20.2.1 (the free version, not "
                         "Studio)")
        self.assertEqual(req.have_text("DaVinci Resolve Studio", "21.1.3.5",
                                       True),
                         "DaVinci Resolve Studio 21.1.3.5")
        unread = req.have_text("", "", None)
        self.assertIn("did not say", unread)
        self.assertIn("did not say which version",
                      req.have_text("", "", True))
        self.assertIn("whether it is Studio",
                      req.have_text("", "21.2.1.7", None))

    def test_needed_text(self):
        self.assertEqual(req.NEEDED_TEXT, NEEDED)


# ----- the adapter reads only product, version and Studio -------------

class AdapterBlockTests(unittest.TestCase):
    def adapter(self, resolve):
        from drs_companion.adapter.resolve_adapter import ResolveAdapter
        from drs_companion.testing import fake_resolve as fk
        log = LogSink()
        return ResolveAdapter(script_module=fk.FakeScriptModule(resolve),
                              env=ENV, log=log, file_size=lambda p: None,
                              process_check=lambda: True), log

    def blocked_world(self, product="DaVinci Resolve Studio",
                      version="21.2.0.6", failures=None):
        resolve, _, _ = make_world()
        resolve.product, resolve.version = product, version
        resolve.failures.update(failures or {})
        return resolve

    def test_qualifying_drs_connects_as_before(self):
        for version in ("21.2.0.6", "21.2.1.7", "22.0"):
            with self.subTest(version=version):
                resolve = self.blocked_world(version=version)
                adapter, _ = self.adapter(resolve)
                status = adapter.connect()
                self.assertTrue(status.connected)
                self.assertFalse(status.blocked)

    def test_each_kind_of_drs_that_does_not_qualify_is_blocked(self):
        cases = {"free": dict(product=FREE),
                 "old": dict(version="21.1.3.5"),
                 "blank version": dict(version=""),
                 "odd version": dict(version="abc"),
                 "version read fails": dict(failures={
                     "Resolve.GetVersionString": raising}),
                 "studio read fails": dict(failures={
                     "Resolve.IsStudio": raising}),
                 "studio not a yes": dict(failures={
                     "Resolve.IsStudio": 1}),
                 "version not text": dict(failures={
                     "Resolve.GetVersionString": None})}
        for name, world in cases.items():
            with self.subTest(name):
                resolve = self.blocked_world(**world)
                adapter, _ = self.adapter(resolve)
                status = adapter.connect()
                self.assertFalse(status.connected)
                self.assertTrue(status.blocked)
                self.assertTrue(status.have)
                self.assertEqual(only_identity(resolve), [])
                # No link is kept: every other job is refused, unasked.
                self.assertFalse(adapter.status().connected)
                with self.assertRaises(Exception):
                    adapter.list_clips()
                self.assertEqual(only_identity(resolve), [])

    def test_quiet_look_while_blocked_reads_only_the_three(self):
        resolve = self.blocked_world(version="21.1.3.5")
        adapter, log = self.adapter(resolve)
        adapter.connect()
        lines = len(log.texts())
        for _ in range(3):
            self.assertEqual(adapter.peek(), ("blocked",))
        self.assertEqual(only_identity(resolve), [])
        self.assertEqual(len(log.texts()), lines)  # quiet: nothing said
        resolve.version = "21.2.1.7"
        self.assertEqual(adapter.peek(), ("answering",))
        self.assertTrue(adapter.connect().connected)

    def test_a_passing_glitch_heals_on_the_next_look(self):
        resolve = self.blocked_world(failures={
            "Resolve.GetVersionString": raising})
        adapter, _ = self.adapter(resolve)
        self.assertTrue(adapter.connect().blocked)
        del resolve.failures["Resolve.GetVersionString"]
        self.assertEqual(adapter.peek(), ("answering",))

    def test_the_free_version_is_blocked_not_only_flagged(self):
        resolve = self.blocked_world(product=FREE)
        adapter, log = self.adapter(resolve)
        status = adapter.connect()
        self.assertTrue(status.blocked)
        self.assertFalse(status.connected)
        self.assertFalse(any("Connected to" in t for t in log.texts()))


# ----- the controller ---------------------------------------------------

class ControllerCase(unittest.TestCase):
    version = "21.1.3.5"
    product = "DaVinci Resolve Studio"
    auto_watch = False

    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        if self.auto_watch:
            for module, name, value in (
                    (worker_module, "IDLE_SECONDS", 0.02),
                    (wc, "WATCH_POLL_SECONDS", 0.02)):
                self.addCleanup(setattr, module, name,
                                getattr(module, name))
                setattr(module, name, value)
        self.places = startup.Places.sandbox(self.root)
        self.resolve = demo.build_resolve()
        self.resolve.version, self.resolve.product = self.version, \
            self.product
        self.prepare()
        del self.resolve.calls[:]  # the practice world's own setting up
        self.c = build_web(self.places, demo=self.resolve,
                           start_worker=False, auto_watch=self.auto_watch)
        self.addCleanup(self.c.shutdown)
        self.c.first_start = False
        self.c.begin()
        self.assertTrue(self.c.wait_idle())

    def prepare(self):
        """Change the fake DRS before the first connect."""

    def until(self, check, seconds=10):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.c.pump()
            if check():
                return True
            time.sleep(0.02)
        return False

    def act(self, name, **args):
        result = self.c.action(name, args)
        self.c.wait_idle()
        return result


class ControllerBlockTests(ControllerCase):
    def test_the_first_connect_shows_the_blocked_card(self):
        state = self.c.state()
        self.assertFalse(state["connected"])
        self.assertEqual(state["blocked"]["needed"], NEEDED)
        self.assertIn("21.1.3.5", state["blocked"]["have"])
        self.assertTrue(self.c.blocked)
        self.assertEqual(only_identity(self.resolve), [])

    def test_every_action_is_refused_except_check_again_and_close(self):
        names = sorted(n[3:] for n in dir(self.c) if n.startswith("do_"))
        names += ["photo_import", "photo_export", "photo_tick",
                  "photo_browse_folder", "photo_album_only", "nonsense"]
        config = self.places.config_path
        before = os.path.getmtime(config) if os.path.exists(config) else None
        for name in names:
            if name in ("refresh", "quit"):
                continue
            with self.subTest(name):
                ok, error = self.c.action(name, {})
                self.assertFalse(ok)
                self.assertIn("21.2", error)
        self.c.wait_idle()
        self.assertEqual(only_identity(self.resolve), [])
        after = os.path.getmtime(config) if os.path.exists(config) else None
        self.assertEqual(before, after)  # nothing saved either

    def test_try_again_checks_again_and_stays_blocked(self):
        self.assertEqual(self.act("refresh"), (True, None))
        self.assertTrue(self.c.state()["blocked"])
        self.assertEqual(only_identity(self.resolve), [])

    def test_try_again_clears_it_once_drs_qualifies(self):
        self.resolve.version = "21.2.1.7"
        self.assertEqual(self.act("refresh"), (True, None))
        state = self.c.state()
        self.assertIsNone(state["blocked"])
        self.assertTrue(state["connected"])

    def test_close_companion_still_works(self):
        self.assertEqual(self.c.action("quit", {}), (True, None))
        self.assertTrue(self.c.stopping.is_set())

    def test_the_block_is_said_once(self):
        self.act("refresh")
        self.act("refresh")
        said = [line["text"] for line in self.c.state()["log"]
                if "21.2 or newer" in line["text"]]
        self.assertEqual(len(said), 1)

    def test_an_open_projects_list_is_not_left_over_the_card(self):
        self.c._projects_shown = True
        self.assertIsNone(self.c.state()["projects"])

    def test_no_newer_notice_on_the_blocked_screen(self):
        self.c.newer_version = "9.9.9"
        self.assertIsNone(self.c.state()["newer"]["version"])


class FreeVersionControllerTests(ControllerCase):
    version = "21.2.1.7"
    product = FREE

    def test_free_version_is_blocked(self):
        state = self.c.state()
        self.assertIn("not Studio", state["blocked"]["have"])
        self.assertEqual(only_identity(self.resolve), [])


class UnreadableControllerTests(ControllerCase):
    version = "21.2.1.7"
    auto_watch = True

    def prepare(self):
        self.resolve.failures["Resolve.GetVersionString"] = raising

    def test_unreadable_blocks_then_heals_by_itself(self):
        state = self.c.state()
        self.assertTrue(state["blocked"]["unread"])
        self.assertEqual(only_identity(self.resolve), [])
        time.sleep(0.3)  # several quiet looks, still blocked
        self.c.pump()
        self.assertTrue(self.c.blocked)
        self.assertEqual(only_identity(self.resolve), [])
        del self.resolve.failures["Resolve.GetVersionString"]
        self.assertTrue(self.until(lambda: self.c.state()["connected"]))
        self.assertIsNone(self.c.state()["blocked"])

    def test_the_watch_keeps_looking_past_the_retry_window(self):
        self.c._auto_until = None
        self.c.pump()
        del self.resolve.failures["Resolve.GetVersionString"]
        self.assertTrue(self.until(lambda: self.c.state()["connected"]))


class OldDrsWatchTests(ControllerCase):
    auto_watch = True

    def test_quiet_watch_never_floods_the_activity_list(self):
        time.sleep(0.4)
        self.c.pump()
        said = [line["text"] for line in self.c.state()["log"]
                if "21.2 or newer" in line["text"]]
        self.assertEqual(len(said), 1)
        self.assertEqual(only_identity(self.resolve), [])

    def test_clears_by_itself_when_a_qualifying_drs_is_there(self):
        self.resolve.version = "21.2.1.7"
        self.assertTrue(self.until(lambda: self.c.state()["connected"]))


class LaunchThenBlockedTests(ControllerCase):
    auto_watch = True

    def prepare(self):
        self.resolve.has_quit = True  # the practice DRS is closed

    def test_after_launch_drs_the_check_runs(self):
        self.assertIsNone(self.c.state()["blocked"])
        self.assertEqual(self.c.action("launch_resolve", {}), (True, None))
        self.assertTrue(self.until(lambda: self.c.state()["blocked"]))
        self.assertEqual(only_identity(self.resolve), [])


class LostThenBlockedTests(ControllerCase):
    version = "21.2.0.6"
    auto_watch = True

    def test_after_a_lost_connection_the_check_runs(self):
        self.assertTrue(self.c.state()["connected"])
        before = len(self.resolve.calls)
        self.resolve.version = "20.1"
        self.resolve.failures["Resolve.GetProjectManager"] = None
        self.assertTrue(self.until(lambda: self.c.state()["blocked"]))
        later = self.resolve.calls[before:]
        blocked_at = max(i for i, c in enumerate(later)
                         if c[1] == "GetVersionString")
        self.assertEqual(only_identity_list(later[blocked_at:]), [])


def only_identity_list(calls):
    return [c for c in calls if (c[0], c[1]) not in IDENTITY]


# ----- the server refuses too ------------------------------------------

class BlockedController:
    def __init__(self):
        self.stopping = threading.Event()
        self.busy = False
        self.blocked = True
        self.calls = []

    def state(self):
        return {"connected": False, "blocked": {"needed": NEEDED}}

    def action(self, name, args):
        self.calls.append(name)
        return True, None

    def thumb(self, thumb_id):
        return b"\x89PNG"

    def can_quit(self):
        return True


class ServerBlockTests(unittest.TestCase):
    def setUp(self):
        self.controller = BlockedController()
        self.server = CompanionServer(self.controller)
        self.addCleanup(self.server.server_close)
        self.server.start()
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.port,
                                          timeout=5)
        headers = {"Host": "127.0.0.1:%d" % self.server.port,
                   "X-DRS-Token": self.server.token}
        if body is not None:
            body = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=body, headers=headers)
        reply = conn.getresponse()
        data = reply.read()
        conn.close()
        return reply.status, data

    def test_only_check_again_and_close_reach_the_controller(self):
        for name in ("build", "launch_resolve", "photo_export",
                     "set_update_check", "open_guide"):
            status, data = self.request("POST", "/api/action",
                                        {"name": name, "args": {}})
            reply = json.loads(data)
            self.assertFalse(reply["ok"], name)
            self.assertIn("21.2", reply["error"])
        self.assertEqual(self.controller.calls, [])
        for name in ("refresh", "quit"):
            self.request("POST", "/api/action", {"name": name})
        self.assertEqual(self.controller.calls, ["refresh", "quit"])

    def test_state_still_answers_and_pictures_do_not(self):
        self.assertEqual(self.request("GET", "/api/state")[0], 200)
        self.assertEqual(self.request("GET", "/api/thumb/0-1")[0], 404)


# ----- the newer-Companion check ---------------------------------------

class Reply(io.BytesIO):
    def __init__(self, body, status=200):
        super().__init__(body)
        self.status = status
        self.read_sizes = []

    def read(self, size=-1):
        self.read_sizes.append(size)
        return super().read(size)


class FetchTests(unittest.TestCase):
    def fetch(self, answer):
        seen = {}

        def open_url(request, timeout=None):
            seen["request"], seen["timeout"] = request, timeout
            if isinstance(answer, Exception):
                raise answer
            seen["reply"] = answer
            return answer
        return newer.fetch_latest_tag(open_url=open_url), seen

    def test_the_one_request_is_exactly_as_agreed(self):
        tag, seen = self.fetch(Reply(b'{"tag_name": "v0.4.9"}'))
        self.assertEqual(tag, "v0.4.9")
        request = seen["request"]
        self.assertEqual(request.full_url, API)
        self.assertNotIn("?", request.full_url)
        self.assertEqual(request.get_method(), "GET")
        self.assertIsNone(request.data)
        self.assertEqual(request.get_header("User-agent"), "DRS-Companion")
        self.assertEqual(seen["timeout"], 5)
        self.assertEqual(seen["reply"].read_sizes, [1024 * 1024 + 1])

    def test_every_failure_is_silent(self):
        answers = [urllib.error.URLError("no internet"),
                   urllib.error.HTTPError(newer.RELEASES_API, 404,
                                          "Not Found", {}, None),
                   OSError("socket"), ValueError("odd"),
                   Reply(b"not json"), Reply(b"[1, 2]"),
                   Reply(b'{"tag_name": 5}'), Reply(b"{}"),
                   Reply(b'{"tag_name": "v1.0.0"}', status=203),
                   Reply(b'{"tag_name": "v1.0.0"}' + b" " * (1024 * 1024))]
        for answer in answers:
            with self.subTest(answer=answer):
                self.assertIsNone(self.fetch(answer)[0])

    def test_redirects_are_not_followed(self):
        handler = newer._NoRedirect()
        self.assertIsNone(handler.redirect_request(
            None, None, 301, "Moved", {}, "https://example.com/"))

    def test_the_page_address_is_fixed(self):
        self.assertEqual(newer.RELEASES_PAGE, PAGE)


class NewerTagTests(unittest.TestCase):
    def test_only_a_strictly_newer_exact_tag_counts(self):
        self.assertEqual(req.newer_version("v0.4.9", "0.4.8"), "0.4.9")
        self.assertEqual(req.newer_version("v0.10.0", "0.4.8"), "0.10.0")
        self.assertEqual(req.newer_version("v1.0.0", "0.4.8"), "1.0.0")
        for tag in ("v0.4.8", "v0.4.7", "0.4.9", "v0.4.9-beta", "v0.4",
                    "v0.4.9.1", " v0.4.9", "v0.4.9\n", "", None, 49,
                    "V0.4.9", "v0.4.9x", "v1" + "0" * 40 + ".0.0"):
            with self.subTest(tag=tag):
                self.assertIsNone(req.newer_version(tag, "0.4.8"))


class NewerControllerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.places = startup.Places.sandbox(self.root)
        self.asked = []
        self.answer = "v9.0.0"

    def start(self, fetch=True, on=True):
        if not on:
            settings_logic.save_settings(
                self.places.config_path,
                settings_logic.Settings(update_check=False))
        c = build_web(self.places, demo=demo.build_resolve(),
                      start_worker=False)
        self.addCleanup(c.shutdown)
        self.opened = []
        c.opener = self.opened.append
        c.first_start = False
        if fetch:
            c._newer_fetch = self.fetch
        c.begin()
        self.assertTrue(c.wait_idle())
        self.c = c
        return c

    def fetch(self):
        self.asked.append(threading.get_ident())
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def until(self, check):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            self.c.pump()
            if check():
                return True
            time.sleep(0.02)
        return False

    def test_tests_and_practice_never_ask(self):
        c = self.start(fetch=False)
        self.assertIsNone(c._newer_fetch)
        self.assertIsNone(c.state()["newer"]["version"])

    def test_one_request_per_start_off_the_drs_worker(self):
        c = self.start()
        self.assertTrue(self.until(
            lambda: c.state()["newer"]["version"] == "9.0.0"))
        self.assertEqual(len(self.asked), 1)
        self.assertNotIn(self.asked[0], (threading.get_ident(),
                                         c.worker.thread_ident))
        c.action("refresh", {})
        c.wait_idle()
        c.begin()
        self.assertEqual(len(self.asked), 1)

    def test_nothing_newer_or_a_failure_shows_and_says_nothing(self):
        for answer in ("v" + __version__, None, RuntimeError("down")):
            with self.subTest(answer=answer):
                self.answer, self.asked = answer, []
                c = self.start()
                self.assertTrue(self.until(lambda: self.asked))
                time.sleep(0.05)
                state = c.state()
                self.assertIsNone(state["newer"]["version"])
                self.assertFalse(any("newer" in line["text"].lower()
                                     for line in state["log"]))

    def test_switched_off_means_no_request_and_no_notice(self):
        c = self.start(on=False)
        time.sleep(0.05)
        c.pump()
        self.assertEqual(self.asked, [])
        self.assertFalse(c.state()["newer"]["on"])

    def test_the_box_saves_the_choice_and_hides_the_notice(self):
        c = self.start()
        self.assertTrue(self.until(lambda: c.state()["newer"]["version"]))
        self.assertEqual(c.action("set_update_check", {"on": False}),
                         (True, None))
        self.assertIsNone(c.state()["newer"]["version"])
        saved, _ = settings_logic.load_settings(self.places.config_path)
        self.assertFalse(saved.update_check)

    def test_the_link_opens_only_the_fixed_address(self):
        c = self.start()
        self.assertTrue(self.until(lambda: c.state()["newer"]["version"]))
        self.assertEqual(c.action("open_newer", {}), (True, None))
        self.assertEqual(self.opened, [newer.RELEASES_PAGE])

    def test_the_link_does_nothing_with_no_newer_version(self):
        c = self.start(fetch=False)
        ok, _ = c.action("open_newer", {})
        self.assertFalse(ok)
        self.assertEqual(self.opened, [])


class NewerWiringTests(unittest.TestCase):
    def start(self, flags):
        with TempDir() as root, \
                mock.patch.object(entry, "APP_FOLDER", root), \
                mock.patch.object(entry, "build_web") as build, \
                mock.patch("tempfile.mkdtemp", return_value=root), \
                mock.patch("drs_companion.testing.demo."
                           "start_photo_preload"), \
                mock.patch.object(launch, "find_browser",
                                  return_value=r"C:\b.exe"), \
                mock.patch.object(launch, "run", return_value=0):
            startup.save_browser(root, "edge")
            entry.main_web(flags, alert=lambda text: None)
        return build.return_value

    def test_only_the_real_start_gets_the_request(self):
        self.assertIs(self.start([])._newer_fetch, newer.fetch_latest_tag)
        self.assertIsNot(self.start(["--demo"])._newer_fetch,
                         newer.fetch_latest_tag)

    def test_check_and_the_rescue_helper_never_ask(self):
        for name in ("rescue.py", "startup.py", "winprobe.py"):
            with open(os.path.join(PROJECT_DIR, "drs_companion", name),
                      encoding="utf-8") as handle:
                text = handle.read()
            self.assertNotIn("newer", text.split('"""', 2)[-1], name)
            self.assertNotIn("urllib", text, name)


class SettingTests(unittest.TestCase):
    def test_on_by_default_and_checked_when_read(self):
        self.assertTrue(settings_logic.Settings().update_check)
        loaded, warnings = settings_logic.Settings.from_dict(
            {"update_check": False})
        self.assertFalse(loaded.update_check)
        self.assertEqual(warnings, [])
        loaded, warnings = settings_logic.Settings.from_dict(
            {"update_check": "no"})
        self.assertTrue(loaded.update_check)
        self.assertTrue(warnings)


# ----- the page ---------------------------------------------------------

class PageTests(unittest.TestCase):
    def test_blocked_card_has_what_is_needed_and_two_buttons(self):
        page_has(self, "function blockedCard(s)")
        page_has(self, "btn('Try again', () => act('refresh'), '', s.busy), "
                 "btn('Close Companion', closeCompanion, 'pri')")
        page_has(self, "'Needed: '")
        page_has(self, "'You have: '")

    def test_newer_notice_and_its_box(self):
        page_has(self, "act('open_newer')")
        page_has(self, "act('set_update_check', { on: !upOn })")
        page_has(self, "Check online for a newer Companion each time it "
                 "starts")

    def test_sample_states_for_the_pictures(self):
        for name in ("'blocked'", "'blockedunread'", "'newer'"):
            page_has(self, "hash === " + name)


# ----- ready for a public copy -----------------------------------------

class PublicCopyTests(unittest.TestCase):
    def files(self):
        for name in ("install-guide.md", "how-to-use.md"):
            yield os.path.join(PROJECT_DIR, "docs", name)
        for top in ("drs_companion", "tests"):
            for folder, subdirs, names in os.walk(os.path.join(PROJECT_DIR,
                                                               top)):
                subdirs[:] = [d for d in subdirs
                              if d not in ("__pycache__", "_work")]
                for name in names:
                    if name.endswith((".py", ".js", ".html", ".css")):
                        yield os.path.join(folder, name)

    def test_no_private_names_in_program_or_tests(self):
        words = [re.compile(r"(?<![a-z])" + "o" + "men" + r"(?![a-z])",
                            re.I),
                 re.compile("kha" + "dijah", re.I),
                 re.compile("backup" + " tool", re.I),
                 re.compile("hand" + "over", re.I),
                 re.compile("mat" + "een", re.I),
                 re.compile("raf" + "iq", re.I)]
        account = newer.RELEASES_API.split("/")[4]
        profile = os.environ.get("USERPROFILE") or os.path.expanduser("~")
        user = os.path.basename(profile.rstrip("\\/")).lower()
        # Path forms only: a user name may be an everyday word.
        home = re.compile(r"users[\\/]+" + re.escape(user) + r"(?!\w)")
        found = []
        for path in self.files():
            name = os.path.basename(path)
            with open(path, encoding="utf-8", errors="replace") as handle:
                text = handle.read()
            rest = text.replace(newer.RELEASES_API, "").replace(
                newer.RELEASES_PAGE, "").lower()
            for word in words:
                if word.search(rest) or word.search(name):
                    found.append("%s: %s" % (path, word.pattern))
            if account.lower() in rest:
                found.append("%s: account name" % path)
            if profile.lower() in rest or home.search(rest):
                found.append("%s: user folder" % path)
        self.assertEqual(found, [])


# ----- the version ------------------------------------------------------

class VersionTests(unittest.TestCase):
    def test_version_is_current(self):
        self.assertEqual(__version__, "0.4.19")
        with open(os.path.join(PROJECT_DIR, "installer", "DRS_Companion.iss"),
                  encoding="utf-8") as handle:
            self.assertIn('#define AppVersion "0.4.19"', handle.read())


# ----- the guides -------------------------------------------------------

class GuideTests(unittest.TestCase):
    def read(self, name):
        with open(os.path.join(PROJECT_DIR, "docs", name),
                  encoding="utf-8") as handle:
            return handle.read()

    def test_both_guides_tell_the_new_rules(self):
        for name in ("install-guide.md", "how-to-use.md"):
            with self.subTest(name):
                text = self.read(name)
                for wanted in ("21.2 or newer", "Studio", "goes online",
                               "Companion cannot be used with this DaVinci",
                               "Check online for a newer Companion",
                               "DRS_Companion_Setup_0.4.19.exe"):
                    self.assertTrue(wanted in text, wanted)
                self.assertFalse("tick" in text.lower(), "tick")


if __name__ == "__main__":
    unittest.main()
