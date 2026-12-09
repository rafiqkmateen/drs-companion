"""0.4.10: the Still photo's extra render works with a video preset, and
still never replaces a file; the version moves to 0.4.10.
"""

import os
import unittest

from drs_companion.logic import requirements as req
from tests.fake_world import calls_named
from tests.helpers import TempDir
from tests.test_still_render_back import BackCase

KEY = "ReplaceExistingFilesInPlace"


class PhotoRenderPresetTests(BackCase):
    def export(self, out, preset):
        return self.adapter.export_photo(out, render_photo=True,
                                         preset=preset)

    def sent_settings(self):
        return [c[2][0] for c in calls_named(self.resolve, "Project",
                                             "SetRenderSettings")]

    def test_a_video_preset_renders_the_photo(self):
        # Real DRS refuses the replace setting for video presets (the fake
        # does too), which stopped this render before.
        with TempDir() as out:
            result = self.export(out, "Sample Video")
            self.assertTrue(result.job_id, self.log.texts())
            self.assertTrue(self.follow(result.job_id).done)
        self.assertFalse(any(KEY in s for s in self.sent_settings()))

    def test_a_still_preset_still_renders(self):
        with TempDir() as out:
            result = self.export(out, "Sample Still")
            self.assertTrue(result.job_id, self.log.texts())
        self.assertFalse(any(KEY in s for s in self.sent_settings()))

    def test_an_existing_file_is_never_replaced(self):
        # A file of the job's own name appears just as the job is added:
        # the job is dropped and the next name is used; the file stays.
        for preset in ("Sample Video", "Sample Still"):
            with self.subTest(preset), TempDir() as out:
                add = self.project.AddRenderJob
                planted = []

                def add_and_plant():
                    job = add()
                    if not planted:
                        name = [j["OutputFilename"] for j in
                                self.project.GetRenderJobList()
                                if j["JobId"] == job][0]
                        path = os.path.join(out, name)
                        with open(path, "wb") as handle:
                            handle.write(b"the person's own file")
                        planted.append(path)
                    return job
                self.project.AddRenderJob = add_and_plant
                try:
                    result = self.export(out, preset)
                finally:
                    self.project.AddRenderJob = add
                self.assertTrue(result.job_id, self.log.texts())
                self.assertTrue(self.follow(result.job_id).done)
                with open(planted[0], "rb") as handle:
                    self.assertEqual(handle.read(), b"the person's own file")
                # The saved photo, the planted file and the render.
                self.assertEqual(len(os.listdir(out)), 3, os.listdir(out))


# The version pin moved to test_0411_fixes.py in 0.4.11.
class VersionTests(unittest.TestCase):
    def test_0410_counts_as_newer_than_049(self):
        self.assertEqual(req.newer_version("v0.4.10", "0.4.9"), "0.4.10")
        self.assertIsNone(req.newer_version("v0.4.9", "0.4.10"))
        self.assertIsNone(req.newer_version("v0.4.10", "0.4.10"))
        self.assertEqual(req.newer_version("v0.4.11", "0.4.10"), "0.4.11")


if __name__ == "__main__":
    unittest.main()
