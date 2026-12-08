"""The Photos view's session: app-side list, ticks and the export folder.

Every Resolve call goes through ``submit("photo_job", fn, *args)``, which
the server wires to the adapter's single worker thread. This file never
touches Resolve objects itself. The only photo change is the export's
chosen color file, set on a ticked photo that has none.
"""

from __future__ import annotations

import concurrent.futures
import threading

from drs_companion.logic import paths
from drs_companion.logic import photos as logic
from drs_companion.adapter.photos import PhotoWork, PhotoRefused
from drs_companion.adapter.resolve_adapter import AdapterError, _detail
from drs_companion.logic.messages import count

_WAIT = 600  # seconds to wait for one Resolve job


def _plain(error):
    """Return an error as plain words; raw Python text goes to the log."""
    if isinstance(error, (AdapterError, logic.PhotoInputError)):
        return str(error)
    if isinstance(error, concurrent.futures.TimeoutError):
        return "Resolve has not answered for %d minutes; nothing more was " \
            "done." % (_WAIT // 60)
    _detail("photos", error)
    return "The app hit an error, so this photo step stopped. The details " \
        "are in DRS_Companion.log."


class PhotoSession:
    """State and actions for the Photos view."""

    def __init__(self, submit=None, pick_files=None, pick_folder=None,
                 work=None, now=None, on_render=None, lut=None,
                 default_folder=None):
        """``submit(job, *args)`` returns a Future run on the worker.

        ``on_render(run, folder)`` is told about a started photo export
        (a ``PhotoAlbumRun``) so its render is tracked like others.
        ``lut`` is the chosen color file (a LutEntry or None), or a
        function that gives it when an export runs.
        ``default_folder()`` gives the folder used until Browse is pressed
        (``<export folder>\\Pictures``); it is made only at export time.
        """
        self._default_folder = default_folder or (lambda: "")
        self._submit = submit
        self._pick_files = pick_files
        self._pick_folder = pick_folder
        self._on_render = on_render
        self._lut = lut if callable(lut) else (lambda: lut)
        self._late = None        # (run, folder) of an export that answered
        self._late_lock = threading.Lock()  # after its wait ran out
        self._work = work or PhotoWork(now=now)
        self.items = []          # [{id, name, ticked, camera, thumb}]
        self.current = None
        self.folder = ""         # chosen with the Photos Browse button
        self.note = ""
        self.note_kind = "info"  # "error" when the note says what failed

    @property
    def work(self):
        """The PhotoWork whose methods run as worker jobs."""
        return self._work

    def target_folder(self):
        """Return where pictures go: the Browse choice, else the default."""
        return self.folder or self._default_folder() or ""

    # ---- state -------------------------------------------------------
    def state(self):
        """Return everything the Photos view shows."""
        connected = self._submit is not None
        return {
            "available": connected,
            "note": self.note if connected else
            "Not connected to DaVinci Resolve.",
            "noteKind": self.note_kind if connected else "error",
            "items": [dict(item) for item in self.items],
            "current": self.current,
            "folder": self.target_folder(),
        }

    # ---- actions -----------------------------------------------------
    def handle(self, name, args=None):
        """Run action ``name``; return (ok, error text or None)."""
        args = args or {}
        action = getattr(self, "_do_" + name, None) \
            if name.startswith("photo_") else None
        if action is None:
            return False, "Unknown photo action %s." % name
        before = self.note
        try:
            action(args)
        except Exception as error:  # adapter errors come back as text
            text = _plain(error)
            self.note, self.note_kind = text, "error"
            return False, text
        if self.note != before:  # the action wrote a new, plain note
            self.note_kind = "info"
        return True, None

    def _run(self, fn, *args):
        if self._submit is None:
            raise logic.PhotoInputError("Not connected to DaVinci Resolve.")
        return self._submit("photo_job", fn, *args).result(_WAIT)

    def _item(self, uid):
        for item in self.items:
            if item["id"] == uid:
                return item
        raise logic.PhotoInputError("That photo is not in the app's album.")

    def _do_photo_import(self, args):
        paths = args.get("paths")
        if paths is None and self._pick_files is not None:
            paths = self._pick_files()
        paths = [p for p in (paths or []) if logic.is_photo_file(p)]
        if not paths:
            raise logic.PhotoInputError("No photo files were chosen.")
        found = self._run(self._work.import_photos, paths)
        self.items += [{"id": f["id"], "name": f["name"], "thumb": "",
                        "ticked": False, "camera": ""} for f in found]
        self.current = found[0]["id"] if found else self.current
        self.note = "Made the photo album %s with %s." % (
            self._work.album_name, count(len(found), "photo"))
        try:  # a missing picture must not undo the import
            pictures = self._run(self._work.thumbnails) or {}
        except Exception as error:  # noqa: BLE001 - reported, not raised
            pictures = {}
            self.note += " Resolve gave no thumbnails (%s)." % error
        for item in self.items:
            item["thumb"] = pictures.get(item["id"], item["thumb"])

    def _do_photo_tick(self, args):
        self._item(args.get("id"))["ticked"] = bool(args.get("ticked"))

    def _do_photo_tick_all(self, args):
        for item in self.items:
            item["ticked"] = True

    def _do_photo_invert(self, args):
        for item in self.items:
            item["ticked"] = not item["ticked"]

    def _do_photo_select(self, args):
        self.current = self._item(args.get("id"))["id"]

    def _do_photo_browse_folder(self, args):
        folder = args.get("folder")
        if folder is None and self._pick_folder is not None:
            folder = self._pick_folder()
        if folder:
            self.folder = logic.check_folder(folder)

    def _do_photo_album_only(self, args):
        if not self.items:
            raise logic.PhotoInputError("Bring in photos first.")
        ids = [item["id"] for item in self.items if item["ticked"]]
        if not ids:
            raise logic.PhotoInputError("Select the photos for the album "
                                        "first; no album was made.")
        name = self._run(self._work.album_only, ids)
        self.note = ("Made the album %s with %s. Nothing was "
                     "exported." % (name, count(len(ids), "photo")))

    # ---- lists filled by the controller's jobs (no Resolve call here) --
    def fill(self, found):
        """Show ``found`` ([{id, name}]) as the whole list, none ticked."""
        self.items = [self._row(f) for f in found or ()]
        self.current = self.items[0]["id"] if self.items else None
        self.note = ("Your photos from the album %s." % self._work.album_name
                     if self.items else "")
        self.note_kind = "info"

    def add(self, found):
        """Add ``found`` from a new album (Import folder) to the list."""
        rows = [self._row(f) for f in found or ()]
        self.items += rows
        if rows:
            self.current = rows[0]["id"]
        self.note = "Made the photo album %s with %s." % (
            self._work.album_name, count(len(rows), "photo"))
        self.note_kind = "info"

    def set_thumbs(self, pictures):
        """Put the previews ({id: picture}) on the listed photos."""
        for item in self.items:
            item["thumb"] = (pictures or {}).get(item["id"], item["thumb"])

    def failed(self, text):
        """Show ``text`` as the Photos note, marked as a problem."""
        self.note, self.note_kind = text, "error"

    def clear(self):
        """Start again: no photos, no Browse folder, no note."""
        self.items, self.current, self.folder = [], None, ""
        self.note, self.note_kind = "", "info"
        self._work.clear()

    @staticmethod
    def _row(found):
        return {"id": found["id"], "name": found["name"], "thumb": "",
                "ticked": False, "camera": ""}

    def _do_photo_export(self, args):
        if not self.items:
            raise logic.PhotoInputError("Bring in photos first.")
        ids = [item["id"] for item in self.items if item["ticked"]]
        if not ids:
            raise logic.PhotoInputError("Select the photos to export first; "
                                        "nothing was exported.")
        # No color file chosen is fine for PNG and JPG photos; only the
        # adapter knows each photo's file, so it refuses when one needs it.
        lut = self._lut()
        folder = self.target_folder()
        if not self.folder and folder:
            # The default Pictures folder is made now, at export time.
            made = paths.ensure_folder(folder)
            if not made.ok:
                raise logic.PhotoInputError(made.message +
                                            " Nothing was exported.")
        folder = logic.check_folder(folder)
        if self._submit is None:
            raise logic.PhotoInputError("Not connected to DaVinci Resolve.")
        future = self._submit("export_photos", self._work, folder, ids, lut)
        try:
            run = future.result(_WAIT)
        except concurrent.futures.TimeoutError:
            future.add_done_callback(
                lambda done, folder=folder: self._answered_late(done, folder))
            raise logic.PhotoInputError(
                "Resolve has not answered for %d minutes. The export may "
                "still start; if it does, the app follows it." % (
                    _WAIT // 60)) from None
        self.note = self._export_note(run, folder)
        if self._on_render is not None:
            self._on_render(run, folder)

    @staticmethod
    def _export_note(run, folder):
        return ("Started the export of %s to %s as PNG files "
                "(16 bit, "
                "original size) from the new %s. PNG and JPG photos "
                "get no color file; the chosen color file was put on each "
                "other photo that had none." % (
                    count(len(run.photos), "selected photo"), folder,
                    PhotoSession._album_text(run)))

    @staticmethod
    def _album_text(run):
        """Return "album <name>", or name every album of a 0.4.12 run."""
        albums = getattr(run, "albums", None)
        if isinstance(albums, list) and len(albums) > 1:
            return "albums " + ", ".join(albums[:-1]) + " and " + albums[-1]
        return "album %s" % run.album

    def _answered_late(self, future, folder):
        """Keep an export that answered after the wait ran out.

        A late failure is shown in the Photos note with its reason.
        """
        if future.cancelled():
            return
        error = future.exception()
        if error is not None:
            with self._late_lock:
                self.note = "The photo export that answered late did not " \
                    "start: %s" % error
                self.note_kind = "error"
            return
        with self._late_lock:
            self._late = (future.result(), folder)

    def late_run(self):
        """Return (run, folder) of a late-starting export once, else None."""
        with self._late_lock:
            late, self._late = self._late, None
        if late is not None:
            self.note, self.note_kind = self._export_note(*late), "info"
        return late
