"""A shared fake Resolve world for the adapter tests."""

import datetime

from drs_companion.adapter.resolve_adapter import ResolveAdapter
from drs_companion.logic.luts import LutEntry
from drs_companion.logic.settings import Settings
from drs_companion.testing import fake_resolve as fk

LUT_REL = "Maker\\Maker Log to Rec.709 V1.cube"
LUT = LutEntry("Maker Log to Rec.709 V1", LUT_REL,
               "R:\\LUT\\" + LUT_REL)
NOW = datetime.datetime(2026, 11, 27, 9, 14, 2)
ENV = {"USERPROFILE": r"X:\Profiles\someone", "PROGRAMDATA": r"X:\PD",
       "APPDATA": r"X:\AD", "PROGRAMFILES": r"X:\PF"}


def clip_props(name, frames, fps=25.0, kind="Video", res="5120x2880"):
    """Return fixture clip properties."""
    return {"Clip Name": name, "File Name": name, "Resolution": res,
            "FPS": fps, "Frames": str(frames), "Video Codec": "H.265",
            "Bit Depth": "10", "Type": kind, "File Path": "X:\\" + name,
            "Start TC": "01:00:00:00"}


def make_world(extra_clips=(), transitions=None):
    """Return (resolve, project, clips) with two 25 fps drone clips."""
    resolve = fk.FakeResolve(
        render_presets=["H.264 Master", "Sample Video", "Sample Still"],
        luts=[LUT_REL],
        effects=[{"category": "fusion", "id": "Fuse.Slide", "name": "Slide"}],
        transitions=transitions or fk.builtin_pairs([("Slide", "fusion")]))
    project = resolve.add_project("City Weekend")
    folder = project.media_pool.current_folder
    clips = [folder.add_clip(fk.FakeMediaPoolItem(
        resolve, clip_props("SHOT_0041.MP4", 1200),
        markers={300: {"duration": 50}, 900: {"duration": 100}},
        mark_in_out={"video": {"in": 10, "out": 99}})),
        folder.add_clip(fk.FakeMediaPoolItem(
            resolve, clip_props("SHOT_0044.MP4", 1800)))]
    for props in extra_clips:
        clips.append(folder.add_clip(fk.FakeMediaPoolItem(resolve, props)))
    return resolve, project, clips


class LogSink(list):
    """Collects log lines; ``texts()`` gives the shown text."""

    def __call__(self, line):
        """Keep one line."""
        self.append(line)

    def texts(self, level=None):
        """Return the messages, optionally of one level."""
        return [line.message for line in self
                if level is None or line.level == level]


def make_adapter(resolve, **kwargs):
    """Return (adapter, log sink) connected to ``resolve``."""
    log = LogSink()
    options = dict(script_module=fk.FakeScriptModule(resolve), env=ENV,
                   log=log, file_size=lambda path: None,
                   process_check=lambda: True, now=lambda: NOW,
                   sleep=lambda seconds: None)
    options.update(kwargs)
    adapter = ResolveAdapter(**options)
    adapter.connect()
    return adapter, log


def settings(**changes):
    """Return Settings with test changes."""
    return Settings(**changes)


def calls_named(resolve, cls, method):
    """Return the recorded calls of one Resolve method."""
    return [c for c in resolve.calls if c[0] == cls and c[1] == method]


def fake_embedded(path, max_bytes=None):
    """Stand in for the picture reader: a tiny picture for any file."""
    return b"\xff\xd8fake-preview\xff\xd9"


def fake_previews(cls):
    """Class decorator: photo pictures read from "files" succeed (fake)."""
    from unittest import mock
    from drs_companion.logic import dngpreview
    return mock.patch.object(dngpreview, "embedded_preview",
                             new=fake_embedded)(cls)


class _IdleHandle:
    """A stand-in process handle: nothing written; ``kill(pid)`` ends it."""

    def __init__(self, pid, kill):
        self.pid, self.kill = pid, kill

    def gone(self):
        return False

    def written(self):
        return 0

    def terminate(self):
        try:
            self.kill(self.pid)
        except OSError:
            return False
        return True

    def close(self):
        pass


def idle_copies(found, kill=lambda pid: None):
    """A 0.4.17 RenderCopies over ``found`` [(pid, start, kind)].

    Every render copy in it has already been read IDLE_GAPS times, a gap
    apart, and writes nothing, so the next look finds it idle; ``found``
    may also be a function that raises. Ending one calls
    ``kill(pid)``. No real process is read or ended.
    """
    from drs_companion.adapter import connection
    clock = [0.0]
    listing = found if callable(found) else (lambda: list(found))
    copies = connection.RenderCopies(
        processes=listing, opener=lambda pid, made: _IdleHandle(pid, kill),
        clock=lambda: clock[0])
    for _ in range(connection.IDLE_GAPS):
        copies.look()
        clock[0] += connection.IDLE_GAP_SECONDS
    return copies
