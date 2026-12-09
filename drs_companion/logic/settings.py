"""Settings saved in config.json next to the app.

Every value is checked when read; a bad value falls back to its default and a
plain warning is returned. An unreadable file is kept aside under a new name,
never lost.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields

from drs_companion.logic.cutlist import (MAX_TARGET_SECONDS,
                                         MIN_TARGET_SECONDS)
from drs_companion.logic.transitions import BUILT_INS

BUILT_IN_NAMES = tuple(t.name for t in BUILT_INS)
CUT_MODES = ("automatic", "marked")
# Per-project choices that reset_choices puts back to their defaults.
RESET_FIELDS = ("max_total_seconds", "auto_cuts", "handle_frames",
                "transition_min", "transition_max", "ticked_builtins",
                "ticked_extra", "cut_mode")


def _default_builtins():
    return []  # no transitions are ticked at first


@dataclass
class Settings:
    """All saved choices. Defaults follow the approved requirements."""

    export_folder: str | None = None
    lut: str | None = None
    render_preset: str | None = None
    # 0.4.18: "photo_lut" was removed (photos never get a color file); an
    # older file that still has it loads, and the key goes at the next save.
    still_preset: str | None = None  # render preset for the still photo
    max_total_seconds: float = 58
    auto_cuts: int = 7
    handle_frames: int = 25
    transition_min: int = 10
    transition_max: int = 20
    ticked_builtins: list = field(default_factory=_default_builtins)
    ticked_extra: list = field(default_factory=list)
    cut_mode: str = "automatic"
    first_start_done: bool = False
    photo_previews: bool = True  # show each photo's own small picture
    shortcut_machine: str | None = None  # computer the shortcut was made on
    # Unique id of the project the transition ticks belong to; another
    # project starts with its own saved ticks, or none. None (an older
    # settings file): ticks kept.
    ticks_project: str | None = None
    # Each project's own ticks: {project id: {"builtins": [...],
    # "extra": [...]}}, so going back to a project brings them back.
    ticks_by_project: dict = field(default_factory=dict)
    # The name and DRS project folder of each project Companion keeps notes
    # for: {project id: {"name": str, "folder": str, "created": str}}, so
    # deleting a project from the Projects list can forget its notes. Only
    # ids that have a note are kept (names repeat across folders, hence the
    # folder; a renamed project's old name can be reused, hence its
    # creationDate, 0.4.12, without which its notes are kept).
    project_names: dict = field(default_factory=dict)
    # Where Import folder was last picked; its folder box starts there.
    last_import_folder: str | None = None
    # Ask online once per start whether a newer Companion is out (only a
    # notice; the box on the Help screen switches it off).
    update_check: bool = True

    def to_dict(self):
        """Return the settings as a plain dict for JSON."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        """Build settings from a dict; return (settings, warnings)."""
        base = cls()
        warnings = []
        if not isinstance(data, dict):
            return base, ["The settings file did not hold settings; defaults "
                          "are used."]
        values = {}
        for item in fields(cls):
            if item.name not in data:
                continue
            raw = data[item.name]
            ok, value = _CHECKS[item.name](raw)
            if ok:
                values[item.name] = value
                if item.name == "ticked_builtins" and \
                        _unknown_builtins(raw):
                    warnings.append("Some saved names in ticked_builtins are "
                                    "not built-in transitions; they were "
                                    "kept with the other transitions.")
                elif isinstance(raw, list) and len(value) != len(raw) and \
                        item.name != "ticked_builtins":
                    warnings.append("Some saved names in %s are not known and "
                                    "were left out." % item.name)
            else:
                warnings.append("The saved value for %s (%r) is not valid; "
                                "the default is used." % (item.name, raw))
        result = cls(**{**asdict(base), **values})
        # A ticked built-in name not known (now) is kept with the other
        # transitions, where a name nothing provides is simply not used.
        unknown = _unknown_builtins(data.get("ticked_builtins"))
        if "ticked_builtins" in values:
            for name in unknown:
                if name not in result.ticked_extra:
                    result.ticked_extra.append(name)
        # A pack tick whose name DRS's own list now has: the pack copy is no
        # longer listed, so the tick moves to the built-in. Every project's
        # saved ticks get the same.
        _pack_to_builtin(result.ticked_builtins, result.ticked_extra)
        for saved in result.ticks_by_project.values():
            _pack_to_builtin(saved["builtins"], saved["extra"])
        # An older file holds one project's ticks only: they become that
        # project's saved ticks, so nobody loses them.
        if result.ticks_project and \
                result.ticks_project not in result.ticks_by_project and \
                (result.ticked_builtins or result.ticked_extra):
            result.ticks_by_project[result.ticks_project] = {
                "builtins": list(result.ticked_builtins),
                "extra": list(result.ticked_extra)}
        if result.transition_min > result.transition_max:
            warnings.append("The shortest transition was longer than the "
                            "longest; both are back to their defaults.")
            result.transition_min = base.transition_min
            result.transition_max = base.transition_max
        return result, warnings


def reset_choices(settings):
    """Put the per-project choices back to their defaults, in place.

    The export folder, the color files, the render presets, the first-start
    flag and the shortcut machine stay.
    Writes nothing; the caller saves.
    """
    fresh = Settings()
    for name in RESET_FIELDS:
        setattr(settings, name, getattr(fresh, name))


def _number(raw, low, high, whole, low_open=False, high_open=False):
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return False, None
    if whole and int(raw) != raw:
        return False, None
    if raw < low or raw > high or (low_open and raw == low) or \
            (high_open and raw == high):
        return False, None
    return True, int(raw) if whole else raw


def _text_or_none(raw):
    if raw is None or (isinstance(raw, str) and raw.strip()):
        return True, raw
    return False, None


def _bool(raw):
    return (True, raw) if isinstance(raw, bool) else (False, None)


def _builtins(raw):
    if not isinstance(raw, list):
        return False, None
    # Any case matches and the shipped spelling is kept, so ticks saved as
    # "Dip to Color Dissolve" carry over without a word.
    shipped = {name.casefold(): name for name in BUILT_IN_NAMES}
    kept = []
    for name in raw:
        found = shipped.get(name.casefold()) if isinstance(name, str) \
            else None
        if found and found not in kept:
            kept.append(found)
    return True, kept


def _unknown_builtins(raw):
    """Return the names in a saved built-in list that are not built-ins."""
    if not isinstance(raw, list):
        return []
    shipped = {name.casefold() for name in BUILT_IN_NAMES}
    unknown = []
    for name in raw:
        if isinstance(name, str) and name.strip() and \
                name.casefold() not in shipped and name not in unknown:
            unknown.append(name)
    return unknown


def _pack_to_builtin(builtins, extra):
    """Move pack ticks named as a built-in to the built-ins, in place."""
    shipped = {name.casefold(): name for name in BUILT_IN_NAMES}
    for name in list(extra):
        found = shipped.get(name.casefold())
        if found:
            extra.remove(name)
            if found not in builtins:
                builtins.append(found)


def _string_list(raw):
    if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
        return False, None
    return True, list(raw)


def _ticks_map(raw):
    """Check {project id: {"builtins": [...], "extra": [...]}}."""
    if not isinstance(raw, dict):
        return False, None
    kept = {}
    for key, value in raw.items():
        if not (isinstance(key, str) and key.strip() and
                isinstance(value, dict)):
            continue
        raw_b = value.get("builtins", [])
        ok_b, builtins = _builtins(raw_b)
        ok_e, extra = _string_list(value.get("extra", []))
        if ok_b and ok_e:
            for name in _unknown_builtins(raw_b):  # kept, not dropped
                if name not in extra:
                    extra.append(name)
            kept[key] = {"builtins": builtins, "extra": extra}
    return True, kept


def _names_map(raw):
    """Check {project id: {"name", "folder"[, "created"]}}; drop bad ones.

    "created" (0.4.12, the project's creationDate) is kept only when it is
    non-empty text; an older record without it still loads.
    """
    if not isinstance(raw, dict):
        return False, None
    kept = {}
    for key, value in raw.items():
        if isinstance(key, str) and key.strip() and \
                isinstance(value, dict) and \
                isinstance(value.get("name"), str) and value["name"] and \
                isinstance(value.get("folder"), str):
            kept[key] = {"name": value["name"], "folder": value["folder"]}
            created = value.get("created")
            if isinstance(created, str) and created:
                kept[key]["created"] = created
    return True, kept


def _cut_mode(raw):
    return (True, raw) if raw in CUT_MODES else (False, None)


_CHECKS = {
    "export_folder": _text_or_none,
    "lut": _text_or_none,
    "render_preset": _text_or_none,
    "still_preset": _text_or_none,
    "max_total_seconds": lambda r: _number(r, MIN_TARGET_SECONDS,
                                           MAX_TARGET_SECONDS, False),
    "auto_cuts": lambda r: _number(r, 1, 50, True),
    "handle_frames": lambda r: _number(r, 0, 500, True),
    "transition_min": lambda r: _number(r, 1, 250, True),
    "transition_max": lambda r: _number(r, 1, 250, True),
    "ticked_builtins": _builtins,
    "ticked_extra": _string_list,
    "cut_mode": _cut_mode,
    "first_start_done": _bool,
    "photo_previews": _bool,
    "shortcut_machine": _text_or_none,
    "ticks_project": _text_or_none,
    "ticks_by_project": _ticks_map,
    "project_names": _names_map,
    "last_import_folder": _text_or_none,
    "update_check": _bool,
}


def _keep_aside(path):
    """Copy an unreadable settings file to a new unused name; return it."""
    folder = os.path.dirname(path)
    stem = "config.unreadable"
    candidate = os.path.join(folder, stem + ".json")
    number = 2
    while os.path.exists(candidate):
        candidate = os.path.join(folder, "%s (%d).json" % (stem, number))
        number += 1
    with open(path, "rb") as source, open(candidate, "xb") as target:
        target.write(source.read())
    return candidate


def load_settings(path):
    """Read settings from ``path``; return (settings, warnings)."""
    if not os.path.isfile(path):
        return Settings(), []
    try:
        # utf-8-sig: a byte-order mark some editors add is not a fault.
        with open(path, encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        try:
            kept = _keep_aside(path)
            note = "it was kept as %s" % os.path.basename(kept)
        except OSError:
            note = "it could not be copied aside"
        return Settings(), ["The settings file could not be read; %s and the "
                            "defaults are used." % note]
    return Settings.from_dict(data)


def save_settings(path, settings):
    """Write settings to ``path`` safely (write a new file, then replace)."""
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(settings.to_dict(), handle, indent=2)
        handle.write("\n")
    os.replace(temp, path)
