"""The still photo's render names the file DRS will write."""

import os
import unittest

from tests.fake_world import clip_props, make_adapter, make_world
from tests.helpers import TempDir


# The still render's preset, as the person would choose it.
STILL = {"render_photo": True, "preset": "Sample Still"}


class RenderFileTests(unittest.TestCase):
    def test_render_file_is_target_folder_and_output_name(self):
        resolve, project, clips = make_world(extra_clips=[
            clip_props("Interview.mp4", 250, kind="Video + Audio",
                       res="1920x1080")])
        adapter, log = make_adapter(resolve)
        project.media_pool.CreateEmptyTimeline("Timeline 1")
        project.media_pool.AppendToTimeline([{"mediaPoolItem": clips[2]}])
        with TempDir() as out:
            plain = adapter.export_photo(out)
            result = adapter.export_photo(out, **STILL)
        self.assertEqual(plain.render_file, "")
        info = [j for j in project.GetRenderJobList()
                if j["JobId"] == result.job_id][0]
        self.assertEqual(result.render_file,
                         os.path.join(info["TargetDir"],
                                      info["OutputFilename"]))
        self.assertTrue(any(result.render_file in t for t in log.texts()))


if __name__ == "__main__":
    unittest.main()
