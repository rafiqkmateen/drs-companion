"""Photo export the album way, on the fake Resolve through the adapter.

The route proven on Resolve 21.2.0.6 (a trial and the crash-guard
probe): a new dated album of only the ticked photos, the
chosen color file on node 1 of each photo when it has none, then one
album render job with photo render settings (PNG, 16 bit, original size).
Album renders never send SetRenderSettings or LoadRenderPreset; timeline
renders first clear the album (SetCurrentTimeline, always), open Deliver
and read both signals before any preset or mark is sent.
"""

import datetime
import os
import unittest
from unittest import mock

from drs_companion.adapter.photos import PhotoWork
from drs_companion.adapter.resolve_adapter import (AdapterError,
                                                   BuildOptions)
from drs_companion.logic import cutlist as cl
from drs_companion.logic import photos as photo_logic
from drs_companion.logic.luts import ALBUM_RENDER_PRESETS
from drs_companion.testing import fake_resolve as fk
from tests.fake_world import (LUT, LUT_REL, calls_named, make_adapter,
                              make_world, settings)
from tests.helpers import TempDir, write_file

NOW = datetime.datetime(2026, 11, 29, 20, 30, 15)
STAMP = "2026-11-29 203015"
SIZES = {"SHOT_0004.DNG": "8056x6040", "SHOT_0023.DNG": "8184x6136",
         "SHOT_0099.DNG": "12288x6912"}
PATHS = ["X:\\Photos\\" + name for name in SIZES]
OTHER_LUT = "Other\\Warm look.cube"


# The still render's preset, as the person would choose it.
STILL = {"render_photo": True, "preset": "Sample Still"}


def out_name(photo):
    return "%s DRS %s.png" % (os.path.splitext(photo)[0], STAMP)


class AlbumCase(unittest.TestCase):
    def setUp(self):
        self.resolve, self.project, _ = make_world()
        self.resolve.luts.append(OTHER_LUT)
        self.resolve.import_any_photo = True
        self.resolve.photo_sizes = dict(SIZES)
        self.time = [1000.0]
        self.now = [NOW]
        self.adapter, self.log = make_adapter(
            self.resolve, clock=lambda: self.time[0],
            now=lambda: self.now[0])
        self.work = PhotoWork(now=lambda: NOW)
        self.adapter.photo_job(self.work.import_photos, list(PATHS))
        self.first_album = self.project.photo_albums[0]
        self._tmp = TempDir()
        self.folder = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)

    def tearDown(self):
        self.assertFalse(self.resolve.crashed, "the fake Resolve crashed")
        self.assertEqual(self.resolve.refusals, [])

    def export(self, ids=("p1", "p2", "p3"), lut=LUT):
        return self.adapter.export_photos(self.work, self.folder,
                                          list(ids), lut)

    def refused(self, **kwargs):
        with self.assertRaises(AdapterError) as caught:
            self.export(**kwargs)
        return str(caught.exception)

    def finish(self, run, reads=10, step=2.0):
        progress = None
        for _ in range(reads):
            self.time[0] += step
            progress = self.adapter.photo_export_progress(run)
            if progress.done or progress.failed:
                break
        return progress

    def graph_of(self, index):
        """The color graph of an imported photo (shared by every album)."""
        return self.first_album.items[index].GetNodeGraph()

    def theirs(self):
        timeline = self.project.media_pool.CreateEmptyTimeline("Timeline 1")
        self.project.current_timeline = timeline
        return timeline


