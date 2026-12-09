"""Transitions: built-in, installed, mixing and the working check.

Covers alternating the ticked ones and varying the length, finding
installed transitions (including inside ``.drfx`` packs) and offering
only what works.

Resolve documents no call that lists transitions, so installed ones are found
by reading Resolve's Fusion template folders. A pack transition has two
possible names: its file name (what Resolve shows) and the macro name inside
the ``.setting`` file. Both are kept as candidates; a check on real DRS decides
which one ``AddTransition`` accepts.
"""

from __future__ import annotations

import math
import os
import re
import zipfile
from dataclasses import dataclass, field

_MACRO = re.compile(r"Tools\s*=\s*ordered\(\)\s*\{\s*([A-Za-z_]\w*)\s*=\s*"
                    r"(?:MacroOperator|GroupOperator)")
_GOLDEN = (math.sqrt(5) - 1) / 2
_READ_LIMIT = 256 * 1024


@dataclass(frozen=True)
class TransitionRef:
    """A transition the app can ask Resolve for.

    Two refs are equal when name and category match; the extra fields only
    describe where it was found.
    """

    name: str
    category: str
    candidates: tuple = field(default=(), compare=False)
    source: str | None = field(default=None, compare=False)
    pack: str | None = field(default=None, compare=False)
    group: str | None = field(default=None, compare=False)

    def type_names(self):
        """Return the names to try with AddTransition, best first."""
        return self.candidates or (self.name,)


@dataclass(frozen=True)
class Join:
    """The transition between two neighbouring cuts (None: a plain cut)."""

    transition: TransitionRef | None
    frames: int



def _simple(*names):
    return tuple((name, "simple") for name in names)


def _fusion(*names):
    return tuple((name, "fusion") for name in names)


# DRS's built-in video transitions, grouped as in its Toolbox > Video
# Transitions. No call lists them, so this is a fixed list: every name and
# category here passed a check on real DRS 21.2.0.6
# (2026-12-03): the item came back reading the asked type in exact case and
# the asked length. Type names are case sensitive there ("Dip to Color
# Dissolve" gave None). Fusion's own "Cross Dissolve" also passed but is
# left out: names are unique ignoring case. The four ticked at first lead
# the Dissolve group.
BUILT_IN_GROUPS = (
    ("Dissolve", _simple(
        "Cross Dissolve", "Additive Dissolve", "Non-Additive Dissolve",
        "Dip To Color Dissolve", "Blur Dissolve", "Smooth Cut")),
    ("Iris", _simple(
        "Arrow Iris", "Cross Iris", "Diamond Iris", "Eye Iris",
        "Hexagon Iris", "Oval Iris", "Pentagon Iris", "Square Iris",
        "Triangle Iris")),
    ("Motion", _simple("Barn Door", "Push", "Slide", "Split")),
    ("Shape", _simple("Box", "Heart", "Star", "Triangle Left",
                      "Triangle Right")),
    ("Wipe", _simple(
        "Band Wipe", "Center Wipe", "Clock Wipe", "Edge Wipe",
        "Radial Wipe", "Spiral Wipe", "Venetian Blind Wipe", "X Wipe")),
    ("Fusion Transitions", _fusion(
        "Block Glitch", "Box Twist", "Box Wipe", "Brightness Flash",
        "Camera Shake", "Checker Wipe", "Circle Spin", "Circles",
        "Crash Zoom", "Cube", "Detail Dissolve", "Disarrange", "Drop Warp",
        "Edgy", "Elastic Rubber", "Fall and Bounce", "Film Strip",
        "Flip 3D", "Fold", "Foreground Wipe", "Glitch", "Glow",
        "Horizon Reveal", "Inverse Flash", "Logo Wipe", "Luma Wipe",
        "Mosaic", "Mosaic Center Wipe", "Mosaic Dissolve",
        "Mosaic Edge Wipe", "Multi Circle Wipe", "Noise Dissolve",
        "Page Curl", "Paint On", "Pan Down", "Pan Left", "Pan Right",
        "Pan Up", "Perspective", "Pop Wobble", "Pop Wobble Reverse",
        "Posterize", "RGB Splitter", "Radial", "Ripple Warp", "Rotate",
        "Rotate 90", "Round and Down", "Shape Transition", "Shash",
        "Shatter", "Slice Push", "Slide Down", "Slide Left", "Slide Right",
        "Slide Up", "Slide and Hold", "Spin", "Stretch Blur",
        "Three Color Flash", "Tile Wipe", "Tunnel of Light", "Vee Wipe",
        "Warp", "Zoom In", "Zoom In and Out")),
)

BUILT_INS = tuple(TransitionRef(name, category, group=title)
                  for title, names in BUILT_IN_GROUPS
                  for name, category in names)

# Ticked at first, in their shipped spelling.
DEFAULT_TICKED = ("Cross Dissolve", "Additive Dissolve",
                  "Non-Additive Dissolve", "Dip To Color Dissolve")


def frames_each_side(frames):
    """Return the spare frames a centred transition needs on each side."""
    return (frames + 1) // 2


