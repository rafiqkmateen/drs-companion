"""0.4.5: Plan cuts remembers what it read from each video (no DRS).

The readings are kept in motion_memory.json beside Companion's settings,
looked up by the file's path, size and date. A stopped, failed or timed-out
reading is never kept. The file trims itself: a video that is gone or
changed while its drive is plugged in, anything unused for 90 days, and
past 300 videos the least recently used. Network paths are never looked at
(an offline share can hang), only aged out.
"""

import datetime
import json
import os
import threading
import time
import unittest

from drs_companion import startup
from drs_companion.__main__ import build_web
from drs_companion.adapter.resolve_adapter import AdapterError
from drs_companion.logic import motion_memory as mm
from drs_companion.testing import demo
from tests.fake_world import make_adapter, make_world, settings
from tests.helpers import TempDir
from tests.test_left_alone_faults import BlockingFfmpeg

DAY = datetime.date(2026, 12, 5)
SAMPLES = [(0.0, 0.1), (0.5, 0.25), (1.0, 0.05)]


class Disk:
    """Stand-in file facts: {path: (size, mtime_ns)} and drive states."""

    def __init__(self):
        self.files = {}
        self.drives = {}
        self.asked = []

    def stat(self, path):
        self.asked.append(path)
        return self.files.get(path)

    def drive(self, path):
        return self.drives.get(path[:2].upper(), mm.PRESENT)


class MemoryCase(unittest.TestCase):
    def setUp(self):
        self._tmp = TempDir()
        self.root = self._tmp.__enter__()
        self.addCleanup(self._tmp.__exit__, None, None, None)
        self.file = os.path.join(self.root, mm.FILE_NAME)
        self.disk = Disk()
        self.today = [DAY]

    def memory(self):
        return mm.MotionMemory(self.file, stat=self.disk.stat,
                               drive_state=self.disk.drive,
                               today=lambda: self.today[0])


class LookupTests(MemoryCase):
    def test_kept_reading_comes_back_as_it_was(self):
        self.disk.files["E:\\A.MP4"] = (100, 7)
        first = self.memory()
        first.add("E:\\A.MP4", SAMPLES)
        self.assertEqual(first.save(), "")
        again = self.memory()
        self.assertEqual(again.lookup("E:\\A.MP4"), SAMPLES)
        self.assertEqual(again.lookup("e:\\a.mp4"), SAMPLES)

    def test_changed_size_or_date_reads_again(self):
        self.disk.files["E:\\A.MP4"] = (100, 7)
        memory = self.memory()
        memory.add("E:\\A.MP4", SAMPLES)
        self.disk.files["E:\\A.MP4"] = (101, 7)
        self.assertIsNone(memory.lookup("E:\\A.MP4"))
        self.disk.files["E:\\A.MP4"] = (100, 8)
        self.assertIsNone(memory.lookup("E:\\A.MP4"))

    def test_a_file_that_cannot_be_read_is_not_kept(self):
        memory = self.memory()
        memory.add("E:\\gone.MP4", SAMPLES)
        self.assertEqual(memory.videos, {})

    def test_a_file_that_changed_during_the_reading_is_not_kept(self):
        self.disk.files["E:\\A.MP4"] = (100, 7)
        memory = self.memory()
        before = memory.facts("E:\\A.MP4")
        self.disk.files["E:\\A.MP4"] = (900, 8)  # the copy finished
        self.assertFalse(memory.add("E:\\A.MP4", SAMPLES, before))
        self.assertEqual(memory.videos, {})
        self.assertTrue(memory.add("E:\\A.MP4", SAMPLES,
                                   memory.facts("E:\\A.MP4")))

    def test_lookup_marks_it_used_today(self):
        self.disk.files["E:\\A.MP4"] = (100, 7)
        memory = self.memory()
        memory.add("E:\\A.MP4", SAMPLES)
        self.today[0] = DAY + datetime.timedelta(days=30)
        memory.lookup("E:\\A.MP4")
        entry = next(iter(memory.videos.values()))
        self.assertEqual(entry["used"], "2027-01-04")


