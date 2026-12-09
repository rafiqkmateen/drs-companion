"""Finishing steps on the fake Resolve, and their pure decisions."""

import unittest

from drs_companion.adapter.finishing import finish
from drs_companion.adapter.resolve_adapter import AdapterError, BuildOptions
from drs_companion.logic import cutlist as cl
from drs_companion.logic import finishing as fl
from drs_companion.logic.transitions import BUILT_INS
from tests.fake_world import (LUT, calls_named, clip_props, make_adapter,
                              make_world, settings)

REMOVED_OPTIONS = ("phone_copy", "music_path", "captions")


class LogicTests(unittest.TestCase):
    def test_clean_options_fills_and_refuses(self):
        opts = fl.clean_options({"steady": 1, "title": "  Hello "})
        self.assertEqual(set(opts), set(fl.OPTION_KEYS))
        self.assertTrue(opts["steady"])
        self.assertEqual(opts["title"], "Hello")
        with self.assertRaises(ValueError):
            fl.clean_options({"bogus": True})

    def test_removed_options_are_refused(self):
        for key in REMOVED_OPTIONS:
            with self.assertRaises(ValueError):
                fl.clean_options({key: True})

    def test_planned_steps_order(self):
        opts = fl.clean_options({k: True for k in fl.OPTION_KEYS
                                 if k != "title"})
        opts.update(title="Hi")
        self.assertEqual(fl.planned_steps(opts), list(fl.STEP_ORDER))
        self.assertEqual(fl.planned_steps(fl.clean_options({})), [])

    def test_all_said_yes(self):
        self.assertEqual(fl.all_said_yes([True, True], "%d ok", "x")[0],
                         fl.UNCHECKED)
        self.assertEqual(fl.all_said_yes([True, False], "%d", "x")[0],
                         fl.FAILED)
        self.assertEqual(fl.all_said_yes([], "%d", "x")[0], fl.FAILED)


class FinishCase(unittest.TestCase):
    def setUp(self):
        self.resolve, self.project, _ = make_world(extra_clips=[
            clip_props("TALK.MP4", 3000, kind="Video + Audio",
                       res="1920x1080")])
        self.adapter, self.log = make_adapter(self.resolve)
        facts = {f.name: f for f in self.adapter.list_clips()}
        f = facts["TALK.MP4"]
        cuts = cl.CutList([cl.Cut(f.uid, f.name, 100, 600, f.fps, f.frames),
                           cl.Cut(f.uid, f.name, 900, 1400, f.fps,
                                  f.frames)],
                          [cl.Join(BUILT_INS[0], 12)])
        result = self.adapter.build(cuts, BuildOptions(
            limits=self.adapter.limits_for(cuts, settings())))
        self.timeline = [t for t in self.project.timelines
                         if t.name == result.timeline_name][0]
        self.before = {t.uid for t in self.project.timelines}

    def tearDown(self):
        self.assertEqual(self.resolve.refusals, [])

    def run_finish(self, **options):
        return finish(self.adapter, self.timeline, options)

    def outcome(self, result, name):
        step = result.step(name)
        self.assertIsNotNone(step, [s.name for s in result.steps])
        return step.outcome


