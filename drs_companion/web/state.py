"""Screen decisions that need no screen."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from fractions import Fraction

from drs_companion.logic import cutlist, timecode

_POSITION = re.compile(r"^\s*(?:(\d+):)?(\d+(?:\.\d+)?)\s*$")


def pill(status):
    """Return the connection pill text and colour kind."""
    if status is not None and status.connected:
        return "● Connected", "ok"
    return "● Disconnected", "bad"


def parse_position(text, fps):
    """Read ``MM:SS.t`` or ``SS.t`` as a frame number; ValueError if bad."""
    match = _POSITION.match(text or "")
    if not match:
        raise ValueError("Type a time such as 00:03.0.")
    minutes = int(match.group(1) or 0)
    secs = Fraction(match.group(2))
    if match.group(1) is not None and secs >= 60:
        raise ValueError("Seconds must be under 60.")
    return int((minutes * 60 + secs) * timecode.fps_fraction(fps))


@dataclass
class Flags:
    """Which cuts and gaps have problems, and the plain texts."""

    cuts: set = field(default_factory=set)
    gaps: set = field(default_factory=set)
    texts: list = field(default_factory=list)


def flags(cut_list, limits, available):
    """Return the flags for the cut list."""
    found = Flags()
    for problem in cutlist.problems(cut_list, limits, available):
        found.texts.append(problem.text)
        if problem.kind in ("handle", "short"):
            found.cuts.add(problem.index)
        elif problem.kind in ("not_working", "length", "spare"):
            found.gaps.add(problem.index)
    return found


def build_enabled(cut_list, limits, available, busy, connected):
    """Return True when Build timeline only / Build and render may be on."""
    if cut_list is None or not connected or cut_list.locked:
        return False
    return cutlist.can_build(cut_list, limits, available, busy=busy)


def plan_enabled(ticked, busy, connected):
    """Return True when Plan cuts may be pressed."""
    return ticked > 0 and not busy and connected


def must_ask_before_replan(cut_list):
    """Return True when planning again would replace hand changes."""
    return cut_list is not None and cut_list.edited