class TickedAlbumTests(AlbumCase):
    def test_only_ticked_photos_go_into_a_new_dated_album(self):
        run = self.export(ids=["p1", "p3"])
        self.assertEqual(len(self.project.photo_albums), 2)
        album = self.project.photo_albums[1]
        self.assertEqual(album.name, "DRS Companion export " + STAMP)
        self.assertEqual(run.album, album.name)
        self.assertEqual([i.name for i in album.items],
                         ["SHOT_0004.DNG", "SHOT_0099.DNG"])
        self.assertEqual(len(self.first_album.items), 3)
        self.assertTrue(any(album.name in t for t in self.log.texts()))

    def test_nothing_ticked_is_refused_plainly(self):
        text = self.refused(ids=[])
        self.assertIn("Select", text)
        self.assertEqual(len(self.project.photo_albums), 1)

    def test_refused_while_resolve_renders(self):
        self.resolve.rendering_elsewhere = True
        self.assertIn("rendering", self.refused())
        self.assertEqual(len(self.project.photo_albums), 1)
        self.assertEqual(calls_named(self.resolve, "Resolve", "OpenPage"),
                         [])

    def test_never_saved_project_is_refused_before_any_change(self):
        unsaved = self.resolve.add_unsaved_project()
        work = PhotoWork(now=lambda: NOW)
        self.adapter.photo_job(work.import_photos, list(PATHS))
        self.resolve.calls.clear()
        with self.assertRaises(AdapterError) as caught:
            self.adapter.export_photos(work, self.folder, ["p1"], LUT)
        self.assertIn("never been saved", str(caught.exception))
        self.assertEqual(len(unsaved.photo_albums), 1)

    def test_saved_before_the_first_color_file_call(self):
        self.export()
        names = [c[1] for c in self.resolve.calls]
        self.assertIn("SaveProject", names)
        self.assertLess(names.index("SaveProject"), names.index("SetLUT"))
        self.assertLess(names.index("SetCurrentPhotoAlbum"),
                        names.index("SaveProject"))

    def test_save_refused_stops_before_any_color_file(self):
        self.resolve.failures["ProjectManager.SaveProject"] = False
        text = self.refused()
        self.assertIn("save", text.lower())
        self.assertIn("DRS Companion export " + STAMP, text)
        self.assertEqual(calls_named(self.resolve, "Graph", "SetLUT"), [])
        self.assertEqual(self.project.jobs, {})

    def test_album_route_sends_no_timeline_render_calls(self):
        run = self.export()
        self.finish(run)
        names = {c[1] for c in self.resolve.calls}
        for banned in ("AddVersion", "SetRenderSettings", "LoadRenderPreset",
                       "CreateEmptyTimeline", "AppendToTimeline",
                       "SetCurrentTimeline"):
            self.assertNotIn(banned, names)

    def test_photo_render_settings_equal_his_preset(self):
        self.export()
        sent = calls_named(self.resolve, "Project", "SetPhotoRenderSettings")
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][2][0], {
            "TargetDir": self.folder,
            "CustomName": "%{Source Name} DRS " + STAMP,
            "UsePhotoAlbumName": False,
            "Format": self.resolve.PHOTO_FORMAT_PNG, "BitDepth": 16,
            "ScaleMode": self.resolve.PHOTO_SCALE_ORIGINAL})

    def test_one_album_job_per_export(self):
        run = self.export()
        self.assertEqual(self.resolve.started_jobs, [[run.job]])
        self.assertEqual(list(self.project.jobs), [run.job])

    def test_job_that_reads_back_wrong_is_removed_and_refused(self):
        real = fk.FakeProject.GetRenderJobList.__wrapped__
        for key, value in (("PhotoCount", 2), ("PhotoFormat", "JPEG"),
                           ("PhotoScaleMode", 3), ("PhotoAlbumName", "x"),
                           ("TargetDir", "Q:\\elsewhere")):
            with self.subTest(key=key):
                self.setUp()

                def wrong(fake, key=key, value=value):
                    jobs = real(fake)
                    for job in jobs:
                        job[key] = value
                    return jobs
                self.resolve.failures["Project.GetRenderJobList"] = wrong
                text = self.refused()
                self.assertIn(str(value), text)
                self.assertEqual(self.project.jobs, {})
                self.assertEqual(self.resolve.started_jobs, [])
                self.assertEqual(len(self.resolve.deleted_jobs), 1)