class FinishTests(FinishCase):
    def test_nothing_chosen_changes_nothing(self):
        count = len(self.resolve.calls)
        result = self.run_finish()
        self.assertEqual(result.steps, [])
        self.assertFalse(any(c[1] in ("Stabilize", "ApplyAutoColor")
                             for c in self.resolve.calls[count:]))

    def test_refuses_a_timeline_the_app_did_not_make(self):
        other = self.project.media_pool.CreateEmptyTimeline("Mine")
        with self.assertRaises(AdapterError):
            finish(self.adapter, other, {"steady": True})
        self.assertEqual(calls_named(self.resolve, "TimelineItem",
                                     "Stabilize"), [])

    def test_unknown_option_is_refused(self):
        with self.assertRaises(AdapterError):
            self.run_finish(bogus=True)

    def test_removed_options_are_refused_and_change_nothing(self):
        for key in REMOVED_OPTIONS:
            count = len(self.resolve.calls)
            with self.assertRaises(AdapterError):
                self.run_finish(**{key: True})
            self.assertEqual(self.resolve.calls[count:], [])

    def test_steady_and_auto_color_are_unchecked_yes(self):
        result = self.run_finish(steady=True, auto_color=True)
        self.assertEqual(self.outcome(result, "steady"), fl.UNCHECKED)
        self.assertEqual(self.outcome(result, "auto_color"), fl.UNCHECKED)
        video = self.timeline.tracks["video"][0]
        self.assertTrue(all(i.properties.get("_stabilized") for i in video))
        self.assertEqual(result.step("steady").words,
                         "Resolve said yes, not checked")

    def test_refused_stabilize_is_failed_and_later_steps_run(self):
        self.resolve.failures["TimelineItem.Stabilize"] = False
        result = self.run_finish(steady=True, auto_color=True)
        self.assertEqual(self.outcome(result, "steady"), fl.FAILED)
        self.assertNotEqual(self.outcome(result, "auto_color"), fl.FAILED)

    def test_by_name_and_all_options_together(self):
        result = finish(self.adapter, self.timeline.name, {
            "steady": True, "auto_color": True, "title": "Coastline"})
        self.assertEqual([s.name for s in result.steps],
                         list(fl.STEP_ORDER))
        self.assertEqual(self.outcome(result, "title"), fl.DONE)

    def test_voice_options_are_gone(self):
        # Voice clean-up was removed.
        self.assertNotIn("clean_voice", fl.OPTION_KEYS)
        with self.assertRaises(AdapterError):
            self.run_finish(clean_voice=True)

    def test_unknown_name_is_refused(self):
        with self.assertRaises(AdapterError):
            finish(self.adapter, "No such timeline", {"steady": True})

    def test_wrong_thread_is_refused(self):
        self.adapter.bind_thread(-1)
        with self.assertRaises(AdapterError):
            self.run_finish(steady=True)
        self.adapter.bind_thread(None)

    def test_second_run_adds_the_title_once(self):
        self.run_finish(title="Hi")
        count = len(self.timeline.all_items())
        result = self.run_finish(title="Hi", steady=True)
        self.assertEqual(self.outcome(result, "title"), fl.FAILED)
        self.assertEqual(len(self.timeline.all_items()), count)

    def cards(self):
        """The title timelines ("cards") finishing made, oldest first."""
        return [t for t in self.project.timelines
                if t.uid not in self.before]

    def title_tool(self):
        card, = self.cards()
        titles = [i for t in card.tracks["video"] for i in t
                  if i.clip and i.clip.GetName() == fl.TITLE_NAME]
        self.assertEqual(len(titles), 1)
        return titles[0].comps[0].text_tool()

    def shape(self):
        return sorted((i.uid, i.record, i.duration, i.source_start)
                      for i in self.timeline.all_items())

    def test_title_words_typed_and_read_back(self):
        result = self.run_finish(title="City Weekend")
        self.assertEqual(self.outcome(result, "title"), fl.DONE)
        self.assertIn("City Weekend", result.step("title").detail)
        self.assertNotIn("not set", result.step("title").detail)
        self.assertEqual(self.title_tool().inputs["StyledText"],
                         "City Weekend")

    def test_title_words_not_read_back_is_failed_before_the_timeline(self):
        self.resolve.failures["FusionTool.GetInput"] = ""
        shape, tracks = self.shape(), len(self.timeline.tracks["video"])
        result = self.run_finish(title="Coastline")
        detail = result.step("title").detail
        self.assertEqual(self.outcome(result, "title"), fl.FAILED)
        self.assertIn("Coastline", detail)
        card, = self.cards()
        self.assertIn(card.name, detail)
        self.assertIn("extra timeline", detail)
        self.assertEqual(self.shape(), shape)
        self.assertEqual(len(self.timeline.tracks["video"]), tracks)
        self.assertIs(self.project.current_timeline, self.timeline)

    def test_title_without_a_comp_is_failed_not_invented(self):
        self.resolve.failures["TimelineItem.GetFusionCompByIndex"] = None
        shape = self.shape()
        result = self.run_finish(title="Coastline")
        self.assertEqual(self.outcome(result, "title"), fl.FAILED)
        self.assertIn("Coastline", result.step("title").detail)
        self.assertEqual(self.shape(), shape)
        self.assertIs(self.project.current_timeline, self.timeline)

    def test_every_step_logged(self):
        self.run_finish(steady=True, auto_color=True)
        texts = self.log.texts()
        self.assertTrue(any(t.startswith("Finishing, steady") for t in texts))
        self.assertTrue(any(t.startswith("Finishing, auto color")
                            for t in texts))


