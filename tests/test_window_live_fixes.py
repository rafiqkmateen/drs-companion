"""Faults found by driving the real Edge window on real Resolve.

Fake Resolve only; the real-window re-check was done by hand.
"""

import unittest

from drs_companion import startup
from drs_companion.__main__ import build_web
from tests.helpers import TempDir, choose_demo


class StaleCutListTest(unittest.TestCase):

    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.places = startup.Places.sandbox(self.root)
        self.c = build_web(self.places, demo=True, start_worker=False)
        self.addCleanup(self.c.shutdown)
        self.addCleanup(self.c.wait_idle)
        self.c.first_start = False
        choose_demo(self.c)
        self.c.begin()
        self.assertTrue(self.c.wait_idle())

    def act(self, action, **args):
        ok, error = self.c.action(action, args)
        self.c.wait_idle()
        return ok, error

    def plan(self):
        for clip in self.c.state()["clips"][:2]:
            self.act("set_clip", id=clip["id"], picked=True)
        self.assertEqual(self.act("plan_cuts"), (True, None))
        self.assertTrue(self.c.state()["plan"]["cuts"])

    def test_new_project_drops_the_old_cut_list(self):
        # Real window: after New project the old cuts stayed on screen and
        # Build said "A ticked clip is no longer in the current bin. Press
        # Refresh", which Refresh could not mend.
        self.plan()
        self.assertEqual(self.act("new_project", name="Second Project"),
                         (True, None))
        state = self.c.state()
        self.assertEqual(state["project"], "Second Project")
        self.assertEqual(state["plan"]["cuts"], [])
        self.assertIsNone(self.c.plan)

    def test_refresh_keeps_a_cut_list_whose_clips_are_still_there(self):
        self.plan()
        self.assertEqual(self.act("refresh"), (True, None))
        self.assertTrue(self.c.state()["plan"]["cuts"])

    def test_other_bin_in_the_same_project_keeps_a_hand_edited_list(self):
        # The clip list is the current bin only; looking in another bin of
        # the same project must not throw away a hand-edited cut list.
        self.plan()
        self.act("remove_cut", index=0)
        self.c._clips_listed([])
        self.assertIsNotNone(self.c.plan)
        self.assertTrue(self.c.state()["plan"]["hand_edited"])


class ControllerWorld(unittest.TestCase):

    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.places = startup.Places.sandbox(self.root)
        self.c = build_web(self.places, demo=True, start_worker=False)
        self.addCleanup(self.c.shutdown)
        self.addCleanup(self.c.wait_idle)
        self.c.first_start = False
        choose_demo(self.c)
        self.c.begin()
        self.assertTrue(self.c.wait_idle())

    def act(self, action, **args):
        ok, error = self.c.action(action, args)
        self.c.wait_idle()
        return ok, error

    def plan(self):
        for clip in self.c.state()["clips"][:2]:
            self.act("set_clip", id=clip["id"], picked=True)
        self.assertEqual(self.act("plan_cuts"), (True, None))
        self.assertTrue(self.c.state()["plan"]["cuts"])


class RenderFollowIsBusyTest(ControllerWorld):
    """Real window (w38): while the app followed a video render, the page
    showed Build, Refresh, New project and Import as usable (a photo
    render already counted as busy)."""

    def test_following_a_video_render_counts_as_busy(self):
        self.c.render_percent = 35
        try:
            self.assertTrue(self.c.state()["busy"])
            for action, args in (("refresh", {}),
                                 ("new_project", {"name": "Other"}),
                                 ("build", {"render": True})):
                ok, error = self.c.action(action, args)
                self.assertFalse(ok, action)
                self.assertIn("still working", error)
        finally:
            self.c.render_percent = None
        self.assertFalse(self.c.state()["busy"])


class FinishingWordsTest(ControllerWorld):
    """Real window: the Done box said "auto_color: unchecked (...)"; the
    screens use plain words, and "unchecked" read like "not ticked"."""

    def test_done_box_names_steps_in_plain_words(self):
        if not self.c.finishing_available():
            self.skipTest("finishing module absent")
        self.plan()
        for key in ("steady", "auto_color", "title_on"):
            self.act("set_finishing", key=key, value=True)
        self.act("set_finishing", key="title", value="Coast")
        ok, error = self.act("build", render=False)
        self.assertTrue(ok, error)
        self.c.wait_idle(30)
        text = self.c.state()["result"]["text"]
        for plain in ("Steadier shots:", "Automatic color balance:",
                      "Opening title:"):
            self.assertIn(plain, text)
        for code in ("auto_color", "steady:", ". title:", "; title:",
                     "unchecked"):
            self.assertNotIn(code, text)


