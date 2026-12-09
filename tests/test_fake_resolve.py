"""Tests for the fake Resolve used by the tests and picture runs."""

import base64
import unittest

from drs_companion.adapter import api_table as api
from drs_companion.testing import fake_resolve as fk


def world():
    """A small fake Resolve with one project, two clips and one LUT."""
    resolve = fk.FakeResolve(
        render_presets=["H.264 Master", "Sample Video", "Sample Still"],
        luts=["Maker\\Maker Log to Rec.709 V1.cube"],
        effects=[{"category": "fusion", "id": "Fuse.Slide", "name": "Slide"}],
        transitions=[("Cross Dissolve", "simple"), ("Slide", "fusion")])
    project = resolve.add_project("City Weekend")
    project.media_pool.current_folder.add_clip(fk.FakeMediaPoolItem(
        resolve, {"Clip Name": "SHOT_0041.MP4", "Resolution": "5120x2880",
                  "FPS": 25.0, "Frames": "1200", "Video Codec": "H.265",
                  "Bit Depth": "10", "Type": "Video + Audio",
                  "File Path": "X:\\SHOT_0041.MP4"},
        markers={300: {"color": "Blue", "duration": 50, "name": "m",
                       "note": "", "customData": ""}},
        mark_in_out={"video": {"in": 10, "out": 99}}))
    project.media_pool.current_folder.add_clip(fk.FakeMediaPoolItem(
        resolve, {"Clip Name": "SHOT_0044.MP4", "Resolution": "5120x2880",
                  "FPS": 25.0, "Frames": "1800", "Video Codec": "H.265",
                  "Bit Depth": "10", "Type": "Video",
                  "File Path": "X:\\SHOT_0044.MP4"}))
    return resolve