class ColorFileTests(AlbumCase):
    def test_set_when_node_one_has_none_and_read_back(self):
        self.export()
        for index in range(3):
            self.assertEqual(self.graph_of(index).GetLUT(1), LUT_REL)

    def test_color_file_follows_the_photo_into_the_new_album(self):
        self.export(ids=["p2"])
        new_item = self.project.photo_albums[1].items[0]
        self.assertEqual(new_item.GetNodeGraph().GetLUT(1), LUT_REL)
        self.assertEqual(self.graph_of(1).GetLUT(1), LUT_REL)

    def test_same_color_file_already_there_is_not_set_again(self):
        self.project.RefreshLUTList()
        for index in range(3):
            self.graph_of(index).SetLUT(1, LUT_REL)
        self.resolve.calls.clear()
        self.export()
        self.assertEqual(calls_named(self.resolve, "Graph", "SetLUT"), [])

    def test_different_color_file_is_left_alone_and_said(self):
        self.project.RefreshLUTList()
        self.graph_of(1).SetLUT(1, OTHER_LUT)
        run = self.export()
        self.assertEqual(self.graph_of(1).GetLUT(1), OTHER_LUT)
        self.assertEqual(self.graph_of(0).GetLUT(1), LUT_REL)
        progress = self.finish(run)
        self.assertTrue(progress.done, progress.text)
        self.assertIn("SHOT_0023.DNG", progress.text)
        self.assertIn("Warm look", progress.text)

    def test_every_photo_is_read_before_any_is_set(self):
        self.export()
        names = [c[1] for c in self.resolve.calls if c[0] == "Graph"]
        first_set = names.index("SetLUT")
        self.assertEqual(names[:first_set].count("GetLUT"), 3)

    def test_set_refused_stops_with_a_clear_message(self):
        self.resolve.failures["Graph.SetLUT"] = False
        text = self.refused()
        self.assertIn("color file", text)
        self.assertEqual(self.project.jobs, {})
        self.assertEqual(self.resolve.started_jobs, [])
        self.assertEqual(calls_named(self.resolve, "Project",
                                     "SetPhotoRenderSettings"), [])

    def test_wrong_read_back_stops(self):
        real = fk.FakeGraph.GetLUT.__wrapped__
        sets = []
        real_set = fk.FakeGraph.SetLUT.__wrapped__

        def setting(fake, nodeIndex, lutPath):
            sets.append(1)
            return real_set(fake, nodeIndex, lutPath)

        def reading(fake, nodeIndex):
            return "Wrong\\file.cube" if sets else real(fake, nodeIndex)
        self.resolve.failures["Graph.SetLUT"] = setting
        self.resolve.failures["Graph.GetLUT"] = reading
        text = self.refused()
        self.assertIn("Wrong", text)
        self.assertEqual(self.resolve.started_jobs, [])

    def test_failure_part_way_names_photos_that_now_carry_it(self):
        real = fk.FakeGraph.SetLUT.__wrapped__
        sets = []

        def second_fails(fake, nodeIndex, lutPath):
            sets.append(1)
            return False if len(sets) >= 2 else real(fake, nodeIndex,
                                                     lutPath)
        self.resolve.failures["Graph.SetLUT"] = second_fails
        text = self.refused()
        self.assertIn("SHOT_0004.DNG", text)
        self.assertIn("SHOT_0023.DNG", text)

    def test_no_color_file_found_is_refused_before_any_change(self):
        text = self.refused(lut=None)
        self.assertIn("color file", text)
        self.assertEqual(len(self.project.photo_albums), 1)
        self.assertEqual(calls_named(self.resolve, "Resolve", "OpenPage"),
                         [])


class NameTests(AlbumCase):
    def test_two_ticked_photos_with_one_file_name_both_export(self):
        # Changed on purpose in 0.4.12 (R4): no longer refused; the second
        # goes into its own album and job and its file ends " (2)".
        self.adapter.photo_job(self.work.import_photos, [
            "X:\\A\\SHOT_0004.DNG", "Y:\\B\\SHOT_0004.DNG"])
        run = self.export(ids=["p4", "p5"])
        self.assertTrue(self.finish(run).done)
        self.assertEqual(sorted(os.listdir(self.folder)), sorted([
            out_name("SHOT_0004.DNG"),
            out_name("SHOT_0004.DNG")[:-4] + " (2).png"]))

    def test_file_already_in_the_folder_is_refused(self):
        write_file(os.path.join(self.folder, out_name("SHOT_0023.DNG")),
                   "the person's photo")
        text = self.refused()
        self.assertIn(out_name("SHOT_0023.DNG"), text)
        self.assertEqual(len(self.project.photo_albums), 1)

    def test_a_later_run_never_replaces_an_earlier_file(self):
        first = self.export()
        self.assertTrue(self.finish(first).done)
        before = {}
        for name in os.listdir(self.folder):
            with open(os.path.join(self.folder, name), "rb") as handle:
                before[name] = handle.read()
        self.adapter.after_photo_export(first)
        self.now[0] = NOW + datetime.timedelta(seconds=1)
        again = self.export()
        self.assertTrue(self.finish(again).done)
        for name, data in before.items():
            with open(os.path.join(self.folder, name), "rb") as handle:
                self.assertEqual(handle.read(), data, name)
        self.assertEqual(len(os.listdir(self.folder)), 6)


