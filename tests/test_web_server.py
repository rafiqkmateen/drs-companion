"""The web server's guards: token, Host, Origin, fixed files, body size."""

import http.client
import json
import os
import unittest

from drs_companion.web.launch import edge_command, should_stop
from drs_companion.web.server import MAX_BODY, CompanionServer
from tests.helpers import TempDir


class FakeController:
    def __init__(self):
        import threading
        self.stopping = threading.Event()
        self.busy = False
        self.calls = []

    def state(self):
        return {"connected": False}

    def action(self, name, args):
        self.calls.append((name, args))
        return True, None

    def thumb(self, thumb_id):
        return b"\x89PNG" if thumb_id == "0-1" else None

    def can_quit(self):
        return not self.busy


class WebServerTest(unittest.TestCase):

    def setUp(self):
        # Cleanups (last added runs first) run even when setUp fails, so
        # no file or folder is left in tests\_work.
        self._tmp = TempDir()
        static = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        for name in ("index.html", "app.css", "app.js"):
            with open(os.path.join(static, name), "w") as handle:
                handle.write(name)
        self.secret = os.path.join(os.path.dirname(static), "secret.txt")
        self.addCleanup(self._remove_secret)
        with open(self.secret, "w") as handle:
            handle.write("secret")
        self.controller = FakeController()
        self.server = CompanionServer(self.controller, static_dir=static)
        self.addCleanup(self.server.server_close)
        self.server.start()
        self.addCleanup(self.server.shutdown)
        self.host = "127.0.0.1:%d" % self.server.port

    def _remove_secret(self):
        if os.path.exists(self.secret):
            os.remove(self.secret)

    def request(self, method, path, body=None, headers=None, token=True):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.port,
                                          timeout=5)
        sent = {"Host": self.host}
        if token:
            sent["X-DRS-Token"] = self.server.token
        sent.update(headers or {})
        conn.request(method, path, body=body, headers=sent)
        response = conn.getresponse()
        data = response.read()
        conn.close()
        return response.status, data, response

    def test_binds_loopback(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_token_required(self):
        self.assertEqual(self.request("GET", "/api/state", token=False)[0],
                         403)
        self.assertEqual(self.request("GET", "/api/state", headers={
            "X-DRS-Token": "wrong"})[0], 403)
        status, data, _ = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data), {"connected": False})

    def test_query_token_only_for_page_files(self):
        t = "?t=" + self.server.token
        self.assertEqual(self.request("GET", "/" + t, token=False)[1],
                         b"index.html")
        self.assertEqual(self.request("GET", "/static/app.js" + t,
                                      token=False)[0], 200)
        self.assertEqual(self.request("GET", "/api/thumb/0-1" + t,
                                      token=False)[0], 200)
        self.assertEqual(self.request("GET", "/api/state" + t,
                                      token=False)[0], 403)

    def test_wrong_host_and_foreign_origin(self):
        self.assertEqual(self.request("GET", "/api/state", headers={
            "Host": "evil.example"})[0], 403)
        self.assertEqual(self.request("GET", "/api/state", headers={
            "Origin": "http://evil.example"})[0], 403)
        status, _, response = self.request("GET", "/api/state", headers={
            "Origin": "http://" + self.host})
        self.assertEqual(status, 200)
        self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))

    def test_no_path_traversal(self):
        for path in ("/static/../../secret.txt", "/secret.txt",
                     "/static/index.html", "/%2e%2e/secret.txt"):
            self.assertEqual(self.request("GET", path)[0], 404, path)

    def test_action_and_body_limit(self):
        body = json.dumps({"name": "refresh", "args": {}})
        status, data, _ = self.request("POST", "/api/action", body=body,
                                       headers={"Content-Type":
                                                "application/json"})
        self.assertEqual(json.loads(data), {"ok": True, "error": None})
        self.assertEqual(self.controller.calls, [("refresh", {})])
        big = json.dumps({"name": "x", "args": {"a": "y" * MAX_BODY}})
        self.assertEqual(self.request("POST", "/api/action", body=big)[0],
                         413)
        self.assertEqual(self.request("POST", "/api/action",
                                      body="not json")[0], 400)

    def test_stop_rules(self):
        class Window:
            code = None

            def poll(self):
                return self.code
        window = Window()
        far = self.server.last_seen + 999
        self.assertFalse(should_stop(self.controller, self.server, window,
                                     now=far))
        window.code = 0
        self.assertTrue(should_stop(self.controller, self.server, window,
                                    now=far))
        self.controller.busy = True
        self.assertFalse(should_stop(self.controller, self.server, window,
                                     now=far))
        self.controller.stopping.set()
        self.assertFalse(should_stop(self.controller, self.server, window,
                                     now=far))

    def test_edge_command_uses_app_profile(self):
        command = edge_command("msedge.exe", "http://x", "C:\\p")
        self.assertIn("--app=http://x", command)
        self.assertIn("--user-data-dir=C:\\p", command)


