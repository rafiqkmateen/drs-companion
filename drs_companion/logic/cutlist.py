"""The cut list: what will be built, its editing and its limits.

Cuts are half-open frame ranges ``[start, end)`` in source frames of their
clip. ``append_range`` is the one place that gives Resolve's
``AppendToTimeline`` range; its ``endFrame`` is excluded too (seen in
Resolve 21.2.0.6: start 37, end 94 placed 57 frames).

Transitions belong to the gap between two positions in the list, not to a
cut: moving a cut keeps each gap's transition where it is.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from fractions import Fraction

from drs_companion.logic import timecode
from drs_companion.logic.transitions import (Join, TransitionRef,
                                             frames_each_side)

__all__ = ["Cut", "CutList", "Join", "Limits", "MAX_TARGET_SECONDS",
           "MIN_TARGET_SECONDS", "Problem", "append_range", "can_build",
           "problems", "TransitionRef"]

# The target total length is 1 s to one hour, both ends included.
MIN_TARGET_SECONDS = 1
MAX_TARGET_SECONDS = 3600


@dataclass(frozen=True)
class Cut:
    """One part of a clip, ``[start, end)`` in the clip's own frames."""

    clip_uid: str
    clip_name: str
    start: int
    end: int
    fps: float
    clip_frames: int
    picture: str | None = None

    @property
    def length(self):
        """Return the number of frames in the cut."""
        return self.end - self.start

    @property
    def seconds(self):
        """Return the exact length in seconds."""
        return timecode.seconds(self.length, self.fps)


def append_range(cut):
    """Return (startFrame, endFrame) for AppendToTimeline (end excluded)."""
    return cut.start, cut.end