class FileCheckTests(AlbumCase):
    def test_done_only_when_complete_and_every_file_is_good(self):
        run = self.export()
        progress = self.finish(run)
        self.assertTrue(progress.done, progress.text)
        self.assertIn("Photos exported", progress.text)
        self.assertIn("3 PNG files", progress.text)
        self.assertIn(run.album, progress.text)
        logged = " ".join(self.log.texts())
        for photo in SIZES:  # each file with its size, in the log
            self.assertIn(out_name(photo), logged)
        self.assertIn("MB", logged)

    def test_files_seen_before_complete_are_not_success(self):
        run = self.export()
        self.time[0] += 2
        self.adapter.photo_export_progress(run)  # ready for background
        self.time[0] += 2
        progress = self.adapter.photo_export_progress(run)  # writes files
        self.assertEqual(len(os.listdir(self.folder)), 3)
        self.assertFalse(progress.done)
        self.assertFalse(progress.failed)

    def test_failed_job_is_a_failure_even_with_full_files(self):
        run = self.export()
        self.finish(run, reads=2)
        self.resolve.failures["Project.GetRenderJobStatus"] = {
            "JobStatus": "Failed", "CompletionPercentage": 0}
        progress = self.finish(run)
        self.assertTrue(progress.failed)
        self.assertNotIn("Photos exported", progress.text)
        self.assertIn("Failed", progress.text)

    def bad_file_case(self, writer):
        self.resolve.photo_writer = writer
        run = self.export()
        progress = self.finish(run)
        self.assertTrue(progress.failed, progress.text)
        self.assertNotIn("Photos exported", progress.text)
        return progress.text

    def test_missing_file_is_named(self):
        def skip_one(path, width, height):
            if "SHOT_0023" not in path:
                fk.write_photo_png(path, width, height)
        text = self.bad_file_case(skip_one)
        self.assertIn(out_name("SHOT_0023.DNG"), text)
        self.assertIn("missing", text)
        self.assertNotIn("%s is missing" % out_name("SHOT_0004.DNG"), text)

    def test_empty_file_is_named(self):
        def empty(path, width, height):
            open(path, "wb").close()
        self.assertIn("empty", self.bad_file_case(empty))

    def test_wrong_pixel_size_is_named(self):
        def small(path, width, height):
            fk.write_photo_png(path, 1920, 1080)
        self.assertIn("1920x1080", self.bad_file_case(small))

    def test_eight_bit_file_is_named(self):
        def eight(path, width, height):
            fk.write_photo_png(path, width, height, depth=8)
        self.assertIn("8 bit", self.bad_file_case(eight))

    def test_cut_off_file_is_named(self):
        def cut(path, width, height):
            fk.write_photo_png(path, width, height)
            with open(path, "rb+") as handle:
                handle.truncate(60)
        self.assertIn("cut off", self.bad_file_case(cut))

    def test_file_older_than_the_job_is_named(self):
        def old(path, width, height):
            fk.write_photo_png(path, width, height)
            os.utime(path, (1_000_000, 1_000_000))
        self.assertIn("before the export", self.bad_file_case(old))