class StaticPageTests(unittest.TestCase):
    """Guards on the page's own files (the picture run is the full proof)."""

    def read(self, name):
        from drs_companion.web.server import STATIC_DIR
        with open(os.path.join(STATIC_DIR, name), encoding="utf-8") as f:
            return f.read()

    def test_clip_names_wrap_and_are_never_cut_off(self):
        import re
        css = self.read("app.css")
        rules = re.findall(r"\.clip \.n\{([^}]*)\}", css)
        self.assertTrue(rules)
        for rule in rules:
            self.assertNotIn("ellipsis", rule)
            self.assertNotIn("nowrap", rule)
            self.assertIn("overflow-wrap:anywhere", rule)

    def test_photo_pictures_fill_their_frames(self):
        self.assertIn(".ph img,.frame .layer img{width:100%;height:100%",
                      self.read("app.css"))

    def test_photo_note_wraps_long_folder_paths(self):
        # Real window: a long export path in the Photos note ran
        # past the side column and drew a white sideways scroll bar.
        import re
        css = self.read("app.css")
        side = re.findall(r"\.photoside\{([^}]*)\}", css)
        self.assertTrue(side)
        self.assertIn("overflow-x:hidden", side[0])
        notes = re.findall(r"\.photoside \.small,\.photoside \.warnline"
                           r"\{([^}]*)\}", css)
        self.assertTrue(notes)
        self.assertIn("overflow-wrap:anywhere", notes[0])

    def test_long_notice_never_pushes_top_buttons_off_screen(self):
        # Real window: a long notice took the whole top row and
        # pushed New project and Import folder out of the window.
        import re
        css, js = self.read("app.css"), self.read("app.js")
        rule = re.findall(r"\.pill\.topnote\{([^}]*)\}", css)
        self.assertTrue(rule)
        # Changed on purpose in 0.4.11: the note wraps whole instead of
        # being cut to two lines; it still shrinks rather than push.
        for part in ("min-width:0", "max-width:100%", "flex:0 1 auto"):
            self.assertIn(part, rule[0])
        self.assertIn("'pill badp topnote', title: flashMsg", js)
        self.assertIn("'pill warnp topnote', title: s.notice", js)

    def test_scroll_bars_are_dark(self):
        # Real window: the side column drew a light system scroll bar.
        self.assertIn("color-scheme:dark", self.read("app.css"))

    def test_sliders_keep_keyboard_focus_after_redraw(self):
        # Real window: after one arrow key the page redrew and the slider
        # lost focus, so the next key did nothing.
        self.assertIn("'data-f': 'range-' + key", self.read("app.js"))

    def test_photo_lut_field_is_gone(self):
        self.assertNotIn("Choose a LUT", self.read("app.js"))


if __name__ == "__main__":
    unittest.main()