class TitleCardTests(FinishCase):
    """The opening title is made on its own new timeline, then laid over.

    Seen in 21.2.0.6: InsertFusionTitleIntoTimeline on a timeline with
    clips pushes the picture and sound later, so it is never used there.
    """

    def cards(self):
        return [t for t in self.project.timelines
                if t.uid not in self.before]

    def shape(self):
        return sorted((i.uid, i.record, i.duration, i.source_start)
                      for i in self.timeline.all_items())

    def laid(self):
        top = self.timeline.tracks["video"][-1]
        self.assertEqual(len(top), 1)
        return top[0]

    def test_title_is_laid_over_the_start_and_nothing_moves(self):
        shape = self.shape()
        start = self.timeline.GetStartFrame()
        count = len(self.resolve.calls)
        result = self.run_finish(title="Coastline")
        step = result.step("title")
        self.assertEqual(step.outcome, fl.DONE, step.detail)
        self.assertEqual([s for s in self.shape() if s[0] in
                          {x[0] for x in shape}], shape)
        self.assertEqual(len(self.timeline.tracks["video"]), 2)
        item = self.laid()
        self.assertEqual(item.track, 2)
        self.assertEqual(item.record, start)
        card, = self.cards()
        self.assertEqual(item.duration, 125)  # the card's title, 5 s at 25
        self.assertEqual(item.linked, [])
        self.assertIs(item.clip, card.as_clip)
        self.assertIn(card.name, step.detail)
        self.assertEqual(card.name, self.timeline.name + " title")
        self.assertIn(card.uid, self.adapter._own_timelines)
        self.assertEqual(
            (card.settings["timelineResolutionWidth"],
             card.settings["timelineResolutionHeight"], card.fps),
            (self.timeline.settings["timelineResolutionWidth"],
             self.timeline.settings["timelineResolutionHeight"],
             self.timeline.fps))
        self.assertIs(self.project.current_timeline, self.timeline)
        calls = self.resolve.calls[count:]
        self.assertFalse(any(c[1] in ("SetSetting", "DeleteClips",
                                      "DeleteTimelines") for c in calls))
        inserted = [c for c in calls
                    if c[1] == "InsertFusionTitleIntoTimeline"]
        self.assertEqual(len(inserted), 1)

    def test_laid_title_is_left_alone_by_later_steps(self):
        result = finish(self.adapter, self.timeline,
                        {"title": "Coastline", "auto_color": True})
        self.assertEqual(self.outcome(result, "title"), fl.DONE)
        self.run_finish(steady=True)
        item = self.laid()
        self.assertNotIn("_stabilized", item.properties)
        self.assertIn(item.uid, self.adapter._finishing_memory["extra"])

    def test_title_is_cut_to_the_timeline_length(self):
        self.resolve.failures["TimelineItem.GetDuration"] = \
            lambda item, **kw: 5000 if item.clip and \
            item.clip.GetName() == fl.TITLE_NAME else item.duration
        length = self.timeline.GetEndFrame() - self.timeline.GetStartFrame()
        result = self.run_finish(title="Coastline")
        self.assertEqual(self.outcome(result, "title"), fl.DONE)
        self.assertEqual(self.laid().duration, length)

    def test_target_not_current_again_means_nothing_is_laid(self):
        target = self.timeline.uid

        def refuse_the_target(fake, **bound):
            if bound["timeline"].GetUniqueId() == target:
                return False
            fake.current_timeline = bound["timeline"]
            return True
        self.resolve.failures["Project.SetCurrentTimeline"] = \
            refuse_the_target
        shape = self.shape()
        result = self.run_finish(title="Coastline")
        detail = result.step("title").detail
        self.assertEqual(self.outcome(result, "title"), fl.FAILED)
        card, = self.cards()
        self.assertIn(card.name, detail)
        self.assertEqual(self.shape(), shape)
        self.assertEqual(len(self.timeline.tracks["video"]), 1)
        self.assertEqual(card.tracks["video"][1:], [])

    def test_failed_title_can_be_retried_with_a_new_card(self):
        self.resolve.failures["FusionTool.GetInput"] = ""
        first = self.run_finish(title="Coastline")
        self.assertEqual(self.outcome(first, "title"), fl.FAILED)
        del self.resolve.failures["FusionTool.GetInput"]
        second = self.run_finish(title="Coastline")
        self.assertEqual(self.outcome(second, "title"), fl.DONE,
                         second.step("title").detail)
        names = [c.name for c in self.cards()]
        self.assertEqual(names, [self.timeline.name + " title",
                                 self.timeline.name + " title (2)"])
        third = self.run_finish(title="Coastline")
        self.assertEqual(self.outcome(third, "title"), fl.FAILED)
        self.assertIn("Already added", third.step("title").detail)

    def test_title_that_moves_the_clips_is_failed_and_not_retried(self):
        def move_a_clip(fake, **bound):
            self.timeline.tracks["video"][0][0].record += 5
            return []
        self.resolve.failures["MediaPool.AppendToTimeline"] = move_a_clip
        result = self.run_finish(title="Coastline")
        detail = result.step("title").detail
        self.assertEqual(self.outcome(result, "title"), fl.FAILED)
        self.assertIn("changed", detail)
        del self.resolve.failures["MediaPool.AppendToTimeline"]
        again = self.run_finish(title="Coastline")
        self.assertIn("Already added", again.step("title").detail)

    def test_laid_title_that_reads_back_wrong_is_failed(self):
        self.resolve.failures["TimelineItem.GetTrackTypeAndIndex"] = \
            ["video", 1]
        result = self.run_finish(title="Coastline")
        self.assertEqual(self.outcome(result, "title"), fl.FAILED)
        card, = self.cards()
        self.assertIn(card.name, result.step("title").detail)


