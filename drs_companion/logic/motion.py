"""Motion measurement with ffmpeg.

Resolve's API gives no motion data. When ffmpeg is found, it samples each
clip a few times a second at a small size and reports how much each sampled
frame differs from the one before (ffmpeg's scene score). Higher means more
movement. Without ffmpeg, the caller plans evenly spaced cuts and says so.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
from dataclasses import dataclass

SAMPLES_PER_SECOND = 2
TIMEOUT_SECONDS = 600  # the shortest per-clip limit (see time_limit)
STOP_POLL_SECONDS = 0.1  # how often a running read looks at its stop event
_FRAME = re.compile(r"pts_time:\s*([0-9.]+)")
_SCORE = re.compile(r"lavfi\.scene_score=\s*([0-9.]+)")


@dataclass(frozen=True)
class MotionResult:
    """Samples as ``[(seconds, score), ...]``, or None with a plain reason."""

    samples: list | None
    message: str


def time_limit(duration):
    """Return one clip's limit in seconds: 3 x its length, at least 600.

    An unknown or odd length gets the 600 seconds.
    """
    try:
        seconds = float(duration)
    except (TypeError, ValueError):
        return TIMEOUT_SECONDS
    if not seconds > 0 or seconds == float("inf"):
        return TIMEOUT_SECONDS
    return max(TIMEOUT_SECONDS, 3 * seconds)


def build_command(ffmpeg, path, per_second=SAMPLES_PER_SECOND):
    """Return the ffmpeg command that prints a scene score per sample.

    ``direct=1`` makes ffmpeg print each sample as it goes, so the
    progress can be followed.
    """
    graph = ("fps=%d,scale=160:-2,select='gte(scene,0)',"
             "metadata=print:file=-:direct=1" % per_second)
    return [ffmpeg, "-hide_banner", "-nostats", "-loglevel", "error",
            "-i", path, "-an", "-sn", "-dn", "-vf", graph, "-f", "null", "-"]


def parse_scene_scores(text):
    """Read ``[(seconds, score), ...]`` from ffmpeg's metadata print."""
    samples = []
    current = None
    for line in (text or "").splitlines():
        frame = _FRAME.search(line)
        if frame:
            current = float(frame.group(1))
            continue
        score = _SCORE.search(line)
        if score and current is not None:
            samples.append((current, float(score.group(1))))
            current = None
    return samples


def _stop(process):
    """End ``process`` if it still runs; never raises."""
    try:
        if process.poll() is None:
            process.kill()
    except Exception:  # noqa: BLE001 - already gone
        pass


def measure_motion(path, ffmpeg, popen=subprocess.Popen, timeout=None,
                   duration=None, progress=None, stop=None):
    """Measure motion in the video at ``path``; never raises.

    ffmpeg's output is read as it comes; ``progress(seconds)`` hears the
    clip time of each sample read. ffmpeg is stopped after ``timeout``
    seconds (by default ``time_limit(duration)``), as soon as the event
    ``stop`` is set, and on any way out.
    """
    name = os.path.basename(path or "") or "the clip"
    if not ffmpeg:
        return MotionResult(None, "FFmpeg was not found, so cuts are evenly "
                            "spaced.")
    if not path:
        return MotionResult(None, "The file of %s is not known, so its cuts "
                            "are evenly spaced." % name)
    limit = time_limit(duration) if timeout is None else timeout
    options = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE,
               "stdin": subprocess.DEVNULL, "text": True,
               "encoding": "utf-8", "errors": "replace"}
    if sys.platform == "win32":
        options["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        process = popen(build_command(ffmpeg, path), **options)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        return MotionResult(None, "FFmpeg could not read %s (%s), so its cuts "
                            "are evenly spaced." % (name, error))
    late = threading.Event()

    def too_long():
        late.set()
        _stop(process)
    timer = threading.Timer(limit, too_long)
    timer.daemon = True
    errors = []
    # stderr is read on its own thread, so a full pipe never blocks ffmpeg.
    drain = threading.Thread(
        target=lambda: errors.append(process.stderr.read() or ""),
        daemon=True)
    lines = []
    ended = threading.Event()

    def watch_stop():
        while not ended.wait(STOP_POLL_SECONDS):
            if stop.is_set():
                _stop(process)
                return
    try:
        timer.start()
        drain.start()
        if stop is not None:
            threading.Thread(target=watch_stop, daemon=True,
                             name="ffmpeg-stop").start()
        for line in process.stdout:
            lines.append(line)
            found = _FRAME.search(line) if progress else None
            if found:
                try:
                    progress(float(found.group(1)))
                except Exception:  # noqa: BLE001 - progress is only shown
                    pass
        code = process.wait()
    except Exception as error:  # noqa: BLE001 - never raises
        return MotionResult(None, "FFmpeg could not read %s (%s), so its cuts "
                            "are evenly spaced." % (name, error))
    finally:
        ended.set()
        timer.cancel()
        _stop(process)
        drain.join(2)
        for pipe in (process.stdout, process.stderr):
            try:
                pipe.close()
            except Exception:  # noqa: BLE001 - closing never stops it
                pass
    if late.is_set():
        return MotionResult(None, "FFmpeg took longer than %d seconds on %s, "
                            "so its cuts are evenly spaced." % (limit, name))
    if code != 0:
        detail = "".join(errors).strip().splitlines()
        reason = detail[-1] if detail else "no reason given"
        return MotionResult(None, "FFmpeg could not read %s (%s), so its cuts "
                            "are evenly spaced." % (name, reason))
    samples = parse_scene_scores("".join(lines))
    if not samples:
        return MotionResult(None, "FFmpeg found no pictures in %s, so its "
                            "cuts are evenly spaced." % name)
    return MotionResult(samples, "Motion measured in %s." % name)