class PruneTests(MemoryCase):
    def kept(self, *paths, used=DAY):
        memory = self.memory()
        for path in paths:
            self.disk.files.setdefault(path, (1, 1))
            memory.add(path, SAMPLES)
        for entry in memory.videos.values():
            entry["used"] = used.isoformat()
        return memory

    def test_unused_for_90_days_is_dropped(self):
        memory = self.kept("E:\\old.mp4", used=DAY -
                           datetime.timedelta(days=91))
        self.disk.files["E:\\new.mp4"] = (1, 1)
        memory.add("E:\\new.mp4", SAMPLES)
        memory.prune()
        self.assertEqual(list(memory.videos), [mm.key("E:\\new.mp4")])

    def test_89_days_is_kept(self):
        memory = self.kept("E:\\a.mp4", used=DAY -
                           datetime.timedelta(days=89))
        memory.prune()
        self.assertEqual(len(memory.videos), 1)

    def test_gone_file_on_a_plugged_in_drive_is_dropped(self):
        memory = self.kept("E:\\a.mp4")
        del self.disk.files["E:\\a.mp4"]
        memory.prune()
        self.assertEqual(memory.videos, {})

    def test_changed_file_on_a_plugged_in_drive_is_dropped(self):
        memory = self.kept("E:\\a.mp4")
        self.disk.files["E:\\a.mp4"] = (2, 1)
        memory.prune()
        self.assertEqual(memory.videos, {})

    def test_drive_not_plugged_in_keeps_it(self):
        memory = self.kept("F:\\a.mp4")
        del self.disk.files["F:\\a.mp4"]
        self.disk.drives["F:"] = mm.ABSENT
        memory.prune()
        self.assertEqual(len(memory.videos), 1)

    def test_network_paths_are_never_looked_at(self):
        memory = self.kept("\\\\nas\\share\\a.mp4", "N:\\b.mp4")
        self.disk.drives["N:"] = mm.NETWORK
        self.disk.asked.clear()
        memory.prune()
        self.assertEqual(self.disk.asked, [])
        self.assertEqual(len(memory.videos), 2)

    def test_network_paths_still_age_out(self):
        memory = self.kept("\\\\nas\\share\\a.mp4", used=DAY -
                           datetime.timedelta(days=91))
        memory.prune()
        self.assertEqual(memory.videos, {})

    def test_cap_drops_the_least_recently_used(self):
        memory = self.memory()
        oldest = mm.key("E:\\c007.mp4")
        for n in range(mm.MAX_VIDEOS):
            path = "E:\\c%03d.mp4" % n
            self.disk.files[path] = (1, 1)
            memory.add(path, SAMPLES)
        memory.videos[oldest]["used"] = (
            DAY - datetime.timedelta(days=50)).isoformat()
        self.disk.files["E:\\last.mp4"] = (1, 1)
        memory.add("E:\\last.mp4", SAMPLES)  # one over the cap
        memory.prune()
        self.assertEqual(len(memory.videos), mm.MAX_VIDEOS)
        self.assertNotIn(oldest, memory.videos)