class TitleRateTests(unittest.TestCase):
    """A 3840 x 2160 target at 59.94 fps, as the drone clips are."""

    def setUp(self):
        self.resolve, self.project, _ = make_world(extra_clips=[
            clip_props("DRONE.MP4", 3000, fps=59.94, res="3840x2160")])
        self.project.frame_rate = 59.94  # no timelines yet
        self.adapter, self.log = make_adapter(self.resolve)

    def tearDown(self):
        self.assertEqual(self.resolve.refusals, [])

    def build(self, name, starts, length):
        facts = {f.name: f for f in self.adapter.list_clips()}
        f = facts[name]
        cuts = cl.CutList([cl.Cut(f.uid, f.name, s, s + length, f.fps,
                                  f.frames) for s in starts],
                          [cl.Join(BUILT_INS[0], 12)] * (len(starts) - 1))
        result = self.adapter.build(cuts, BuildOptions(
            limits=self.adapter.limits_for(cuts, settings()), lut=LUT))
        self.assertTrue(result.report.render_allowed(),
                        [(s.name, s.ok, s.detail)
                         for s in result.report.steps])
        self.before = {t.uid for t in self.project.timelines}
        return [t for t in self.project.timelines
                if t.name == result.timeline_name][0]

    def card(self):
        card, = [t for t in self.project.timelines
                 if t.uid not in self.before]
        return card

    def test_card_has_the_targets_size_and_rate(self):
        target = self.build("DRONE.MP4", [100, 900], 500)
        result = finish(self.adapter, target, {"title": "Old Harbor"})
        step = result.step("title")
        self.assertEqual(step.outcome, fl.DONE, step.detail)
        card = self.card()
        self.assertEqual(card.settings["timelineResolutionWidth"], "3840")
        self.assertEqual(card.settings["timelineResolutionHeight"], "2160")
        self.assertAlmostEqual(card.fps, 59.94, places=2)
        laid = target.tracks["video"][-1][0]
        self.assertEqual(laid.duration, 300)  # 5 s at 59.94, not 125

    def test_short_timeline_takes_a_shorter_title(self):
        target = self.build("DRONE.MP4", [100], 200)
        result = finish(self.adapter, target, {"title": "Old Harbor"})
        self.assertEqual(result.step("title").outcome, fl.DONE,
                         result.step("title").detail)
        self.assertEqual(target.tracks["video"][-1][0].duration, 200)

    def test_rate_that_cannot_be_matched_fails_plainly(self):
        target = self.build("DRONE.MP4", [100, 900], 500)
        self.project.frame_rate = 25.0  # new timelines take 25 now
        shape = sorted((i.uid, i.record) for i in target.all_items())
        result = finish(self.adapter, target, {"title": "Old Harbor"})
        detail = result.step("title").detail
        self.assertEqual(result.step("title").outcome, fl.FAILED)
        card = self.card()
        self.assertIn(card.name, detail)
        self.assertIn("frame rate", detail)
        self.assertEqual(sorted((i.uid, i.record)
                                for i in target.all_items()), shape)
        self.assertEqual(len(target.tracks["video"]), 1)
        self.assertEqual(calls_named(self.resolve, "Timeline",
                                     "InsertFusionTitleIntoTimeline"), [])
        self.assertIs(self.project.current_timeline, target)
        self.assertEqual(self.project.frame_rate, 25.0)

    def test_whole_rate_is_set_on_the_card(self):
        # A 25 fps project the app did not make; the clips are 50 fps.
        self.resolve, self.project, _ = make_world(extra_clips=[
            clip_props("FAST.MP4", 3000, fps=50.0, res="3840x2160")])
        self.adapter, self.log = make_adapter(self.resolve)
        target = self.build("FAST.MP4", [100, 900], 500)
        result = finish(self.adapter, target, {"title": "Old Harbor"})
        self.assertEqual(result.step("title").outcome, fl.DONE,
                         result.step("title").detail)
        self.assertEqual(self.card().fps, 50.0)
        self.assertEqual(target.tracks["video"][-1][0].duration, 250)


if __name__ == "__main__":
    unittest.main()