class RefusalTests(unittest.TestCase):
    def test_unknown_call_is_refused(self):
        resolve = world()
        with self.assertRaises(fk.FakeApiError):
            resolve.GetProjectManager().Frobnicate()

    def test_real_call_outside_the_table_is_refused(self):
        project = world().GetProjectManager().GetCurrentProject()
        with self.assertRaises(fk.FakeApiError):
            project.DeleteAllRenderJobs()

    def test_wrong_arguments_are_refused(self):
        resolve = world()
        pm = resolve.GetProjectManager()
        with self.assertRaises(fk.FakeApiError):
            pm.SaveProject(True)
        with self.assertRaises(fk.FakeApiError):
            pm.CreateProject()
        with self.assertRaises(fk.FakeApiError):
            pm.CreateProject(name="x")
        with self.assertRaises(fk.FakeApiError):
            resolve.GetEffectsList("video", "extra")

    def test_keyword_arguments_by_real_name_are_accepted(self):
        pm = world().GetProjectManager()
        self.assertIsNotNone(pm.CreateProject(projectName="New one"))

    def test_unknown_dict_keys_are_refused(self):
        resolve = world()
        project = resolve.GetProjectManager().GetCurrentProject()
        pool = project.GetMediaPool()
        clip = pool.GetCurrentFolder().GetClipList()[0]
        timeline = pool.CreateEmptyTimeline("T")
        with self.assertRaises(fk.FakeApiError):
            pool.AppendToTimeline([{"mediaPoolItem": clip, "start": 0}])
        with self.assertRaises(fk.FakeApiError):
            pool.AppendToTimeline({"mediaPoolItem": clip})
        items = pool.AppendToTimeline([{"mediaPoolItem": clip,
                                        "startFrame": 100, "endFrame": 299,
                                        "mediaType": 1}])
        with self.assertRaises(fk.FakeApiError):
            items[0].AddTransition({"type": "Cross Dissolve", "speed": 2})
        with self.assertRaises(fk.FakeApiError):
            timeline.SetSettings({"timelineColour": "red"})

    def test_fixture_data_must_use_real_keys(self):
        with self.assertRaises(fk.FakeApiError):
            fk.FakeMediaPoolItem(world(), {"Clip Nmae": "typo"})

    def test_fake_surface_matches_the_table_exactly(self):
        for cls_name, methods in api.CALLS.items():
            fake_cls = fk.FAKE_CLASSES[cls_name]
            public = {n for n in dir(fake_cls)
                      if n[:1].isupper() and callable(getattr(fake_cls, n))
                      and n not in api.CONSTANTS}
            wanted = set(methods) | set(api.LIVE_SCRIPT_CALLS.get(
                cls_name, {})) | set(api.DEPRECATED_CALLS.get(cls_name, {}))
            self.assertEqual(public, wanted, cls_name)

    def test_fake_fusion_surface_matches_its_table_exactly(self):
        for cls_name, methods in api.FUSION_CALLS.items():
            fake_cls = fk.FAKE_FUSION_CLASSES[cls_name]
            public = {n for n in dir(fake_cls)
                      if n[:1].isupper() and callable(getattr(fake_cls, n))}
            self.assertEqual(public, set(methods), cls_name)

    def test_photo_album_item_exports_a_picture(self):
        resolve = world()
        resolve.import_any_photo = True
        project = resolve.GetProjectManager().GetCurrentProject()
        pool = project.GetMediaPool()
        clips = pool.ImportMedia(["X:\\a.JPG"])
        album = pool.CreatePhotoAlbumFromPhotos("Mine", clips)
        item = album.GetPhotoList()[0]
        back = item.ExportFrame({"outputType": "encodedString",
                                 "encodedImageFormat": "png",
                                 "maxDimension": 64})
        self.assertTrue(back["success"])
        self.assertTrue(base64.b64decode(back["data"]).startswith(b"\x89PNG"))
        with self.assertRaises(fk.FakeApiError):
            item.ExportFrame(0, {})

    def test_fusion_title_text_is_reached_by_documented_calls(self):
        resolve = world()
        pool = resolve.GetProjectManager().GetCurrentProject().GetMediaPool()
        timeline = pool.CreateEmptyTimeline("T")
        item = timeline.InsertFusionTitleIntoTimeline("Text+")
        comp = item.GetFusionCompByIndex(1)
        self.assertIsNone(item.GetFusionCompByIndex(2))
        out = comp.FindTool(api.FUSION_MEDIA_OUT)
        self.assertIsNone(comp.FindTool("Nope"))
        text = out.Input.GetConnectedOutput().GetTool()
        self.assertTrue(text.SetInput(api.FUSION_TEXT_INPUT, "Hi there"))
        self.assertEqual(text.GetInput(api.FUSION_TEXT_INPUT), "Hi there")
        self.assertIsNone(text.GetInput("NoSuchInput"))
        with self.assertRaises(fk.FakeApiError):
            text.FindTool("x")

    def test_items_read_again_are_new_objects_with_the_same_id(self):
        resolve = world()
        pool = resolve.GetProjectManager().GetCurrentProject().GetMediaPool()
        timeline = pool.CreateEmptyTimeline("T")
        clip = pool.GetCurrentFolder().GetClipList()[1]
        item, = pool.AppendToTimeline([{"mediaPoolItem": clip}])
        again, = timeline.GetItemListInTrack("video", 1)
        self.assertIsNot(again, item)
        self.assertEqual(again.GetUniqueId(), item.GetUniqueId())
        self.assertTrue(timeline.DeleteClips([again]))
        self.assertEqual(timeline.GetItemListInTrack("video", 1), [])

    def test_render_range_lands_on_the_current_timelines_marks(self):
        resolve = world()
        project = resolve.GetProjectManager().GetCurrentProject()
        timeline = project.GetMediaPool().CreateEmptyTimeline("T")
        project.SetRenderSettings({"SelectAllFrames": False, "MarkIn": 5,
                                   "MarkOut": 9})
        self.assertEqual(timeline.GetMarkInOut()["video"],
                         {"in": 5, "out": 9})

    def test_saving_a_never_saved_project_is_refused(self):
        # Stands in for Resolve's "Save Current Project" box, which blocks.
        resolve = fk.FakeResolve()
        resolve.add_unsaved_project()
        pm = resolve.GetProjectManager()
        self.assertNotIn("Untitled Project",
                         pm.GetProjectListInCurrentFolder())
        with self.assertRaises(fk.FakeApiError):
            pm.SaveProject()
        self.assertEqual(len(resolve.refusals), 1)

    def test_constants_are_present(self):
        resolve = world()
        for name in api.CONSTANTS:
            self.assertIsNotNone(getattr(resolve, name))