class ProgressGuardTests(AlbumCase):
    def stuck(self, status):
        self.resolve.failures["Project.GetRenderJobStatus"] = dict(status)

    def test_ready_for_background_render_is_healthy_for_a_while(self):
        run = self.export()
        self.stuck({"JobStatus": "Ready for background render",
                    "CompletionPercentage": 0})
        progress = self.finish(run, reads=15)  # 30 s
        self.assertFalse(progress.failed)
        self.assertFalse(progress.done)
        self.assertIn("waiting", progress.text.lower())
        self.assertEqual(calls_named(self.resolve, "Project",
                                     "StopRendering"), [])

    def test_no_change_for_too_long_stops_the_render_and_says_so(self):
        run = self.export()
        self.stuck({"JobStatus": "Rendering", "CompletionPercentage": 0})
        progress = self.finish(run, reads=310)  # never moved: 10 minutes
        self.assertTrue(progress.failed)
        self.assertEqual(len(calls_named(self.resolve, "Project",
                                         "StopRendering")), 1)
        self.assertIn("stopped", progress.text)
        # Real Resolve 21.2.0.6 : a whole file
        # landed about 30 s AFTER StopRendering, so a stop must not claim
        # that no file is good; it says files may still appear.
        self.assertNotIn("No file is good", progress.text)
        self.assertIn("may still write", progress.text)
        # Same check: after the stop, Resolve kept every new album job at
        # "Ready for background render" (2 min later too) until restarted.
        self.assertIn("Restart DaVinci Resolve", progress.text)
        self.assertNotIn("again", progress.text.lower().replace(
            "try it again", ""))

    def test_one_big_photo_at_zero_percent_is_given_longer(self):
        # One very large photo reads 0% until it is done; before it first
        # moves, the 10 minute photo limit applies, not the 90 s stall.
        run = self.export(ids=["p1"])
        self.stuck({"JobStatus": "Rendering", "CompletionPercentage": 0})
        progress = self.finish(run, reads=150)  # 5 minutes
        self.assertFalse(progress.failed, progress.text)
        self.assertEqual(calls_named(self.resolve, "Project",
                                     "StopRendering"), [])

    def test_overall_limit_scaled_to_the_photos(self):
        run = self.export(ids=["p1"])
        percents = iter(range(10000))
        self.resolve.failures["Project.GetRenderJobStatus"] = \
            lambda fake, jobId: {"JobStatus": "Rendering",
                                 "CompletionPercentage": next(percents) % 99}
        progress = self.finish(run, reads=200)
        self.assertTrue(progress.failed)
        self.assertIn("limit", progress.text)
        self.assertEqual(len(calls_named(self.resolve, "Project",
                                         "StopRendering")), 1)
        self.assertLessEqual(run.elapsed, run.limit + 5)

    def test_a_slow_answer_does_not_count_as_a_stall(self):
        run = self.export()
        self.stuck({"JobStatus": "Rendering", "CompletionPercentage": 0})
        self.finish(run, reads=1)
        self.time[0] += 150  # one read took two and a half minutes
        progress = self.adapter.photo_export_progress(run)
        self.assertFalse(progress.failed, progress.text)

    def test_stopped_render_names_the_good_files(self):
        run = self.export()
        self.finish(run, reads=2)  # the files are written
        self.stuck({"JobStatus": "Rendering", "CompletionPercentage": 0})
        progress = self.finish(run, reads=310)  # never moved: 10 minutes
        self.assertTrue(progress.failed)
        self.assertIn("Good files", progress.text)
        self.assertIn(out_name("SHOT_0004.DNG"), progress.text)

    def test_job_that_is_gone_is_a_failure(self):
        run = self.export()
        self.stuck({})
        progress = self.finish(run)
        self.assertTrue(progress.failed)
        self.assertIn("no longer", progress.text)


