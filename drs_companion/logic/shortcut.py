"""Which desktop shortcut to write, and whether one already belongs to us.

Writing the ``.lnk`` file happens in the window code; this module only
decides. A shortcut is ours when its description is ours or it starts our
launcher. Someone else's shortcut with the same name is never replaced.
"""

from __future__ import annotations

import ntpath
from dataclasses import dataclass

SHORTCUT_NAME = "DRS Companion.lnk"
LAUNCHER_NAME = "Launch_DRS_Companion.bat"
ICON_NAME = "drs_companion.ico"
DESCRIPTION = "DRS Companion - control app for DaVinci Resolve Studio"


@dataclass(frozen=True)
class ShortcutInfo:
    """The parts of a shortcut the app cares about."""

    target: str
    working_dir: str
    icon: str
    description: str


def wanted_shortcut(app_folder):
    """Return the shortcut that should exist for the app in ``app_folder``."""
    return ShortcutInfo(target=ntpath.join(app_folder, LAUNCHER_NAME),
                        working_dir=app_folder,
                        icon=ntpath.join(app_folder, ICON_NAME),
                        description=DESCRIPTION)


def is_ours(info):
    """Return True when the shortcut belongs to this app."""
    launcher = ntpath.basename(info.target or "").casefold()
    return info.description == DESCRIPTION or \
        launcher == LAUNCHER_NAME.casefold()


def _same(a, b):
    return ntpath.normcase(ntpath.normpath(a or "")) == \
        ntpath.normcase(ntpath.normpath(b or ""))


def decide(existing, wanted, target_exists=None):
    """Return "create", "ok", "repair" or "leave".

    A shortcut that is not ours is left. One of ours that points at a
    launcher that still exists belongs to another live copy of the app, so
    it is left too; only one whose launcher is gone (the folder moved) is
    repaired. ``target_exists`` checks a path (default: assume gone).
    """
    if existing is None:
        return "create"
    if not is_ours(existing):
        return "leave"
    if _same(existing.target, wanted.target) and \
            _same(existing.working_dir, wanted.working_dir) and \
            _same(existing.icon, wanted.icon):
        return "ok"
    if target_exists is not None and existing.target and \
            not _same(existing.target, wanted.target) and \
            target_exists(existing.target):
        return "leave"
    return "repair"