class BehaviourTests(unittest.TestCase):
    def setUp(self):
        self.resolve = world()
        self.pm = self.resolve.GetProjectManager()
        self.project = self.pm.GetCurrentProject()
        self.pool = self.project.GetMediaPool()
        self.clips = self.pool.GetCurrentFolder().GetClipList()

    def test_script_module_connects_or_not(self):
        self.assertIs(fk.FakeScriptModule(self.resolve).scriptapp("Resolve"),
                      self.resolve)
        self.assertIsNone(fk.FakeScriptModule(None).scriptapp("Resolve"))

    def test_read_clip_facts_and_marks(self):
        clip = self.clips[0]
        self.assertEqual(clip.GetName(), "SHOT_0041.MP4")
        self.assertEqual(clip.GetClipProperty()["Resolution"], "5120x2880")
        self.assertEqual(clip.GetMarkers()[300]["duration"], 50)
        self.assertEqual(clip.GetMarkInOut(), {"video": {"in": 10, "out": 99}})
        self.assertTrue(clip.GetUniqueId())

    def test_timeline_names_are_unique_and_new(self):
        first = self.pool.CreateEmptyTimeline("DRS Edit")
        self.assertIsNotNone(first)
        self.assertIsNone(self.pool.CreateEmptyTimeline("DRS Edit"))
        self.assertEqual(self.project.GetTimelineCount(), 1)
        self.assertIs(self.project.GetCurrentTimeline(), first)

    def test_append_places_source_range_with_exclusive_end(self):
        # Seen in 21.2.0.6: endFrame is excluded.
        timeline = self.pool.CreateEmptyTimeline("T")
        items = self.pool.AppendToTimeline([
            {"mediaPoolItem": self.clips[0], "startFrame": 100,
             "endFrame": 300, "mediaType": 1}])
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item.GetType(), "video")
        self.assertEqual(item.GetDuration(), 200)
        self.assertEqual(item.GetSourceStartFrame(), 100)
        self.assertEqual(item.GetSourceEndFrame(), 300)
        self.assertEqual(item.GetLeftOffset(), 100)
        self.assertEqual(item.GetRightOffset(), 1200 - 300)
        self.assertEqual(item.GetStart(), timeline.GetStartFrame())
        self.assertEqual([i.GetUniqueId() for i in
                          timeline.GetItemListInTrack("video", 1)],
                         [item.GetUniqueId()])
        self.assertIs(item.GetMediaPoolItem(), self.clips[0])

    def test_append_with_audio_returns_only_the_video_item(self):
        # Seen in 21.2.0.6: AppendToTimeline returns only the video item;
        # its sound is on the audio track, reached by GetLinkedItems.
        timeline = self.pool.CreateEmptyTimeline("T")
        items = self.pool.AppendToTimeline(
            [{"mediaPoolItem": self.clips[0]}])
        self.assertEqual([i.GetType() for i in items], ["video"])
        linked = items[0].GetLinkedItems()
        self.assertEqual([i.GetType() for i in linked], ["audio"])
        self.assertEqual([i.GetUniqueId() for i in
                          timeline.GetItemListInTrack("audio", 1)],
                         [linked[0].GetUniqueId()])

    def test_append_returns_audio_only_with_the_old_switch(self):
        self.resolve.append_returns_audio = True
        self.pool.CreateEmptyTimeline("T")
        items = self.pool.AppendToTimeline(
            [{"mediaPoolItem": self.clips[0]}])
        self.assertEqual(sorted(i.GetType() for i in items),
                         ["audio", "video"])

    def test_built_in_transition_type_is_case_sensitive(self):
        # Seen in 21.2.0.6: "Dip to Color Dissolve" gives None; "Dip To
        # Color Dissolve" works and reads back with the capital T.
        resolve = fk.FakeResolve()
        project = resolve.add_project("P")
        clip = project.media_pool.current_folder.add_clip(
            fk.FakeMediaPoolItem(resolve, {"Clip Name": "a", "FPS": 25.0,
                                           "Frames": "1000",
                                           "Type": "Video"}))
        project.media_pool.CreateEmptyTimeline("T")
        a, _ = project.media_pool.AppendToTimeline([
            {"mediaPoolItem": clip, "startFrame": 100, "endFrame": 300},
            {"mediaPoolItem": clip, "startFrame": 500, "endFrame": 700}])
        options = {"category": "simple", "position": "end",
                   "alignment": "center", "duration": 12}
        self.assertIsNone(a.AddTransition(dict(
            options, type="Dip to Color Dissolve")))
        made = a.AddTransition(dict(options, type="Dip To Color Dissolve"))
        self.assertEqual(made.GetProperties()["TransitionType"],
                         "Dip To Color Dissolve")

    def test_title_insert_pushes_the_clips_later(self):
        # Seen live: the title lands on V1 at the playhead and pushes the
        # picture and sound later (125 frames at 25 fps, 300 at 59.94).
        timeline = self.pool.CreateEmptyTimeline("T")
        self.pool.AppendToTimeline([{"mediaPoolItem": self.clips[0],
                                     "startFrame": 0, "endFrame": 500}])
        title = timeline.InsertFusionTitleIntoTimeline("Text+")
        self.assertEqual(title.GetTrackTypeAndIndex(), ["video", 1])
        self.assertEqual(title.GetDuration(), 125)
        self.assertEqual(title.GetStart(), timeline.GetStartFrame())
        clip_items = [i for i in timeline.all_items() if i.clip is
                      self.clips[0]]
        self.assertEqual([i.GetStart() for i in clip_items],
                         [timeline.GetStartFrame() + 125] * 2)

    def test_title_length_follows_the_timeline_rate(self):
        self.project.frame_rate = 59.94
        timeline = self.pool.CreateEmptyTimeline("T")
        title = timeline.InsertFusionTitleIntoTimeline("Text+")
        self.assertEqual(title.GetDuration(), 300)

    def test_a_timeline_can_be_laid_as_a_clip(self):
        card = self.pool.CreateEmptyTimeline("Card")
        card.InsertFusionTitleIntoTimeline("Text+")
        mpi = card.GetMediaPoolItem()
        main = self.pool.CreateEmptyTimeline("Main")
        self.pool.AppendToTimeline([{"mediaPoolItem": self.clips[0],
                                     "startFrame": 0, "endFrame": 500}])
        self.assertTrue(main.AddTrack("video"))
        laid = self.pool.AppendToTimeline([{
            "mediaPoolItem": mpi, "trackIndex": 2,
            "recordFrame": main.GetStartFrame(), "startFrame": 0,
            "endFrame": 125, "mediaType": 1}])
        self.assertEqual(len(laid), 1)
        self.assertEqual(laid[0].GetTrackTypeAndIndex(), ["video", 2])
        self.assertEqual(laid[0].GetDuration(), 125)
        self.assertEqual(laid[0].GetLinkedItems(), [])

    def test_transition_reads_back_and_can_be_made_to_fail(self):
        self.pool.CreateEmptyTimeline("T")
        a, b = self.pool.AppendToTimeline([
            {"mediaPoolItem": self.clips[0], "startFrame": 100,
             "endFrame": 299, "mediaType": 1},
            {"mediaPoolItem": self.clips[1], "startFrame": 100,
             "endFrame": 299, "mediaType": 1}])
        made = a.AddTransition({"type": "Cross Dissolve",
                                "category": "simple", "position": "end",
                                "alignment": "center", "duration": 12})
        self.assertEqual(made.GetType(), "transition")
        self.assertEqual(made.GetProperties()["TransitionType"],
                         "Cross Dissolve")
        self.assertIsNone(b.AddTransition({"type": "Unknown",
                                           "category": "fusion",
                                           "position": "start",
                                           "alignment": "center",
                                           "duration": 12}))
        self.resolve.readback_override["Slide"] = "Cross Dissolve"
        wrong = b.AddTransition({"type": "Slide", "category": "fusion",
                                 "position": "end", "alignment": "center",
                                 "duration": 12})
        self.assertEqual(wrong.GetProperties()["TransitionType"],
                         "Cross Dissolve")

    def test_transition_longer_than_handles_fails(self):
        self.pool.CreateEmptyTimeline("T")
        a, = self.pool.AppendToTimeline([
            {"mediaPoolItem": self.clips[0], "startFrame": 0, "endFrame": 199,
             "mediaType": 1}])
        self.assertIsNone(a.AddTransition({"type": "Cross Dissolve",
                                           "category": "simple",
                                           "position": "start",
                                           "alignment": "center",
                                           "duration": 12}))

    def test_lut_needs_refresh_and_reads_back(self):
        self.pool.CreateEmptyTimeline("T")
        item, = self.pool.AppendToTimeline([{"mediaPoolItem": self.clips[1]}])
        graph = item.GetNodeGraph()
        lut = "Maker\\Maker Log to Rec.709 V1.cube"
        self.assertFalse(graph.SetLUT(1, lut))
        self.assertTrue(self.project.RefreshLUTList())
        self.assertTrue(graph.SetLUT(1, lut))
        self.assertEqual(graph.GetLUT(1), lut)
        self.assertFalse(graph.SetLUT(2, lut))
        self.assertEqual(graph.GetNumNodes(), 1)

    def test_failure_injection(self):
        self.resolve.failures["ProjectManager.SaveProject"] = False
        self.assertFalse(self.pm.SaveProject())
        del self.resolve.failures["ProjectManager.SaveProject"]
        self.assertTrue(self.pm.SaveProject())

    def test_render_job_flow(self):
        self.pool.CreateEmptyTimeline("T")
        self.assertTrue(self.project.LoadRenderPreset("Sample Video"))
        self.assertFalse(self.project.LoadRenderPreset("Missing"))
        self.assertTrue(self.project.SetRenderSettings(
            {"TargetDir": "X:\\out", "CustomName": "Coast",
             "UseUniqueFilenames": True}))
        job = self.project.AddRenderJob()
        self.assertTrue(job)
        self.assertTrue(self.project.StartRendering([job]))
        states = [self.project.GetRenderJobStatus(job)["JobStatus"]
                  for _ in range(3)]
        self.assertEqual(states, ["Ready for background render",
                                  "Rendering", "Complete"])
        self.assertEqual(self.resolve.started_jobs, [[job]])

    def test_export_frame_encoded(self):
        result = self.clips[0].ExportFrame(0, {"outputType": "encodedString",
                                               "encodedImageFormat": "png",
                                               "maxDimension": 64})
        self.assertTrue(result["success"])
        picture = base64.b64decode(result["data"])
        self.assertTrue(picture.startswith(b"\x89PNG"))
        self.resolve.failures["MediaPoolItem.ExportFrame"] = {
            "success": False, "error": "No frame"}
        self.assertFalse(self.clips[0].ExportFrame(0)["success"])

    def test_create_project_refuses_existing_name(self):
        self.assertIsNone(self.pm.CreateProject("City Weekend"))
        self.assertIn("City Weekend",
                      self.pm.GetProjectListInCurrentFolder())

    def test_import_media(self):
        self.resolve.importable.add("X:\\new\\a.mp4")
        made = self.pool.ImportMedia(["X:\\new\\a.mp4",
                                      "X:\\new\\missing.mp4"])
        self.assertEqual([m.GetName() for m in made], ["a.mp4"])

    def test_import_media_dict_form_returns_nothing(self):
        # Seen in 21.2.0.6.
        self.resolve.importable.add("X:\\new\\a.mp4")
        self.assertFalse(self.pool.ImportMedia(
            [{"FilePath": "X:\\new\\a.mp4"}]))

    def test_pages_and_versions(self):
        self.assertTrue(self.resolve.OpenPage("fairlight"))
        self.assertEqual(self.resolve.GetCurrentPage(), "fairlight")
        self.assertFalse(self.resolve.OpenPage("kitchen"))
        self.assertTrue(self.resolve.IsStudio())
        self.assertTrue(self.resolve.GetVersionString().startswith("21.2"))
        self.assertEqual(self.resolve.GetEffectsList()[0]["name"], "Slide")

    def test_timeline_tracks_and_delete_own_items(self):
        timeline = self.pool.CreateEmptyTimeline("Two tracks")
        self.assertTrue(timeline.AddTrack("video"))
        self.assertEqual(timeline.GetTrackCount("video"), 2)
        over = self.pool.AppendToTimeline([{"mediaPoolItem": self.clips[0],
                                            "trackIndex": 2}])
        self.assertTrue(timeline.DeleteClips(over))
        self.assertIsNotNone(timeline.GrabStill())

    def test_call_log_records_calls(self):
        self.pm.SaveProject()
        self.assertIn(("ProjectManager", "SaveProject", ()),
                      self.resolve.calls)