def assign_starting(count, ticked, shortest, longest, spare=None):
    """Return ``count`` starting joins, alternating the ticked transitions.

    Lengths vary between ``shortest`` and ``longest`` in a fixed pattern, and
    are held to what the spare frames allow (``spare[i]`` frames on the
    tighter side of gap ``i``). When even the shortest does not fit, the
    shortest is kept so the cut list flags it instead of hiding it.
    """
    if not ticked:
        return [Join(None, 0) for _ in range(count)]
    joins = []
    for index in range(count):
        fraction = (index * _GOLDEN) % 1.0
        frames = shortest + int(round(fraction * (longest - shortest)))
        if spare is not None and index < len(spare):
            room = 2 * max(0, spare[index])
            if room >= shortest:
                frames = min(frames, room)
            else:
                frames = shortest
        joins.append(Join(ticked[index % len(ticked)], frames))
    return joins


def transition_worked(name, item, properties):
    """Return True when Resolve made a transition whose type reads ``name``."""
    if item is None or not properties:
        return False
    found = str(properties.get("TransitionType") or "").strip().casefold()
    return bool(found) and found == str(name).strip().casefold()


class WorkingRegistry:
    """Remembers, for this session, transitions that failed."""

    def __init__(self):
        """Start with every transition counted as working."""
        self._failed = {}

    def mark_not_working(self, ref, reason):
        """Record that ``ref`` failed, with a plain reason."""
        self._failed[ref] = reason

    def is_working(self, ref):
        """Return True unless ``ref`` has failed."""
        return ref not in self._failed

    def reason(self, ref):
        """Return why ``ref`` was marked as not working, or None."""
        return self._failed.get(ref)

    def available(self, refs):
        """Return the refs that have not failed, in the same order."""
        return [r for r in refs if self.is_working(r)]

    def not_working(self):
        """Return every ref marked as not working."""
        return list(self._failed)


def all_transitions(installed):
    """Return the built-in transitions followed by the installed ones."""
    return list(BUILT_INS) + [t for t in installed if t not in BUILT_INS]


def find_transition(name, installed):
    """Return the transition called ``name`` (any case), or None."""
    wanted = str(name).casefold()
    for ref in all_transitions(installed):
        if ref.name.casefold() == wanted:
            return ref
    return None


@dataclass
class DiscoveryResult:
    """Installed transitions found, and plain notes about anything skipped."""

    transitions: list
    messages: list


def _is_transition_path(parts):
    lowered = [p.casefold() for p in parts[:-1]]
    for index in range(len(lowered) - 1):
        if lowered[index] == "edit" and lowered[index + 1] == "transitions":
            return parts[-1].casefold().endswith(".setting")
    return False


def _macro_name(text):
    match = _MACRO.search(text or "")
    return match.group(1) if match else None


def _make_ref(file_name, text, source, pack):
    stem = os.path.splitext(file_name)[0]
    names = [stem]
    macro = _macro_name(text)
    if macro and macro != stem:
        names.append(macro)
    return TransitionRef(stem, "fusion", candidates=tuple(names),
                         source=source, pack=pack)


def _read_text(handle):
    return handle.read(_READ_LIMIT).decode("utf-8", errors="replace")


def _scan_pack(path, found, messages):
    pack_name = os.path.basename(path)
    try:
        with zipfile.ZipFile(path) as pack:
            for info in pack.infolist():
                parts = [p for p in info.filename.replace("\\", "/").split("/")
                         if p]
                if info.is_dir() or not parts or \
                        not _is_transition_path(parts):
                    continue
                with pack.open(info) as handle:
                    text = _read_text(handle)
                found.append(_make_ref(parts[-1], text,
                                       path + "!" + info.filename, pack_name))
    except (zipfile.BadZipFile, OSError, KeyError, RuntimeError) as error:
        messages.append("The pack %s could not be read and was skipped (%s)."
                        % (pack_name, error))


def discover_installed(roots):
    """Find transitions installed in Resolve's template folders."""
    found = []
    messages = []
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        for folder, subdirs, names in os.walk(root):
            subdirs.sort()
            for name in sorted(names):
                path = os.path.join(folder, name)
                if name.casefold().endswith(".drfx"):
                    _scan_pack(path, found, messages)
                    continue
                parts = os.path.relpath(path, root).split(os.sep)
                if _is_transition_path(parts):
                    try:
                        with open(path, "rb") as handle:
                            text = _read_text(handle)
                    except OSError as error:
                        messages.append("%s could not be read (%s)."
                                        % (path, error))
                        continue
                    found.append(_make_ref(name, text, path, None))
    built_in = {t.name.casefold(): t.name for t in BUILT_INS}
    unique = {}
    for ref in found:
        key = ref.name.casefold()
        if key in built_in:
            messages.append(
                "The installed transition %s (%s) has the same name as "
                "DRS's built-in %s, so Companion lists the built-in one."
                % (ref.name, ref.pack or ref.source, built_in[key]))
        elif key not in unique:
            unique[key] = ref
    ordered = sorted(unique.values(), key=lambda r: r.name.casefold())
    return DiscoveryResult(ordered, messages)


def match_effects_list(installed, effects):
    """Return {name: bool}, True when ``GetEffectsList`` shows it too."""
    seen = set()
    for effect in effects or []:
        for key in ("name", "id"):
            value = effect.get(key) if isinstance(effect, dict) else None
            if value:
                seen.add(str(value).casefold())
    return {ref.name: any(n.casefold() in seen for n in ref.type_names())
            for ref in installed}
