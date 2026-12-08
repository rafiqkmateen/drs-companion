"""A demo world on the fake Resolve, matching the approved mock-up.

Used by ``python -m drs_companion --demo``, the screen tests and the
pictures. Everything it writes (LUT files, an invented transition pack)
goes inside the sandbox folder. The transition names are generic words; no
one else's pack is copied.
"""

from __future__ import annotations

import os
import threading
import time
import zipfile

from drs_companion.logic import pngwrite
from drs_companion.testing import fake_resolve as fk

SAMPLE_LUT = "Camera\\Sample Log to Rec709.cube"
PACK_TRANSITIONS = ("Diag Whip", "Spin", "Whip", "Zoom")
_COLOURS = {
    "CLIP_0041.MP4": ((127, 168, 216), (47, 111, 120)),
    "CLIP_0044.MP4": ((155, 192, 214), (63, 107, 72)),
    "CLIP_0042.MP4": ((224, 164, 106), (109, 90, 74)),
    "CLIP_0043.MP4": ((201, 182, 216), (74, 95, 134)),
    "IMG_0201.JPG": ((246, 196, 140), (88, 74, 70)),
    "IMG_0202.JPG": ((140, 186, 226), (52, 98, 110)),
    "IMG_0203.JPG": ((214, 226, 236), (70, 104, 66)),
    "IMG_0204.JPG": ((92, 84, 146), (230, 150, 100)),
    "IMG_0205.JPG": ((170, 206, 222), (110, 128, 74)),
    "IMG_0206.JPG": ((70, 96, 150), (226, 176, 120)),
}
# Photos the practice run (--demo) brings in by itself, as if picked in the
# file dialog. The fake Resolve takes any photo path, so no file is read.
DEMO_PHOTOS = tuple("C:\\Pictures\\IMG_%04d.JPG" % n for n in range(201, 207))


class SlowFfmpeg:
    """Stands in for ffmpeg in the practice run (``--demo`` only).

    Started like subprocess.Popen; it prints a scene score for each half
    second of a demo clip, taking about SECONDS per clip, so Plan cuts
    shows its moving bar, time left and "Reading clip 1 of 2". No file is
    read and nothing is started.
    """

    SECONDS = 4.0
    LENGTHS = {"CLIP_0041.MP4": 48.0, "CLIP_0044.MP4": 72.0,
               "CLIP_0042.MP4": 31.0, "CLIP_0043.MP4": 22.0,
               "CLIP_0045.MP4": 6.0, "CLIP_0046.MP4": 17.0}

    def __init__(self, command, **options):
        """Take the command ffmpeg would get; read the clip name from it."""
        path = command[command.index("-i") + 1] if "-i" in command else ""
        self._length = self.LENGTHS.get(os.path.basename(path), 30.0)
        self._stop = threading.Event()
        self.returncode = None
        self.stdout = self._lines()
        self.stderr = _Empty()

    def _lines(self):
        steps = max(1, int(self._length * 2))
        for step in range(steps):
            if self._stop.wait(self.SECONDS / steps):
                return
            seconds = step / 2.0
            yield "frame:%d pts:%d pts_time:%s\n" % (step, step, seconds)
            yield "lavfi.scene_score=%.6f\n" % ((step * 37 % 100) / 200.0)

    def poll(self):
        """Return None while it runs, then 0."""
        return self.returncode

    def wait(self, timeout=None):
        """Finish (the output was read)."""
        if self.returncode is None:
            self.returncode = -9 if self._stop.is_set() else 0
        return self.returncode

    def kill(self):
        """Stop at once."""
        self._stop.set()


class _Empty:
    @staticmethod
    def read():
        return ""


PRACTICE_FOOTAGE = "C:\\Footage\\"  # the practice clips' (made-up) folder


def practice_stat(path):
    """File facts for Plan cuts' memory in the practice run.

    The practice clips have no files, so each gets a fixed made-up size
    and date (the memory can then remember them); any other path is
    looked at as usual.
    """
    if str(path).upper().startswith(PRACTICE_FOOTAGE.upper()):
        name = os.path.basename(str(path)).upper()
        return (1000 + sum(ord(c) for c in name), 0)
    from drs_companion.logic.motion_memory import file_facts
    return file_facts(path)


def practice_drive(path):
    """Every drive counts as plugged in during the practice run."""
    from drs_companion.logic.motion_memory import PRESENT
    return PRESENT


def _props(name, frames, fps=25.0, res="5120x2880", codec="H.265",
           depth="10", kind="Video"):
    return {"Clip Name": name, "File Name": name, "Resolution": res,
            "FPS": fps, "Frames": str(frames), "Video Codec": codec,
            "Bit Depth": depth, "Type": kind,
            "File Path": "C:\\Footage\\" + name, "Start TC": "01:00:00:00"}


