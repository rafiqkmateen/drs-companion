"""Close Companion stops at once, saves and closes its window.

No real Edge, window or message box: everything outside is injected.
"""

import json
import threading
import unittest

from drs_companion.web import launch
from tests.test_connect_notice import WebCase, page_has


class QuitSavesTests(WebCase):
    def test_quit_saves_the_settings_at_once(self):
        self.c.settings.auto_cuts = 9  # changed, not yet saved
        self.assertEqual(self.c.action("quit", {}), (True, None))
        self.assertTrue(self.c.stopping.is_set())
        with open(self.places.config_path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["auto_cuts"], 9)

    def test_quit_says_why_while_drs_works(self):
        self.c.render_percent = 0
        try:
            ok, error = self.c.action("quit", {})
        finally:
            self.c.render_percent = None
        self.assertFalse(ok)
        self.assertIn("still working", error)
        self.assertFalse(self.c.stopping.is_set())


class FakeController:
    def __init__(self, stop=True):
        self.stopping = threading.Event()
        if stop:
            self.stopping.set()
        self.shut = False

    def can_quit(self):
        return True

    def pump(self):
        pass

    def state(self):
        return {}

    def shutdown(self):
        self.shut = True


class FakeWindow:
    def __init__(self, gone=False):
        self.code = 0 if gone else None
        self.terminated = False

    def poll(self):
        return self.code

    def terminate(self):
        self.terminated = True
        self.code = 1


class RunTests(unittest.TestCase):
    def run_app(self, controller, window, edge="edge.exe"):
        said = []
        code = launch.run(controller, "unused-profile", out=_Null(),
                          find=lambda: edge, popen=lambda cmd: window,
                          alert=said.append, close_wait=0.01,
                          make_profile=lambda path: None)
        return code, said

    def test_asked_stop_closes_the_edge_window(self):
        controller, window = FakeController(), FakeWindow()
        code, said = self.run_app(controller, window)
        self.assertEqual(code, 0)
        self.assertTrue(window.terminated)
        self.assertTrue(controller.shut)
        self.assertEqual(said, [])

    def test_a_window_that_closed_itself_is_left(self):
        controller, window = FakeController(), FakeWindow(gone=True)
        self.run_app(controller, window)
        self.assertFalse(window.terminated)

    def test_no_edge_gives_the_address_in_a_box(self):
        controller = FakeController()
        code, said = self.run_app(controller, None, edge=None)
        self.assertEqual(len(said), 1)
        self.assertIn("http://127.0.0.1:", said[0])
        self.assertIn("Close Companion", said[0])


class PageTests(unittest.TestCase):
    def test_top_bar_has_close_companion(self):
        page_has(self, "btn('Close Companion', closeCompanion")
        page_has(self, "act('quit')")
        page_has(self, "Companion has stopped")


class _Null:
    def write(self, text):
        return len(text)

    def flush(self):
        pass


if __name__ == "__main__":
    unittest.main()
