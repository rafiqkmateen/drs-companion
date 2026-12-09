"""Cut planning: "Automatic" and "Marked in Resolve".

Automatic planning spreads the asked-for number of cuts over the checked
clips, at the strongest motion when motion was measured, otherwise evenly
spaced. Every cut keeps ``handle`` unused frames on both sides, and the total
stays within the maximum length. Marked planning only reads the marks; it
never changes or shortens them (problems are flagged later by the cut list).
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field
from fractions import Fraction

from drs_companion.logic import timecode
from drs_companion.logic.clips import has_room, min_part_frames, usable_frames
from drs_companion.logic.cutlist import (MAX_TARGET_SECONDS,
                                         MIN_TARGET_SECONDS, Cut)


@dataclass(frozen=True)
class Message:
    """A plain note for the activity log ("info" or "warning")."""

    level: str
    text: str


@dataclass
class PlanResult:
    """Planned cuts in play order, with notes for the log."""

    cuts: list
    messages: list
    used_motion: bool = False


@dataclass
class ClipMarks:
    """Marks read from one clip: markers (frame -> info) and In/Out marks."""

    markers: dict = field(default_factory=dict)
    in_out: dict = field(default_factory=dict)

    @classmethod
    def from_api(cls, markers, in_out):
        """Build from ``GetMarkers()`` and ``GetMarkInOut()`` results."""
        clean = {}
        for key, info in (markers or {}).items():
            try:
                frame = int(round(float(key)))
            except (TypeError, ValueError):
                continue
            clean[frame] = dict(info or {})
        return cls(clean, dict(in_out or {}))


def _eligible(items, handle, messages):
    usable = []
    for facts in items:
        if not facts.is_video or not facts.fps:
            messages.append(Message("warning", "%s has no usable picture and "
                                    "is left out." % facts.name))
        elif not has_room(facts, handle):
            messages.append(Message("warning", "%s is too short for %d spare "
                                    "frames each side" % (facts.name, handle)))
        else:
            usable.append(facts)
    return usable


def _capacity(facts, length, handle):
    if length < min_part_frames(facts):
        return 0
    return usable_frames(facts, handle) // length


def _lengths_for(seconds_each, clips_):
    return {f.uid: timecode.frames_in(seconds_each, f.fps) for f in clips_}


def _choose_lengths(clips_, count, max_seconds, handle, messages):
    """Return (lengths by clip id, number of cuts that fit)."""
    wanted = timecode.exact_seconds(max_seconds) / count
    lengths = _lengths_for(wanted, clips_)
    if sum(_capacity(f, lengths[f.uid], handle) for f in clips_) >= count:
        return lengths, count
    options = set()
    for facts in clips_:
        rate = timecode.fps_fraction(facts.fps)
        for k in range(1, count + 1):
            option = Fraction(usable_frames(facts, handle), k) / rate
            if option <= wanted:
                options.add(option)
    for option in sorted(options, reverse=True):
        lengths = _lengths_for(option, clips_)
        if sum(_capacity(f, lengths[f.uid], handle) for f in clips_) >= count:
            each = timecode.seconds(lengths[clips_[0].uid], clips_[0].fps)
            messages.append(Message("info", (
                "The checked clips are too short for %d cuts of %s s; the "
                "cuts are shorter, %s s each." % (
                    count, timecode.seconds_text(wanted),
                    timecode.seconds_text(each)))))
            return lengths, count
    lengths = {f.uid: min_part_frames(f) for f in clips_}
    longest = max(timecode.seconds(lengths[f.uid], f.fps) for f in clips_)
    by_limit = int(timecode.exact_seconds(max_seconds) // longest)
    fit = min(count, by_limit,
              sum(_capacity(f, lengths[f.uid], handle) for f in clips_))
    messages.append(Message("warning", (
        "Only %d cuts fit in the checked clips and the %s second limit, with "
        "%d spare frames each side; %d cuts of %s s are planned." % (
            fit, timecode.seconds_text(max_seconds), handle, fit,
            timecode.seconds_text(longest)))))
    return lengths, fit


def _allocate(count, clips_, caps, weights):
    """Share ``count`` cuts over clips, at most ``caps`` each.

    Every clip gets one first when there are enough cuts; the rest follow
    usable length. Clip order settles ties.
    """
    given = {f.uid: 0 for f in clips_}
    left = count
    if count >= len(clips_):
        for facts in clips_:
            given[facts.uid] = 1
        left -= len(clips_)
    while left > 0:
        open_ = [f for f in clips_ if given[f.uid] < caps[f.uid]]
        if not open_:
            break
        total = sum(weights[f.uid] for f in open_) or len(open_)
        ideal = {f.uid: left * (weights[f.uid] or 1) / total for f in open_}
        handed = 0
        for facts in open_:
            share = min(int(math.floor(ideal[facts.uid])),
                        caps[facts.uid] - given[facts.uid])
            given[facts.uid] += share
            handed += share
        left -= handed
        if left > 0:
            room = [f for f in open_ if given[f.uid] < caps[f.uid]]
            if not room:
                continue
            best = max(room, key=lambda f: (ideal[f.uid] - math.floor(
                ideal[f.uid]), -clips_.index(f)))
            given[best.uid] += 1
            left -= 1
    return given


def _even_starts(facts, k, length, handle):
    free = usable_frames(facts, handle) - k * length
    gap = Fraction(free, k + 1)
    return [handle + int(round(gap * (j + 1) + length * j)) for j in range(k)]


def _motion_starts(facts, k, length, handle, samples):
    """Pick ``k`` non-overlapping windows with the highest mean motion."""
    rate = float(timecode.fps_fraction(facts.fps))
    points = sorted((t * rate, s) for t, s in samples)
    positions = [p for p, _ in points]
    prefix = [0.0]
    for _, score in points:
        prefix.append(prefix[-1] + score)
    last = facts.frames - handle - length
    step = max(1, int(round(facts.fps / 5)))
    starts = list(range(handle, last + 1, step))
    if starts[-1] != last:
        starts.append(last)
    scored = []
    for start in starts:
        lo = bisect.bisect_left(positions, start)
        hi = bisect.bisect_left(positions, start + length)
        mean = (prefix[hi] - prefix[lo]) / (hi - lo) if hi > lo else 0.0
        scored.append((mean, start))
    chosen = []
    for mean, start in sorted(scored, key=lambda x: (-x[0], x[1])):
        if len(chosen) == k:
            break
        if all(abs(start - other) >= length for other in chosen):
            chosen.append(start)
    if len(chosen) < k:
        return None
    return sorted(chosen)


def plan_automatic(items, count, max_seconds, handle, motion=None):
    """Plan ``count`` cuts over the checked clips.

    ``motion`` maps clip id to ``[(seconds, score), ...]`` from ffmpeg, or is
    None when motion could not be measured.
    """
    seconds = timecode.exact_seconds(max_seconds)
    if not MIN_TARGET_SECONDS <= seconds <= MAX_TARGET_SECONDS:
        raise ValueError("The length must be %d to %d seconds."
                         % (MIN_TARGET_SECONDS, MAX_TARGET_SECONDS))
    messages = []
    clips_ = _eligible(items, handle, messages)
    if not clips_ or count < 1:
        messages.append(Message("warning", "No checked clip is long enough to "
                                "cut."))
        return PlanResult([], messages)
    lengths, fit = _choose_lengths(clips_, count, max_seconds, handle,
                                   messages)
    caps = {f.uid: _capacity(f, lengths[f.uid], handle) for f in clips_}
    weights = {f.uid: float(timecode.seconds(usable_frames(f, handle), f.fps))
               for f in clips_}
    shares = _allocate(fit, [f for f in clips_ if caps[f.uid]], caps, weights)
    if motion is None:
        messages.append(Message("info", "Motion could not be measured, so "
                                "cuts are evenly spaced."))
    used_motion = False
    cuts = []
    for facts in clips_:
        k = shares.get(facts.uid, 0)
        if not k:
            continue
        length = lengths[facts.uid]
        starts = None
        samples = (motion or {}).get(facts.uid) if motion is not None else None
        if samples:
            starts = _motion_starts(facts, k, length, handle, samples)
            used_motion = used_motion or starts is not None
        if starts is None:
            if motion is not None:
                messages.append(Message("info", "Motion was not measured for "
                                        "%s, so its cuts are evenly spaced."
                                        % facts.name))
            starts = _even_starts(facts, k, length, handle)
        for start in starts:
            cuts.append(Cut(facts.uid, facts.name, start, start + length,
                            facts.fps, facts.frames))
    return PlanResult(cuts, messages, used_motion)


def plan_marked(items, marks):
    """Plan cuts from marks set in Resolve.

    Each marker longer than one frame is one part; a clip without such a
    marker uses its In and Out marks (Out is the last frame included). Parts
    follow clip order, then time.
    """
    messages = []
    cuts = []
    for facts in items:
        if not facts.fps or facts.frames <= 0:
            messages.append(Message("warning", "%s has no usable picture and "
                                    "is left out." % facts.name))
            continue
        found = marks.get(facts.uid) or ClipMarks()
        parts = []
        for frame in sorted(found.markers):
            duration = found.markers[frame].get("duration") or 0
            try:
                duration = int(duration)
            except (TypeError, ValueError):
                duration = 0
            if duration > 1:
                parts.append((frame, frame + duration))
        if not parts:
            span = found.in_out.get("video") or found.in_out.get("audio") or {}
            if "in" in span or "out" in span:
                start = int(span.get("in", 0))
                end = int(span["out"]) + 1 if "out" in span else facts.frames
                parts.append((start, end))
        if not parts:
            messages.append(Message("warning", "%s has nothing marked and is "
                                    "left out." % facts.name))
            continue
        for start, end in sorted(parts):
            held_start, held_end = max(0, start), min(facts.frames, end)
            if (held_start, held_end) != (start, end):
                messages.append(Message("warning", (
                    "A marked part of %s runs past the clip, so it is held to "
                    "the clip's length." % facts.name)))
            if held_end <= held_start:
                continue
            cuts.append(Cut(facts.uid, facts.name, held_start, held_end,
                            facts.fps, facts.frames))
    if cuts:
        messages.append(Message("info", "%d marked part%s found." % (
            len(cuts), "" if len(cuts) == 1 else "s")))
    return PlanResult(cuts, messages)