def _picture(item, frame, size):
    """Draw a small sky-and-ground picture that changes along the clip."""
    top, bottom = _COLOURS.get(item.properties.get("Clip Name"),
                               ((150, 150, 160), (60, 60, 70)))
    split = 0.35 + 0.3 * ((frame // 100) % 5) / 4
    width = max(8, int(size))
    height = max(4, width * 9 // 16)
    return pngwrite.png_bytes(pngwrite.gradient_pixels(width, height, top,
                                                       bottom, split))


def photo_picture(path):
    """Draw a practice photo's picture (its file does not exist)."""
    top, bottom = _COLOURS.get(os.path.basename(path),
                               ((150, 150, 160), (60, 60, 70)))
    return pngwrite.png_bytes(pngwrite.gradient_pixels(240, 135, top,
                                                       bottom, 0.4))


def write_sandbox_files(places):
    """Create the sandbox's LUT files and invented transition pack."""
    for relative in (SAMPLE_LUT, "Film\\Warm Look.cube",
                     "Film\\Cool Look.cube"):
        path = os.path.join(places.lut_root, relative)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("LUT_3D_SIZE 2\n")
    pack = os.path.join(places.template_roots[0], "Demo Moves.drfx")
    os.makedirs(os.path.dirname(pack), exist_ok=True)
    if not os.path.exists(pack):
        with zipfile.ZipFile(pack, "w") as archive:
            for name in PACK_TRANSITIONS:
                archive.writestr("Edit/Transitions/%s.setting" % name,
                                 "{ Tools = ordered() { %s = MacroOperator "
                                 "{ } } }" % name.replace(" ", ""))
    os.makedirs(places.downloads, exist_ok=True)
    os.makedirs(places.desktop, exist_ok=True)


def build_resolve():
    """Return a fake Resolve laid out like the mock-up."""
    resolve = fk.FakeResolve(
        render_presets=["H.264 Master", "Sample Video", "Sample Still"],
        luts=[SAMPLE_LUT, "Film\\Warm Look.cube", "Film\\Cool Look.cube"],
        effects=[{"category": "fusion", "id": "Fuse.Whip", "name": "Whip"}],
        transitions=fk.builtin_pairs([("Whip", "fusion"),
                                      ("Spin", "fusion"),
                                      ("Zoom", "fusion")]))
    resolve.picture_maker = _picture
    resolve.import_any_photo = True  # the demo takes any photo file path
    # Pretend projects for the Projects list (open and delete them there).
    for name in ("Beach Day", "Old Test", "Mountain Walk"):
        resolve.add_project(name, open=False)
    project = resolve.add_project("Sample Trip")
    folder = project.media_pool.current_folder
    clips = [
        _props("CLIP_0041.MP4", 1200),
        _props("CLIP_0044.MP4", 1800),
        _props("CLIP_0042.MP4", 1550, fps=50.0, res="3840x2160"),
        _props("CLIP_0043.MP4", 550, res="3840x2160", codec="H.264",
               depth="8"),
        _props("CLIP_0045.MP4", 150),
        _props("CLIP_0046.MP4", 425, res="1920x1080", codec="H.264",
               depth="8"),
        _props("Interview_take.mp4", 1500, res="1920x1080",
               kind="Video + Audio"),
        _props("Screen_capture.mp4", 1500, res="1920x1080",
               kind="Video + Audio"),
    ]
    for props in clips:
        folder.add_clip(fk.FakeMediaPoolItem(resolve, props))
    for number in range(1, 5):
        folder.add_clip(fk.FakeMediaPoolItem(resolve, {
            "Clip Name": "IMG_%04d.JPG" % (100 + number), "Type": "Still",
            "Resolution": "5120x2880", "Frames": "1"}))
    timeline = project.media_pool.CreateEmptyTimeline("Timeline 1")
    project.current_timeline = timeline
    return resolve


def preload_photos(controller, paths=DEMO_PHOTOS, timeout=None,
                   stop=None):
    """Bring the demo photos into the Photos view once Resolve is free.

    Practice run only (``--demo``): waits until the fake Resolve is
    connected (after the first-start screen) and idle, then runs the same
    ``photo_import`` action the Import button runs, and ticks the photos so
    the grid's "Ticked" filter shows them. Returns True when they are in.
    With no ``timeout`` it waits until ``stop`` is set (the app quits).
    """
    end = None if timeout is None else time.monotonic() + timeout
    while (end is None or time.monotonic() < end) and \
            not (stop and stop.is_set()):
        controller.pump()  # nobody may be polling the page yet
        status = controller.status
        if status and status.connected and not controller.busy and \
                controller.photos is not None:
            controller.photos.work._preview_reader = photo_picture
            ok, _ = controller.action("photo_import", {"paths": list(paths)})
            if ok:
                controller.wait_idle(30)
                ticked, _ = controller.action("photo_tick_all", {})
                return ticked
        time.sleep(0.2)
    return False


def start_photo_preload(controller):
    """Run ``preload_photos`` on a background thread; return the thread."""
    thread = threading.Thread(target=preload_photos, args=(controller,),
                              kwargs={"stop": controller.stopping},
                              daemon=True, name="demo-photos")
    thread.start()
    return thread
