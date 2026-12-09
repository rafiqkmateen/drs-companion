"""The render note: how a render ended, for a Companion started later.

0.4.17 (item 19). When a render starts, a small note is saved beside the
settings file (so practice and test runs stay in their sandbox): the
project's unique id and name, the kind (video, photo, still), every render
job id and every output file. It is removed once the render's result has
been shown. A Companion closed while a render ran (for example a stuck copy
closed by a new start) leaves it, and the next Companion says how that
render ended. Reads and writes files only; never asks DRS.
"""

from __future__ import annotations

import json
import os

NOTE_NAME = "DRS_Companion.render.json"
KINDS = ("video", "photo", "still")
FINISHED, FAILED, RENDERING, UNKNOWN = (
    "finished", "failed", "rendering", "unknown")


def note_path(folder):
    """Where the note lives in ``folder`` (the settings file's folder)."""
    return os.path.join(folder, NOTE_NAME)


def write_note(folder, note):
    """Save ``note`` whole (a new file, then replace); True when saved.

    Never raises: a note that cannot be saved never stops a render.
    """
    path = note_path(folder)
    temp = "%s.%d.tmp" % (path, os.getpid())
    try:
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(note, handle)
        os.replace(temp, path)
        return True
    except (OSError, TypeError, ValueError):
        try:
            os.remove(temp)
        except OSError:
            pass
        return False


def _strings(value):
    return isinstance(value, list) and all(isinstance(v, str) and v
                                           for v in value)


def read_note(folder):
    """Return the saved note (a dict), or None if none or unreadable."""
    try:
        with open(note_path(folder), encoding="utf-8") as handle:
            note = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(note, dict) or \
            not isinstance(note.get("project_id"), str) or \
            not isinstance(note.get("project"), str) or \
            note.get("kind") not in KINDS or \
            not _strings(note.get("jobs")) or not note["jobs"] or \
            not _strings(note.get("files")):
        return None
    return note


def remove_note(folder):
    """Remove the note; never raises."""
    try:
        os.remove(note_path(folder))
    except OSError:
        pass


def words(answer, note):
    """The plain words for ``answer`` about the render in ``note``."""
    files = ", ".join(os.path.basename(f) for f in note.get("files") or ())
    what = "The %s render Companion started in the project %s" % (
        {"video": "video", "photo": "photo", "still": "still photo"}.get(
            note.get("kind"), ""), note.get("project") or "(no name)")
    shown = " (%s)" % files if files else ""
    if answer == FINISHED:
        return "%s%s finished." % (what, shown)
    if answer == FAILED:
        return ("%s%s failed or was stopped in DRS. Render it again." %
                (what, shown))
    if answer == RENDERING:
        return ("%s%s is still rendering in DRS. Companion checks it again "
                "at its next start." % (what, shown))
    where = ("check the file: %s." % ", ".join(note.get("files") or ())
             if note.get("files") else "check the export folder.")
    return ("Companion cannot tell whether %s%s finished; %s" % (
        what[0].lower() + what[1:], shown, where))