class FileTests(MemoryCase):
    def test_unreadable_file_starts_empty_and_is_replaced(self):
        with open(self.file, "w", encoding="utf-8") as handle:
            handle.write("not json")
        self.disk.files["E:\\a.mp4"] = (1, 1)
        memory = self.memory()
        self.assertEqual(memory.videos, {})
        memory.add("E:\\a.mp4", SAMPLES)
        self.assertEqual(memory.save(), "")
        self.assertEqual(sorted(os.listdir(self.root)), [mm.FILE_NAME])
        with open(self.file, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["format"], mm.FORMAT)

    def test_other_method_or_format_starts_empty(self):
        self.disk.files["E:\\a.mp4"] = (1, 1)
        memory = self.memory()
        memory.add("E:\\a.mp4", SAMPLES)
        memory.save()
        with open(self.file, encoding="utf-8") as handle:
            data = json.load(handle)
        data["method"] = "something else"
        with open(self.file, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        self.assertEqual(self.memory().videos, {})

    def test_temp_file_name_is_fixed(self):
        self.assertEqual(mm.TEMP_NAME, "motion_memory.json.tmp")

    def test_no_file_means_nothing_is_written(self):
        memory = mm.MotionMemory(None)
        memory.add("E:\\a.mp4", SAMPLES)
        self.assertEqual(memory.save(), "")


class Counting:
    """Counts ffmpeg starts; prints a fixed reading."""

    started = []

    def __init__(self, command, **options):
        Counting.started.append(command)
        self.returncode = 0
        self.stdout = iter(["frame:0 pts:0 pts_time:0\n",
                            "lavfi.scene_score=0.2\n",
                            "frame:1 pts:1 pts_time:0.5\n",
                            "lavfi.scene_score=0.4\n"])
        self.stderr = _Empty()

    def poll(self):
        return 0

    def wait(self, timeout=None):
        return 0

    def kill(self):
        pass


class Failing(Counting):
    def wait(self, timeout=None):
        return 1


class _Empty:
    @staticmethod
    def read():
        return ""


class AdapterMemoryTests(MemoryCase):
    def setUp(self):
        super().setUp()
        Counting.started = []
        BlockingFfmpeg.started = []
        self.resolve, self.project, self.clips = make_world()
        for clip in self.clips:
            self.disk.files[clip.properties["File Path"]] = (500, 9)
        self.uids = [c.GetUniqueId() for c in self.clips]

    def adapter(self):
        adapter, log = make_adapter(self.resolve,
                                    motion_memory_file=self.file,
                                    file_stat=self.disk.stat,
                                    drive_state=self.disk.drive)
        adapter.list_clips()
        return adapter, log

    def plan(self, adapter, popen=Counting, cancel=None):
        return adapter.plan_cuts("automatic", self.uids, settings(),
                                 ffmpeg="ffmpeg.exe", popen=popen,
                                 cancel=cancel)

    def test_second_plan_reads_nothing_and_plans_the_same(self):
        adapter, log = self.adapter()
        first = self.plan(adapter)
        self.assertEqual(len(Counting.started), 2)
        again, log2 = self.adapter()  # Companion opened again
        second = self.plan(again)
        self.assertEqual(len(Counting.started), 2)
        self.assertEqual([(c.start, c.end) for c in first.cut_list.cuts],
                         [(c.start, c.end) for c in second.cut_list.cuts])
        self.assertTrue(any("Remembered 2 of 2" in t or
                            "Remembered all 2" in t for t in log2.texts()))

    def test_changed_video_is_read_again(self):
        adapter, _ = self.adapter()
        self.plan(adapter)
        self.disk.files[self.clips[0].properties["File Path"]] = (501, 9)
        self.plan(adapter)
        self.assertEqual(len(Counting.started), 3)

    def test_video_still_being_copied_is_not_remembered(self):
        path = self.clips[0].properties["File Path"]
        disk = self.disk

        class Growing(Counting):
            def __init__(self, command, **options):
                super().__init__(command, **options)
                if path in command:
                    disk.files[path] = (800, 10)  # grew while read
        adapter, _ = self.adapter()
        self.plan(adapter, popen=Growing)
        kept = mm.MotionMemory(self.file).videos
        self.assertNotIn(mm.key(path), kept)
        self.assertIn(mm.key(self.clips[1].properties["File Path"]), kept)

    def test_failed_read_is_not_kept(self):
        adapter, _ = self.adapter()
        self.plan(adapter, popen=Failing)
        self.assertEqual(mm.MotionMemory(self.file).videos, {})

    def test_stopped_read_is_not_kept(self):
        adapter, _ = self.adapter()
        cancel = threading.Event()
        errors = []

        def run():
            try:
                self.plan(adapter, popen=BlockingFfmpeg, cancel=cancel)
            except AdapterError as error:
                errors.append(error)
        thread = threading.Thread(target=run)
        thread.start()
        end = time.monotonic() + 10
        while not BlockingFfmpeg.started and time.monotonic() < end:
            time.sleep(0.02)
        cancel.set()
        thread.join(5)
        self.assertTrue(errors)
        self.assertEqual(self.memory().videos, {})

    def test_finished_clips_are_kept_when_a_later_one_is_stopped(self):
        adapter, _ = self.adapter()
        cancel = threading.Event()

        class FirstThenBlock(BlockingFfmpeg):
            calls = []

            def __new__(cls, command, **options):
                cls.calls.append(command)
                if len(cls.calls) == 1:
                    return Counting(command)
                return BlockingFfmpeg(command)
        errors = []

        def run():
            try:
                self.plan(adapter, popen=FirstThenBlock, cancel=cancel)
            except AdapterError as error:
                errors.append(error)
        thread = threading.Thread(target=run)
        thread.start()
        end = time.monotonic() + 10
        while not BlockingFfmpeg.started and time.monotonic() < end:
            time.sleep(0.02)
        cancel.set()
        thread.join(5)
        self.assertEqual(len(self.memory().videos), 1)


class PlacesTests(unittest.TestCase):
    def test_practice_run_keeps_its_own_file_in_its_sandbox(self):
        with TempDir() as root:
            places = startup.Places.sandbox(root)
            c = build_web(places, demo=demo.build_resolve(),
                          start_worker=False)
            try:
                self.assertEqual(c.adapter._motion_memory_file,
                                 os.path.join(root, mm.FILE_NAME))
            finally:
                c.shutdown()

    def test_practice_clips_can_be_remembered(self):
        stat = demo.practice_stat("C:\\Footage\\CLIP_0041.MP4")
        self.assertIsNotNone(stat)
        self.assertEqual(demo.practice_stat("C:\\Footage\\CLIP_0041.MP4"),
                         stat)


if __name__ == "__main__":
    unittest.main()
