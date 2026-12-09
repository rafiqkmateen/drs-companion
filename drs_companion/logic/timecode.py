"""Frame, second and timecode arithmetic.

Frame rates such as 23.976 are handled as exact fractions (24000/1001), so
length limits like "strictly under 60 seconds" are decided without rounding
errors.
"""

from __future__ import annotations

import math
import re
from fractions import Fraction

_TC_PATTERN = re.compile(r"^(\d{1,2}):(\d{2}):(\d{2})([:;.,])(\d{2,3})$")


def parse_fps(value):
    """Return a frame rate as a float, or None when it cannot be read.

    Accepts numbers and strings such as ``"25"``, ``"23.976"`` or
    ``"29.97 DF"``.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        match = re.match(r"\s*([0-9]+(?:\.[0-9]+)?)", str(value or ""))
        if not match:
            return None
        number = float(match.group(1))
    return number if number > 0 else None


def fps_fraction(fps):
    """Return the exact frame rate as a Fraction (29.97 -> 30000/1001)."""
    value = float(fps)
    if value <= 0:
        raise ValueError("Frame rate must be above zero.")
    whole = round(value)
    if abs(value - whole) < 1e-6:
        return Fraction(whole)
    ntsc = round(value * 1.001)
    if abs(value - ntsc / 1.001) < 0.005:
        return Fraction(ntsc * 1000, 1001)
    return Fraction(value).limit_denominator(1001)


def exact_seconds(seconds_value):
    """Return a number of seconds as an exact Fraction."""
    if isinstance(seconds_value, Fraction):
        return seconds_value
    if isinstance(seconds_value, float):
        return Fraction(repr(seconds_value))
    return Fraction(seconds_value)


def frames_in(seconds_value, fps):
    """Return the most whole frames that fit in ``seconds_value``."""
    return math.floor(exact_seconds(seconds_value) * fps_fraction(fps))


def seconds(frames, fps):
    """Return the exact length of ``frames`` in seconds."""
    return Fraction(frames) / fps_fraction(fps)


def nominal_rate(fps):
    """Return the whole-number counting rate used in timecode (29.97 -> 30)."""
    return max(1, round(float(fps)))


def _drop_per_minute(fps):
    nominal = nominal_rate(fps)
    if nominal in (30, 60) and abs(float(fps) - nominal) > 1e-6:
        return 2 * nominal // 30
    return 0


def timecode_to_frames(code, fps, drop_frame=None):
    """Return the frame number of timecode ``code`` (HH:MM:SS:FF).

    A ``;`` before the frames marks drop-frame timecode unless
    ``drop_frame`` says otherwise. Raises ValueError for unreadable text.
    """
    match = _TC_PATTERN.match(str(code or "").strip())
    if not match:
        raise ValueError("Timecode %r cannot be read." % (code,))
    hours, minutes, secs = (int(match.group(i)) for i in (1, 2, 3))
    separator, frames = match.group(4), int(match.group(5))
    nominal = nominal_rate(fps)
    if minutes > 59 or secs > 59 or frames >= nominal:
        raise ValueError("Timecode %r is out of range." % (code,))
    if drop_frame is None:
        drop_frame = separator in ";,"
    total = (hours * 3600 + minutes * 60 + secs) * nominal + frames
    drop = _drop_per_minute(fps) if drop_frame else 0
    if drop:
        total_minutes = hours * 60 + minutes
        total -= drop * (total_minutes - total_minutes // 10)
    return total


def frames_to_timecode(frames, fps, drop_frame=False):
    """Return frame number ``frames`` as HH:MM:SS:FF (``;`` for drop frame)."""
    if frames < 0:
        raise ValueError("Frame numbers cannot be negative.")
    nominal = nominal_rate(fps)
    drop = _drop_per_minute(fps) if drop_frame else 0
    separator = ":"
    if drop:
        per_ten = nominal * 600 - drop * 9
        per_minute = nominal * 60 - drop
        tens, rest = divmod(frames, per_ten)
        frames += drop * 9 * tens
        if rest > drop:
            frames += drop * ((rest - drop) // per_minute)
        separator = ";"
    secs_total, ff = divmod(frames, nominal)
    hours, rest = divmod(secs_total, 3600)
    minutes, secs = divmod(rest, 60)
    return "%02d:%02d:%02d%s%02d" % (hours, minutes, secs, separator, ff)


def position_label(frames, fps):
    """Return a position in a clip as ``MM:SS.t`` (tenths rounded down)."""
    tenths = math.floor(seconds(frames, fps) * 10)
    minutes, rest = divmod(tenths, 600)
    return "%02d:%02d.%d" % (minutes, rest // 10, rest % 10)


def length_label(frames, fps):
    """Return a length such as ``8.4 s``."""
    return "%.1f s" % float(seconds(frames, fps))


def span_label(start, end, fps):
    """Return the length between two shown positions, such as ``8.4 s``.

    Worked out from the tenths that ``position_label`` shows, so the
    length always agrees with the start and end on screen.
    """
    tenths = (math.floor(seconds(end, fps) * 10) -
              math.floor(seconds(start, fps) * 10))
    return "%d.%d s" % divmod(tenths, 10)


def duration_label(frames, fps):
    """Return a clip length as ``MM:SS``, or ``H:MM:SS`` from one hour."""
    whole = math.floor(seconds(frames, fps))
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return "%d:%02d:%02d" % (hours, minutes, secs)
    return "%02d:%02d" % (minutes, secs)


def seconds_text(value):
    """Return seconds with up to two decimals and no trailing zeros."""
    text = "%.2f" % float(value)
    return text.rstrip("0").rstrip(".")