class SeenInResolve2126Tests(unittest.TestCase):
    """The fake does what Resolve 21.2.0.6 was seen to do."""

    def setUp(self):
        self.resolve = world()
        self.pm = self.resolve.GetProjectManager()

    def clip(self, project, fps, frames=1000):
        return project.media_pool.current_folder.add_clip(
            fk.FakeMediaPoolItem(self.resolve, {
                "Clip Name": "c.MP4", "Resolution": "3840x2160", "FPS": fps,
                "Frames": str(frames), "Type": "Video"}))

    def test_new_project_rate_and_set_setting_rules(self):
        project = self.pm.CreateProject("Fresh")
        self.assertEqual(project.GetSetting("timelineFrameRate"), 24.0)
        self.clip(project, 59.94)  # clips imported: still settable
        self.assertTrue(project.SetSetting("timelineFrameRate", "59.94"))
        self.assertAlmostEqual(project.GetSetting("timelineFrameRate"),
                               59.94)
        first = project.GetMediaPool().CreateEmptyTimeline("A")
        self.assertAlmostEqual(first.GetSettings()["timelineFrameRate"],
                               59.94)
        self.assertFalse(project.SetSetting("timelineFrameRate", "29.97"))
        self.assertAlmostEqual(project.GetSetting("timelineFrameRate"),
                               59.94)
        self.assertTrue(project.SetSetting("timelineFrameRate", "25"))
        second = project.GetMediaPool().CreateEmptyTimeline("B")
        self.assertEqual(second.GetSettings()["timelineFrameRate"], 25.0)
        self.assertAlmostEqual(first.GetSettings()["timelineFrameRate"],
                               59.94)

    def test_timeline_set_settings_refuses_fractional_rates(self):
        project = self.pm.CreateProject("Fresh")
        project.SetSetting("timelineFrameRate", "59.94")
        timeline = project.GetMediaPool().CreateEmptyTimeline("A")
        size = {"useCustomSettings": "1", "timelineResolutionWidth": "3840",
                "timelineResolutionHeight": "2160"}
        self.assertTrue(timeline.SetSettings(size))
        self.assertFalse(timeline.SetSettings(
            dict(size, timelineFrameRate="59.94")))
        back = timeline.GetSettings()
        self.assertAlmostEqual(back["timelineFrameRate"], 59.94)
        self.assertEqual(back["timelineResolutionWidth"], "3840")
        other = project.GetMediaPool().CreateEmptyTimeline("B")
        for rate in ("59.94", "29.97", "23.976"):
            self.assertFalse(other.SetSettings(
                dict(size, timelineFrameRate=rate)))
        for rate in ("25", "50", "60"):
            self.assertTrue(other.SetSettings(
                dict(size, timelineFrameRate=rate)))
            self.assertEqual(other.GetSettings()["timelineFrameRate"],
                             float(rate))

    def test_append_end_excluded_not_clamped_and_rate_scaled(self):
        project = self.pm.GetCurrentProject()  # 25 fps
        pool = project.GetMediaPool()
        same = self.clip(project, 25.0, 100)
        fast = self.clip(project, 50.0, 1000)
        pool.CreateEmptyTimeline("T")
        a, = pool.AppendToTimeline([{"mediaPoolItem": same,
                                     "startFrame": 37, "endFrame": 94}])
        self.assertEqual(a.GetDuration(), 57)
        long, = pool.AppendToTimeline([{"mediaPoolItem": same,
                                        "startFrame": 50, "endFrame": 150}])
        self.assertEqual(long.GetDuration(), 100)  # not clamped
        b, = pool.AppendToTimeline([{"mediaPoolItem": fast,
                                     "startFrame": 101, "endFrame": 202}])
        self.assertEqual(b.GetDuration(), 50)  # floor(101 * 25 / 50)
        self.assertEqual(b.GetLeftOffset(), 50)  # floor(101 * 25 / 50)

    def test_source_start_reads_low_at_59_94_but_offset_is_right(self):
        project = self.pm.CreateProject("Fresh")
        project.SetSetting("timelineFrameRate", "59.94")
        drone = self.clip(project, 59.94, 2000)
        pool = project.GetMediaPool()
        pool.CreateEmptyTimeline("T")
        for start in (60, 61, 121, 122, 154, 155):
            item, = pool.AppendToTimeline([{"mediaPoolItem": drone,
                                            "startFrame": start,
                                            "endFrame": start + 100}])
            low = start in (61, 121, 122, 154)
            self.assertEqual(item.GetSourceStartFrame(),
                             start - 1 if low else start)
            self.assertEqual(item.GetLeftOffset(), start)
            self.assertEqual(item.GetDuration(), 100)

    def test_replace_key_refused_for_video_presets_only(self):
        project = self.pm.GetCurrentProject()
        project.GetMediaPool().CreateEmptyTimeline("T")
        project.LoadRenderPreset("Sample Video")
        self.assertFalse(project.SetRenderSettings(
            {"CustomName": "A", "ReplaceExistingFilesInPlace": False}))
        self.assertTrue(project.SetRenderSettings({"CustomName": "A"}))
        project.LoadRenderPreset("Sample Still")
        self.assertTrue(project.SetRenderSettings(
            {"CustomName": "A", "ReplaceExistingFilesInPlace": False}))

    def test_render_job_list_names_and_same_name_replaces_file(self):
        import os

        from tests.helpers import TempDir
        project = self.pm.GetCurrentProject()
        project.GetMediaPool().CreateEmptyTimeline("T")
        project.LoadRenderPreset("Sample Video")
        with TempDir() as out:
            jobs = []
            for _ in range(2):
                project.SetRenderSettings({
                    "TargetDir": out, "CustomName": "Coast",
                    "UseUniqueFilenames": True})
                job = project.AddRenderJob()
                jobs.append(job)
                info = [j for j in project.GetRenderJobList()
                        if j["JobId"] == job][0]
                self.assertEqual(info["OutputFilename"],
                                 "Coast_V1-0001.mp4")
                self.assertEqual(info["TargetDir"], out)
                project.StartRendering([job])
                for _ in range(3):
                    project.GetRenderJobStatus(job)
            with open(os.path.join(out, "Coast_V1-0001.mp4"), "rb") as f:
                self.assertEqual(f.read(), b"rendered by " +
                                 jobs[1].encode("ascii"))
            self.assertEqual(os.listdir(out), ["Coast_V1-0001.mp4"])

    def test_delete_render_job_removes_only_that_job(self):
        project = self.pm.GetCurrentProject()
        project.GetMediaPool().CreateEmptyTimeline("T")
        keep, gone = project.AddRenderJob(), project.AddRenderJob()
        self.assertTrue(project.DeleteRenderJob(gone))
        self.assertFalse(project.DeleteRenderJob(gone))
        self.assertEqual([j["JobId"] for j in project.GetRenderJobList()],
                         [keep])


if __name__ == "__main__":
    unittest.main()