class CrashGuardTests(AlbumCase):
    def build_render(self):
        facts = {f.name: f for f in self.adapter.list_clips()}
        a, b = facts["SHOT_0041.MP4"], facts["SHOT_0044.MP4"]
        lst = cl.CutList([cl.Cut(a.uid, a.name, 75, 285, 25.0, 1200),
                          cl.Cut(b.uid, b.name, 150, 355, 25.0, 1800)],
                         [cl.Join(None, 0)])
        return self.adapter.build(lst, BuildOptions(
            limits=self.adapter.limits_for(lst, settings()), lut=LUT,
            render=True, preset="Sample Video", output_folder=self.folder))

    def marks_sent(self):
        return [c for c in calls_named(self.resolve, "Project",
                                       "SetRenderSettings")
                if {"MarkIn", "MarkOut", "SelectAllFrames"} & set(c[2][0])]

    def test_fake_crashes_on_marks_with_an_album_current(self):
        album = self.first_album
        self.project.SetCurrentPhotoAlbum(album)
        with self.assertRaises(fk.FakeResolveCrashed):
            self.project.SetRenderSettings({"SelectAllFrames": False,
                                            "MarkIn": 1, "MarkOut": 2})
        with self.assertRaises(fk.FakeResolveCrashed):
            self.project.GetName()  # it stays crashed
        self.resolve.crashed = False  # this test crashed it on purpose
        self.resolve.refusals.clear()

    def test_fake_follows_the_probe(self):
        self.theirs()
        self.resolve.OpenPage("photo")
        self.project.SetCurrentPhotoAlbum(self.first_album)
        self.assertNotIn("Sample Video", ())
        self.assertIn("Sample Video", self.project.GetRenderPresetList())
        self.resolve.OpenPage("deliver")
        self.assertEqual(self.project.GetRenderPresetList(),
                         list(ALBUM_RENDER_PRESETS))
        self.assertFalse(self.project.LoadRenderPreset("Sample Video"))
        self.resolve.OpenPage("edit")
        self.assertIs(self.project.GetCurrentPhotoAlbum(), self.first_album)
        self.project.SetCurrentTimeline(self.project.GetCurrentTimeline())
        self.assertIsNone(self.project.GetCurrentPhotoAlbum())
        self.assertEqual(self.project.GetRenderPresetList(),
                         list(ALBUM_RENDER_PRESETS))  # until Deliver
        self.resolve.OpenPage("deliver")
        self.assertIn("Sample Video", self.project.GetRenderPresetList())

    def test_video_export_right_after_a_photo_export(self):
        run = self.export()
        self.assertTrue(self.finish(run).done)
        result = self.build_render()  # no after_photo_export in between
        self.assertTrue(result.job_id, result.report.steps)
        self.assertTrue(self.marks_sent() or calls_named(
            self.resolve, "Project", "SetRenderSettings"))

    def test_still_render_right_after_a_photo_export(self):
        theirs = self.theirs()
        run = self.export()
        self.assertTrue(self.finish(run).done)
        self.assertIsNotNone(self.project.GetCurrentPhotoAlbum())
        result = self.adapter.export_photo(self.folder, **STILL)
        self.assertTrue(result.job_id)
        self.assertTrue(self.marks_sent())
        self.assertIs(self.project.current_timeline, theirs)

    def test_still_render_after_the_tidy_up(self):
        self.theirs()
        run = self.export()
        self.finish(run)
        self.adapter.after_photo_export(run)
        self.assertIsNone(self.project.GetCurrentPhotoAlbum())
        result = self.adapter.export_photo(self.folder, **STILL)
        self.assertTrue(result.job_id)

    def test_album_set_by_hand_before_the_app_started(self):
        self.theirs()
        self.resolve.OpenPage("photo")
        self.project.SetCurrentPhotoAlbum(self.first_album)
        self.resolve.OpenPage("deliver")
        fresh, _ = make_adapter(self.resolve)
        result = fresh.export_photo(self.folder, **STILL)
        self.assertTrue(result.job_id)

    def test_album_that_will_not_clear_refuses_and_sends_nothing(self):
        self.theirs()
        self.resolve.album_sticks = True
        run = self.export()
        self.finish(run)
        self.resolve.calls.clear()
        with self.assertRaises(AdapterError) as caught:
            self.adapter.export_photo(self.folder, **STILL)
        self.assertIn("photo album", str(caught.exception))
        self.assertEqual(self.marks_sent(), [])
        self.assertEqual(calls_named(self.resolve, "Project",
                                     "LoadRenderPreset"), [])
        result = self.build_render()
        self.assertIsNone(result.job_id)
        self.assertEqual(self.marks_sent(), [])
        self.assertTrue(any("photo album" in s.detail
                            for s in result.report.steps))

    def test_preset_list_still_photo_only_refuses(self):
        self.theirs()
        run = self.export()
        self.finish(run)
        real = fk.FakeProject.GetRenderPresetList.__wrapped__
        self.resolve.failures["Project.GetRenderPresetList"] = \
            lambda fake: list(ALBUM_RENDER_PRESETS) if \
            fake._world.page == "deliver" else real(fake)
        self.resolve.calls.clear()
        with self.assertRaises(AdapterError):
            self.adapter.export_photo(self.folder, **STILL)
        self.assertEqual(self.marks_sent(), [])

    def test_no_switch_while_resolve_renders(self):
        self.theirs()
        run = self.export()
        self.finish(run)
        self.resolve.rendering_elsewhere = True
        self.resolve.calls.clear()
        with self.assertRaises(AdapterError):
            self.adapter.export_photo(self.folder, **STILL)
        self.assertEqual(calls_named(self.resolve, "Project",
                                     "SetCurrentTimeline"), [])
        self.assertEqual(self.marks_sent(), [])

    def test_no_timeline_render_while_the_album_job_is_unfinished(self):
        self.theirs()
        run = self.export()  # not followed to its end yet
        self.resolve.calls.clear()
        with self.assertRaises(AdapterError) as caught:
            self.adapter.export_photo(self.folder, **STILL)
        self.assertIn("photo export", str(caught.exception))
        with self.assertRaises(AdapterError):
            self.build_render()
        for name in ("SetCurrentTimeline", "OpenPage", "SetRenderSettings"):
            self.assertEqual([c for c in self.resolve.calls
                              if c[1] == name], [], name)
        with self.assertRaises(AdapterError):
            self.export()  # nor a second photo export
        self.assertTrue(self.finish(run).done)
        self.assertTrue(self.adapter.export_photo(
            self.folder, **STILL).job_id)

    def test_after_export_puts_the_persons_timeline_back(self):
        theirs = self.theirs()
        run = self.export()
        self.finish(run)
        text = self.adapter.after_photo_export(run)
        self.assertIs(self.project.current_timeline, theirs)
        self.assertIsNone(self.project.GetCurrentPhotoAlbum())
        self.assertEqual(self.resolve.page, "edit")
        self.assertIn("Edit page", text)


