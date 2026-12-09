"""Clip facts, the clip list rows and Auto-Pick ranking.

Resolve's clip properties hold no data rate and no log flag, so the data
rate is worked out from the file size and length, and log footage is
recognised from the bit depth and the input gamma or colour space names.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from drs_companion.logic import timecode

MIN_PART_SECONDS = 1  # The shortest part a clip must offer beyond its handles.


@dataclass
class ClipFacts:
    """What the app needs to know about one Media Pool clip."""

    uid: str
    name: str
    width: int = 0
    height: int = 0
    fps: float | None = None
    codec: str = ""
    bit_depth: int = 0
    frames: int = 0
    file_path: str = ""
    is_video: bool = False
    is_log: bool = False
    data_rate: float | None = None  # bits per second

    @property
    def pixels(self):
        """Return the picture area in pixels."""
        return self.width * self.height

    @property
    def ten_bit_or_log(self):
        """Return True for 10-bit or log footage."""
        return self.bit_depth >= 10 or self.is_log


def _int(value):
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return 0


def _resolution(text):
    match = re.match(r"\s*(\d+)\s*[x×X]\s*(\d+)", str(text or ""))
    if not match:
        return 0, 0
    return int(match.group(1)), int(match.group(2))


def facts_from_properties(uid, props, file_size=None):
    """Build ClipFacts from Resolve's ``GetClipProperty()`` dict."""
    props = props or {}
    width, height = _resolution(props.get("Resolution"))
    fps = timecode.parse_fps(props.get("FPS"))
    frames = _int(props.get("Frames"))
    if frames <= 0 and fps and props.get("Duration"):
        try:
            frames = timecode.timecode_to_frames(props["Duration"], fps)
        except ValueError:
            frames = 0
    codec = str(props.get("Video Codec") or "").strip()
    kind = str(props.get("Type") or "")
    is_video = ("Video" in kind or (codec and not kind)) and frames > 1 and \
        width > 0
    looks = " ".join(str(props.get(k) or "") for k in
                     ("Input Gamma", "Input Color Space")).lower()
    data_rate = None
    if file_size and frames > 0 and fps:
        data_rate = file_size * 8 / float(timecode.seconds(frames, fps))
    return ClipFacts(
        uid=uid,
        name=str(props.get("Clip Name") or props.get("File Name") or uid),
        width=width, height=height, fps=fps, codec=codec,
        bit_depth=_int(props.get("Bit Depth")), frames=frames,
        file_path=str(props.get("File Path") or ""), is_video=bool(is_video),
        is_log="log" in looks, data_rate=data_rate)


def _fps_text(fps):
    if fps is None:
        return ""
    if abs(fps - round(fps)) < 1e-6:
        return str(int(round(fps)))
    return ("%.3f" % fps).rstrip("0").rstrip(".")


def fps_text(fps):
    """Return a frame rate as setting text, for example "25" or "59.94"."""
    return _fps_text(fps)


def clip_row(facts):
    """Return the clip list texts: name, size, frame rate, format, length."""
    fmt = facts.codec
    if facts.bit_depth:
        fmt = ("%s %d-bit" % (fmt, facts.bit_depth)).strip()
    return {
        "name": facts.name,
        "size": "%d × %d" % (facts.width, facts.height) if facts.width else "",
        "fps": _fps_text(facts.fps),
        "format": fmt,
        "length": timecode.duration_label(facts.frames, facts.fps)
        if facts.fps else "",
    }


def timeline_settings_for(facts):
    """Return timeline settings matching the source clip."""
    return {
        "useCustomSettings": "1",
        "timelineResolutionWidth": str(facts.width),
        "timelineResolutionHeight": str(facts.height),
        "timelineFrameRate": _fps_text(facts.fps),
    }


def usable_frames(facts, handle):
    """Return the frames left once ``handle`` frames are kept at each end."""
    return max(0, facts.frames - 2 * handle)


def min_part_frames(facts):
    """Return the shortest part, in frames, a clip must offer."""
    return max(1, timecode.frames_in(MIN_PART_SECONDS, facts.fps or 25))


def has_room(facts, handle):
    """Return True when the clip is long enough for handles and one part."""
    return facts.is_video and bool(facts.fps) and \
        usable_frames(facts, handle) >= min_part_frames(facts)


def rank_clips(items, handle):
    """Return clips best first.

    Order: long enough for the handles, then resolution, 10-bit or log, and
    usable length in seconds. The data rate is not used.
    """
    def key(facts):
        usable = usable_frames(facts, handle)
        usable_seconds = float(timecode.seconds(usable, facts.fps)) \
            if facts.fps else 0.0
        return (has_room(facts, handle), facts.pixels,
                facts.ten_bit_or_log, usable_seconds)

    return sorted(items, key=key, reverse=True)


def auto_pick(items, handle, count=2):
    """Return the ids of the best ``count`` video clips (Auto-Pick Top 2)."""
    videos = [f for f in items if f.is_video]
    return [f.uid for f in rank_clips(videos, handle)[:count]]