def source_frames_for(timeline_frames, clip_fps, timeline_fps):
    """Return the clip frames that last as long as ``timeline_frames``.

    Rounded up, so a transition never finds fewer source frames than it
    uses. With no timeline rate the two are taken to be the same.
    """
    if not timeline_fps:
        return int(timeline_frames)
    exact = Fraction(timeline_frames) * timecode.fps_fraction(clip_fps) / \
        timecode.fps_fraction(timeline_fps)
    return -(-exact.numerator // exact.denominator)


def timeline_frames_in(source_frames, clip_fps, timeline_fps):
    """Return the whole timeline frames that ``source_frames`` fill."""
    if not timeline_fps:
        return int(source_frames)
    exact = Fraction(source_frames) * timecode.fps_fraction(timeline_fps) / \
        timecode.fps_fraction(clip_fps)
    return exact.numerator // exact.denominator


def timeline_length(cut, timeline_fps):
    """Return how many timeline frames ``cut`` lasts."""
    return timeline_frames_in(cut.length, cut.fps, timeline_fps)


@dataclass(frozen=True)
class Limits:
    """The limits a cut list is checked against.

    ``handle`` is in source frames of each clip; ``trans_min`` and
    ``trans_max`` are in timeline frames at ``timeline_fps`` (None: the same
    rate as every clip).
    """

    max_seconds: float
    handle: int
    trans_min: int
    trans_max: int
    timeline_fps: float | None = None


class CutListBusy(Exception):
    """Raised when the cut list is edited while a job is filling it in."""


@dataclass(frozen=True)
class Problem:
    """Something that stops a build, in plain words."""

    index: int
    kind: str
    text: str


class CutList:
    """The cuts in play order and the joins between them."""

    def __init__(self, cuts, joins=None):
        """Hold ``cuts`` and ``joins`` (one fewer join than cuts)."""
        self.cuts = list(cuts)
        if joins is None:
            joins = [Join(None, 0) for _ in range(max(0, len(self.cuts) - 1))]
        self.joins = list(joins)
        if len(self.joins) != max(0, len(self.cuts) - 1):
            raise ValueError("There must be one transition slot between each "
                             "pair of cuts.")
        self.edited = False
        self.locked = False

    def _check_unlocked(self):
        if self.locked:
            raise CutListBusy("The cut list is busy; wait for the pictures "
                              "to finish loading.")

    def __len__(self):
        """Return the number of cuts."""
        return len(self.cuts)

    def total_seconds(self):
        """Return the exact total length of all cuts in seconds."""
        return sum((c.seconds for c in self.cuts), Fraction(0))

    def summary(self, limits):
        """Return text such as ``7 cuts · 57.96 of 58 seconds``."""
        count = len(self.cuts)
        return "%d cut%s · %s of %s seconds" % (
            count, "" if count == 1 else "s",
            timecode.seconds_text(self.total_seconds()),
            timecode.seconds_text(limits.max_seconds))

    def rows(self):
        """Return the texts for each row: picture, clip, start, end, length."""
        return [{"picture": c.picture, "clip": c.clip_name,
                 "start": timecode.position_label(c.start, c.fps),
                 "end": timecode.position_label(c.end, c.fps),
                 "length": timecode.span_label(c.start, c.end, c.fps)}
                for c in self.cuts]

    def move(self, index, step):
        """Move cut ``index`` up (-1) or down (+1)."""
        self._check_unlocked()
        other = index + step
        if step not in (-1, 1) or not 0 <= index < len(self.cuts) or \
                not 0 <= other < len(self.cuts):
            raise IndexError("That cut cannot move further.")
        self.cuts[index], self.cuts[other] = self.cuts[other], self.cuts[index]
        self.edited = True

    def remove(self, index):
        """Remove cut ``index``; the gap before it keeps its transition."""
        self._check_unlocked()
        if not 0 <= index < len(self.cuts):
            raise IndexError("There is no such cut.")
        del self.cuts[index]
        if self.joins:
            # The gap after the removed cut goes; the gap before it stays.
            # The first cut has no gap before it, the last none after it.
            del self.joins[index if index < len(self.joins) else index - 1]
        self.edited = True

    def trim(self, index, start=None, end=None):
        """Change where cut ``index`` starts and/or ends, inside its clip."""
        self._check_unlocked()
        cut = self.cuts[index]
        new_start = cut.start if start is None else int(start)
        new_end = cut.end if end is None else int(end)
        if new_start < 0 or new_end > cut.clip_frames:
            raise ValueError("A cut must stay inside its clip.")
        if new_end <= new_start:
            raise ValueError("A cut must end after it starts.")
        self.cuts[index] = replace(cut, start=new_start, end=new_end)
        self.edited = True

    def set_join(self, index, transition, frames, available):
        """Set the transition (or None) and its length for gap ``index``."""
        self._check_unlocked()
        if not 0 <= index < len(self.joins):
            raise IndexError("There is no such gap between cuts.")
        if transition is not None and transition not in available:
            raise ValueError("%s does not work in Resolve and cannot be "
                             "chosen." % transition.name)
        self.joins[index] = Join(transition, int(frames) if transition else 0)
        self.edited = True

    def set_picture(self, index, picture):
        """Attach the picture (base64 PNG text or None) to cut ``index``."""
        self.cuts[index] = replace(self.cuts[index], picture=picture)


def _cut_label(index, cut):
    return "Cut %d (%s)" % (index + 1, cut.clip_name)


def problems(cut_list, limits, available):
    """Return everything that stops a build, in plain words.

    Nothing is changed: problems are reported, never fixed silently.
    """
    found = []
    total = cut_list.total_seconds()
    over_limit = total > timecode.exact_seconds(limits.max_seconds)
    if cut_list.cuts and over_limit:
        found.append(Problem(-1, "total", (
            "The cuts add up to %s seconds, over the %s second limit. Remove "
            "or shorten a cut." % (
                timecode.seconds_text(total),
                timecode.seconds_text(limits.max_seconds)))))
    for index, cut in enumerate(cut_list.cuts):
        before = cut.start
        after = cut.clip_frames - cut.end
        if before < limits.handle:
            found.append(Problem(index, "handle", (
                "%s has only %d spare frames before it; it needs %d."
                % (_cut_label(index, cut), before, limits.handle))))
        if after < limits.handle:
            found.append(Problem(index, "handle", (
                "%s has only %d spare frames after it; it needs %d."
                % (_cut_label(index, cut), after, limits.handle))))
        need = 0
        if index > 0 and cut_list.joins[index - 1].transition:
            need += frames_each_side(cut_list.joins[index - 1].frames)
        if index < len(cut_list.joins) and cut_list.joins[index].transition:
            need += frames_each_side(cut_list.joins[index].frames)
        on_timeline = timeline_length(cut, limits.timeline_fps)
        if need and need >= on_timeline:
            found.append(Problem(index, "short", (
                "%s is too short for its transitions (%d frames long on the "
                "timeline, they use %d)." % (_cut_label(index, cut),
                                             on_timeline, need))))
    for index, join in enumerate(cut_list.joins):
        ref = join.transition
        if ref is None:
            continue
        label = "Transition %d (%s, %d frames)" % (
            index + 1, ref.name, join.frames)
        if ref not in available:
            found.append(Problem(index, "not_working", (
                "%s does not work in Resolve; choose another or none."
                % label)))
        if not limits.trans_min <= join.frames <= limits.trans_max:
            found.append(Problem(index, "length", (
                "%s must be between %d and %d frames long."
                % (label, limits.trans_min, limits.trans_max))))
        side = frames_each_side(join.frames)
        left, right = cut_list.cuts[index], cut_list.cuts[index + 1]
        need_left = source_frames_for(side, left.fps, limits.timeline_fps)
        need_right = source_frames_for(side, right.fps, limits.timeline_fps)
        after_left = left.clip_frames - left.end
        before_right = right.start
        if need_left > after_left or need_right > before_right:
            found.append(Problem(index, "spare", (
                "%s needs %d spare frames after cut %d and %d before cut %d; "
                "there are %d after cut %d and %d before cut %d." % (
                    label, need_left, index + 1, need_right, index + 2,
                    after_left, index + 1, before_right, index + 2))))
    return found


def gap_spare_timeline_frames(cut_list, timeline_fps):
    """Return each gap's spare frames on its tighter side, timeline frames.

    Used to choose starting transition lengths that fit.
    """
    spare = []
    for left, right in zip(cut_list.cuts, cut_list.cuts[1:]):
        after = timeline_frames_in(left.clip_frames - left.end, left.fps,
                                   timeline_fps)
        before = timeline_frames_in(right.start, right.fps, timeline_fps)
        spare.append(min(after, before))
    return spare


def can_build(cut_list, limits, available, busy=False):
    """Return True when the build buttons may be on."""
    return bool(cut_list.cuts) and not busy and \
        not problems(cut_list, limits, available)