class MovedFromTimelineRouteTests(AlbumCase):
    """Shared behaviour once tested only through the old timeline route.

    Moved here so it survives that route's removal.
    """

    def test_no_page_switch_while_resolve_still_renders(self):
        run = self.export()
        self.resolve.rendering_elsewhere = True
        page = self.resolve.page
        self.resolve.calls.clear()
        text = self.adapter.after_photo_export(run)
        self.assertEqual(self.resolve.page, page)
        self.assertEqual(calls_named(self.resolve, "Resolve", "OpenPage"),
                         [])
        self.assertIn("still rendering", text)

    def test_edit_page_that_will_not_open_is_a_warning(self):
        run = self.export()
        self.assertTrue(self.finish(run).done)
        self.resolve.failures["Resolve.OpenPage"] = False
        text = self.adapter.after_photo_export(run)
        self.assertIn("could not", text)
        self.assertIn("Edit page", text)

    def test_different_project_open_is_refused_before_any_change(self):
        other = self.resolve.add_project("Other")
        self.resolve.calls.clear()
        text = self.refused()
        self.assertIn("another project", text)
        self.assertEqual(len(self.project.photo_albums), 1)
        self.assertEqual(other.photo_albums, [])
        self.assertEqual(self.project.jobs, {})
        self.assertEqual(other.jobs, {})
        for name in ("CreatePhotoAlbumFromPhotos", "SetLUT", "AddRenderJob",
                     "SetPhotoRenderSettings", "StartRendering"):
            self.assertEqual([c for c in self.resolve.calls
                              if c[1] == name], [], name)

    def test_never_sets_project_settings(self):
        self.export()
        self.assertEqual(calls_named(self.resolve, "Project", "SetSetting"),
                         [])
        self.assertEqual(len(calls_named(self.resolve, "Project",
                                         "SetPhotoRenderSettings")), 1)