class OwnProjectsRememberedTest(unittest.TestCase):
    """Real window: after the app was closed and opened again, it refused to
    set the frame rate on the empty project it had made itself ("Make a new
    project in the app"), so no drone edit could be built there."""

    def setUp(self):
        import os
        from drs_companion.adapter.resolve_adapter import ResolveAdapter
        from drs_companion.testing import demo
        from drs_companion.testing.fake_resolve import FakeScriptModule
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.file = os.path.join(self.root, "own_projects.json")
        self.resolve = demo.build_resolve()

        def adapter():
            a = ResolveAdapter(script_module=FakeScriptModule(self.resolve),
                               process_check=lambda: True,
                               starter=lambda path: None,
                               own_projects_file=self.file)
            self.assertTrue(a.connect().connected)
            return a
        self.adapter = adapter

    def test_made_project_is_still_ours_after_a_restart(self):
        first = self.adapter()
        first.create_project("Made By The App")
        uid = first._pm().GetCurrentProject().GetUniqueId()
        second = self.adapter()
        self.assertIn(uid, second._own_projects)

    def test_unreadable_file_means_no_projects_are_ours(self):
        with open(self.file, "w", encoding="utf-8") as handle:
            handle.write("not json")
        self.assertEqual(self.adapter()._own_projects, set())

    def test_web_app_keeps_the_file_beside_its_settings(self):
        import os
        places = startup.Places.sandbox(self.root)
        c = build_web(places, demo=True, start_worker=False)
        self.addCleanup(c.shutdown)
        self.assertEqual(c.adapter._own_projects_file,
                         os.path.join(self.root, "own_projects.json"))

    def test_without_a_file_nothing_is_remembered(self):
        from drs_companion.adapter.resolve_adapter import ResolveAdapter
        self.assertEqual(ResolveAdapter()._own_projects, set())


class FinishingSkipsTransitionsTest(unittest.TestCase):
    """Real window on 21.2.0.6: GetItemListInTrack lists a transition as an
    item of the track, it counted as one of the app's own clips, and
    Stabilize / ApplyAutoColor on it answered False, so every finishing run
    with a transition said "failed" and nothing was rendered."""

    class Item:
        def __init__(self, uid, clip):
            self.uid, self.clip, self.calls = uid, clip, []

        def GetUniqueId(self):
            return self.uid

        def GetMediaPoolItem(self):
            return object() if self.clip else None

        def ApplyAutoColor(self):
            self.calls.append("auto")
            return self.clip

        def Stabilize(self):
            self.calls.append("steady")
            return self.clip

    class Timeline:
        def __init__(self, items):
            self.items = items

        def GetTrackCount(self, kind):
            return 1 if kind == "video" else 0

        def GetItemListInTrack(self, kind, index):
            return list(self.items)

    def setUp(self):
        a = self.Item("a", True)
        dissolve = self.Item("t", False)
        b = self.Item("b", True)
        self.items = [a, dissolve, b]
        self.timeline = self.Timeline(self.items)

        class Adapter:
            added_ids = {"a", "t", "b"}
        self.adapter = Adapter()

    def test_steady_and_auto_color_touch_only_clips(self):
        from drs_companion.adapter import finishing
        from drs_companion.logic.finishing import FAILED
        for step in (finishing._steady, finishing._auto_color):
            outcome, detail = step(self.adapter, self.timeline, {})
            self.assertNotEqual(outcome, FAILED, detail)
            self.assertIn("2 clip(s)", detail)
        self.assertEqual(self.items[1].calls, [])

    def test_auto_color_asks_once_more_when_first_refused(self):
        # Real window: right after the build, ApplyAutoColor answered False
        # on 1 of 2 fresh clips; the same calls a moment later said True.
        from drs_companion.adapter import finishing
        from drs_companion.logic.finishing import FAILED
        first = self.items[0]
        answers = iter([False, True])
        first.ApplyAutoColor = lambda: next(answers)
        self.adapter._sleep = lambda seconds: None
        outcome, detail = finishing._auto_color(self.adapter, self.timeline,
                                                {})
        self.assertNotEqual(outcome, FAILED, detail)

    def test_auto_color_waits_a_few_seconds_for_a_fresh_clip(self):
        # Seen on real DRS: refused twice 1 s apart right
        # after the build; the same clip said yes on the first ask a minute
        # later.
        from drs_companion.adapter import finishing
        from drs_companion.logic.finishing import FAILED
        answers = iter([False, False, False, True])
        self.items[0].ApplyAutoColor = lambda: next(answers)
        waits = []
        self.adapter._sleep = waits.append
        outcome, detail = finishing._auto_color(self.adapter, self.timeline,
                                                {})
        self.assertNotEqual(outcome, FAILED, detail)
        self.assertLessEqual(sum(waits), 12)

    def test_auto_color_gives_up_within_a_limit(self):
        from drs_companion.adapter import finishing
        from drs_companion.logic.finishing import FAILED
        asks = []
        self.items[0].ApplyAutoColor = lambda: asks.append(1) or False
        waits = []
        self.adapter._sleep = waits.append
        outcome, _ = finishing._auto_color(self.adapter, self.timeline, {})
        self.assertEqual(outcome, FAILED)
        self.assertLessEqual(len(asks), 6)
        self.assertLessEqual(sum(waits), 15)

    def test_auto_color_fails_when_refused_every_time(self):
        from drs_companion.adapter import finishing
        from drs_companion.logic.finishing import FAILED
        self.items[0].ApplyAutoColor = lambda: False
        self.adapter._sleep = lambda seconds: None
        outcome, detail = finishing._auto_color(self.adapter, self.timeline,
                                                {})
        self.assertEqual(outcome, FAILED)
        self.assertIn("1 of 2", detail)


if __name__ == "__main__":
    unittest.main()
