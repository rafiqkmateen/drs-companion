"""The top bar counts videos and photos, not timelines or albums."""

import unittest

from drs_companion.testing import fake_resolve as fk
from tests.fake_world import clip_props, make_adapter, make_world


class CountTests(unittest.TestCase):
    def test_counts_by_type_skipping_timelines_and_albums(self):
        still = clip_props("SHOT_0004.DNG", 1, kind="Still")
        resolve, project, clips = make_world(extra_clips=[
            still, clip_props("Talk.mp4", 250, kind="Video + Audio")])
        folder = project.media_pool.current_folder
        folder.add_clip(fk.FakeMediaPoolItem(
            resolve, {"Clip Name": "Timeline 1", "Type": "Timeline"}))
        project.media_pool.CreatePhotoAlbumFromPhotos("Album", [clips[2]])
        adapter, _ = make_adapter(resolve)
        status = adapter.status()
        self.assertEqual((status.clip_count, status.video_count,
                          status.photo_count), (4, 3, 1))
        self.assertEqual(status.project_id, project.uid)


if __name__ == "__main__":
    unittest.main()