class VideoProgressTests(AlbumCase):
    def test_video_render_without_change_is_reported_not_forever(self):
        timeline = self.theirs()
        self.resolve.page = "edit"
        self.project.LoadRenderPreset("Sample Video")
        job = self.project.AddRenderJob()
        self.project.StartRendering([job])
        self.resolve.failures["Project.GetRenderJobStatus"] = {
            "JobStatus": "Rendering", "CompletionPercentage": 0}
        progress = None
        for _ in range(800):
            self.time[0] += 2
            progress = self.adapter.render_progress(job)
            if progress.failed:
                break
        self.assertTrue(progress.failed)
        self.assertIn("no change", progress.text)
        self.assertEqual(calls_named(self.resolve, "Project",
                                     "StopRendering"), [])
        self.assertTrue(timeline)


class PngFactsTests(unittest.TestCase):
    def test_reads_a_written_photo(self):
        with TempDir() as folder:
            path = os.path.join(folder, "a.png")
            fk.write_photo_png(path, 8056, 6040)
            facts = photo_logic.png_facts(path)
        self.assertEqual((facts["width"], facts["height"], facts["depth"]),
                         (8056, 6040, 16))
        self.assertTrue(facts["complete"])

    def test_missing_and_not_png(self):
        with TempDir() as folder:
            self.assertIsNone(photo_logic.png_facts(
                os.path.join(folder, "none.png")))
            path = write_file(os.path.join(folder, "b.png"), "not a png")
            self.assertFalse(photo_logic.png_facts(path)["png"])

    def test_time_limit_grows_with_the_photos(self):
        self.assertLess(photo_logic.photo_time_limit(1),
                        photo_logic.photo_time_limit(20))


class SessionTests(unittest.TestCase):
    """The Photos view sends only the ticked photos, and never waits mute."""

    def make(self, result=None, error=None):
        from concurrent.futures import Future
        from drs_companion.web.photos import PhotoSession
        sent = []

        def submit(job, *args):
            sent.append((job, args))
            future = Future()
            if job == "photo_job":
                future.set_result([{"id": "p1", "name": "a.dng"},
                                   {"id": "p2", "name": "b.dng"}])
            elif error is not None:
                future.set_exception(error)
            elif result is not None:
                future.set_result(result)
            return future
        renders = []
        session = PhotoSession(submit=submit, lut=LUT,
                               on_render=lambda run, f: renders.append(run))
        session.handle("photo_import", {"paths": ["C:\\a.dng", "C:\\b.dng"]})
        with TempDir() as folder:
            session.folder = folder
            self.folder = folder
        os.makedirs(self.folder, exist_ok=True)
        self.addCleanup(lambda: os.path.isdir(self.folder) and
                        os.rmdir(self.folder))
        return session, sent, renders

    def test_nothing_ticked_is_refused_without_asking_resolve(self):
        session, sent, _ = self.make()
        ok, error = session.handle("photo_export", {})
        self.assertFalse(ok)
        self.assertIn("Select", error)
        self.assertNotIn("export_photos", [s[0] for s in sent])

    def test_only_ticked_ids_and_the_color_file_are_sent(self):
        run = mock.Mock(album="DRS Companion export X", photos=[1])
        session, sent, renders = self.make(result=run)
        session.handle("photo_tick", {"id": "p2", "ticked": True})
        ok, error = session.handle("photo_export", {})
        self.assertTrue(ok, error)
        job, args = sent[-1]
        self.assertEqual(job, "export_photos")
        self.assertEqual(args[2], ["p2"])
        self.assertIs(args[3], LUT)
        self.assertIn("DRS Companion export X", session.note)
        self.assertNotIn("Sample Still", session.note)
        self.assertEqual(renders, [run])

    def test_wait_that_times_out_says_so(self):
        session, sent, _ = self.make()
        session.handle("photo_tick_all", {})
        with mock.patch("drs_companion.web.photos._WAIT", 0.01):
            from concurrent.futures import Future
            pending = Future()
            session._submit = lambda job, *args: pending
            ok, error = session.handle("photo_export", {})
        self.assertFalse(ok)
        self.assertIn("not answered", error)
        run = mock.Mock(album="A", photos=[1])
        pending.set_result(run)
        self.assertEqual(session.late_run(), (run, self.folder))
        self.assertIsNone(session.late_run())


if __name__ == "__main__":
    unittest.main()
