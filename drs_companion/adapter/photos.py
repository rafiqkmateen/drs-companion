"""Photo album work in Resolve: the app's own album, thumbnails, export.

Only the adapter's worker thread runs these methods: the session hands
them to ``ResolveAdapter.photo_job``. Rules kept here:
- this file only imports, makes new albums (import, adopt, album only),
  reads back the newest own import album, reads each photo's own small
  picture from its file (never from DRS) and lists the
  ticked photos for export; it never opens an album or adds a color file;
- export (``ResolveAdapter.export_photos``): the ticked photos go into a
  new album, raw photos get the chosen color file on node 1 when they
  have none (PNG and JPG photos get none), and are rendered as PNG by
  one album job.
  That is the only photo export route.
"""

from __future__ import annotations

import base64
import datetime
import time

from drs_companion.adapter.resolve_adapter import AdapterError, _pool_id
from drs_companion.logic import dngpreview
from drs_companion.logic import photos as logic



def _file_path(clip):
    """Return a Media Pool photo's file path, or "" (never raises)."""
    try:
        return str(clip.GetClipProperty("File Path") or "")
    except Exception:  # noqa: BLE001 - not known: no picture
        return ""


def _read_again(project, clips):
    """The same pool photos ``clips``, read again from the Media Pool.

    DRS 21.2.0.6 refused an album of photo items held for a few jobs, and
    made it from the same photos read again. The current bin is looked in
    first, then every bin; one not found is passed on as it is.
    """
    pool = project.GetMediaPool()
    wanted = [clip.GetUniqueId() for clip in clips]
    here = {}
    folders = [pool.GetCurrentFolder(), pool.GetRootFolder()]
    while folders and not all(uid in here for uid in wanted):
        folder = folders.pop(0)
        if folder:
            for clip in folder.GetClipList() or []:
                here.setdefault(clip.GetUniqueId(), clip)
            folders += list(folder.GetSubFolderList() or [])
    return [here.get(uid, clip) for uid, clip in zip(wanted, clips)]


def _pool_by_id(project, wanted):
    """Return {id: Media Pool item} for the ids ``wanted`` found.

    The current bin is looked in first, then every bin. An id not found
    is left out (never matched by name or place).
    """
    pool = project.GetMediaPool()
    wanted = set(wanted)
    here = {}
    folders = [pool.GetCurrentFolder(), pool.GetRootFolder()]
    while folders and not wanted <= set(here):
        folder = folders.pop(0)
        if folder:
            for clip in folder.GetClipList() or []:
                uid = str(clip.GetUniqueId() or "")
                if uid in wanted:
                    here.setdefault(uid, clip)
            folders += list(folder.GetSubFolderList() or [])
    return here


class PhotoRefused(AdapterError):
    """Resolve did not do what a photo step needs."""


class PhotoWork:
    """Holds the app's own albums and what it knows about each photo."""

    def __init__(self, now=None, clock=None):
        """Start with no album; ``now`` gives the time for names.

        ``clock`` (seconds, rising) times the previews.
        """
        self._now = now or datetime.datetime.now
        self._clock = clock or time.monotonic
        self._preview_reader = None  # tests; else dngpreview's reader
        self.previews_on = True  # the saved setting; off: names only
        self.album = None
        self.album_name = ""
        self._count = 0
        self._items = {}       # id -> PhotoAlbumItem
        self._names = {}       # id -> name
        self._projects = {}    # id -> project unique id at import
        self._pool_ids = {}    # id -> Media Pool id read when listed
        self._pictured = set()  # ids that already have a preview

    # ---- album ---------------------------------------------------------
    def import_photos(self, resolve, project, paths):
        """Import ``paths`` and make a new album of them; list its photos.

        Photos from earlier imports are kept in the list.
        """
        pool = project.GetMediaPool()
        # A plain list of paths: Resolve 21.2.0.6 returned nothing for the
        # README's [{"FilePath": p}] form.
        clips = pool.ImportMedia([str(p) for p in paths]) or []
        if not clips:
            raise PhotoRefused("Resolve did not bring in the photos.")
        return self._new_album(project, clips)

    def adopt(self, resolve, project, clips):
        """Make a new album of pool photos ``clips``; list its photos.

        Used after Import folder: the photos are already in the Media Pool,
        so nothing is imported again. Photos listed before are kept.
        """
        return self._new_album(project,
                               _read_again(project, list(clips or [])))

    def _new_album(self, project, clips):
        name = logic.album_name(self._now(), _album_names(project))
        album = project.GetMediaPool().CreatePhotoAlbumFromPhotos(
            name, clips) if clips else None
        if not album:
            raise PhotoRefused("Resolve did not make the photo album.")
        self.album, self.album_name = album, name
        return self._remember(project, album)

    def restore_latest(self, resolve, project):
        """List the newest own import album of this project (read only).

        The newest album named like the ones import and adopt make; never an
        export or "album only" album. The list starts again from it. Nothing
        is created, opened or selected. None found: an empty list.
        """
        self.clear()
        albums = [project.GetPhotoAlbumByIndex(index) for index in
                  range(1, (project.GetPhotoAlbumCount() or 0) + 1)]
        own = [album for album in albums if album is not None
               and logic.is_import_album(album.GetName())]
        if not own:
            return []
        newest = max(own, key=lambda album: logic.import_album_order(
            album.GetName()))
        self.album, self.album_name = newest, newest.GetName()
        return self._remember(project, newest)

    def album_only(self, resolve, project, ids):
        """Make a new album of the ticked photos; return its name.

        No color file, no render, no export, and the album is not opened.
        """
        if not ids:
            raise PhotoRefused("Select the photos to put in the album first; "
                               "no album was made.")
        clips = [clip for _, clip in self._ticked_items(
            project, ids, "no album was made")]
        name = logic.album_only_name(self._now(), _album_names(project))
        if not project.GetMediaPool().CreatePhotoAlbumFromPhotos(name, clips):
            raise PhotoRefused("Resolve did not make the photo album %s."
                               % name)
        return name

    def reset_pictures(self):
        """Read every photo's picture again on the next ``thumbnails``."""
        self._pictured = set()

    def clear(self):
        """Forget the listed photos and the album name (no Resolve call)."""
        self.album, self.album_name = None, ""
        self._items, self._names, self._projects = {}, {}, {}
        self._pool_ids = {}
        self._pictured = set()

    def drop_links(self):
        """Let go of the DRS objects held, keeping the list (no DRS call).

        Run as DRS is asked to quit; the listed photos stay listed (they are
        found again by their Media Pool ids).
        """
        self.album = None
        self._items = dict.fromkeys(self._items, True)

    def _remember(self, project, album):
        """List ``album``'s photos under new ids; return [{id, name}]."""
        project_id = project.GetUniqueId()
        found = []
        for item in album.GetPhotoList() or []:
            self._count += 1
            uid = "p%d" % self._count
            self._items[uid] = item
            self._names[uid] = item.GetName()
            self._projects[uid] = project_id
            self._pool_ids[uid] = _pool_id(item)
            found.append({"id": uid, "name": self._names[uid]})
        return found

    def thumbnails(self, resolve, project, size=None):
        """Return {id: base64 JPEG} pictures of the app's own album photos.

        0.4.6: DRS is never asked for a photo picture (on a small graphics
        card the request crashed DRS). Each photo's file is found by its
        Media Pool id and the small JPEG stored inside it is read; a photo
        with no such picture, or one from another project, is left out
        (the page shows its name only). Switched off (``previews_on``),
        nothing is read. Photos already pictured are not read again.
        """
        pictures = {}
        if not self.previews_on:
            return pictures
        here = project.GetUniqueId()
        wanted = [uid for uid in self._items
                  if self._projects.get(uid) == here
                  and uid not in self._pictured and self._pool_ids.get(uid)]
        if not wanted:
            return pictures
        pool = _pool_by_id(project, [self._pool_ids[uid] for uid in wanted])
        for uid in reversed(wanted):
            clip = pool.get(self._pool_ids[uid])
            path = _file_path(clip) if clip is not None else ""
            data = (self._preview_reader or dngpreview.embedded_preview)(
                path) if path else None
            if data:
                pictures[uid] = base64.b64encode(data).decode("ascii")
        self._pictured.update(pictures)
        return pictures

    # ---- export (worker thread) ---------------------------------------
    def export_items(self, resolve, project, ids):
        """Return [(name, Media Pool item)] of the ticked photos ``ids``.

        The ticked photos may come from any import of this session; they
        are returned in that order. None or no photo ticked is refused, and
        so is any photo brought into another project than the open one.
        """
        return self._ticked_items(project, ids)

    def _ticked_items(self, project, ids, outcome="nothing was exported"):
        if not ids:
            raise PhotoRefused("Select the photos to export first; nothing "
                               "was exported.")
        # The Media Pool id saved when the photo was listed is the truth:
        # an album item held since then may no longer answer (seen after a
        # later import). The photo is found again by that id, or refused;
        # never by its name, which two photos can share.
        here = project.GetUniqueId()
        for uid in ids:
            if self._items.get(uid) is None:
                raise PhotoRefused("A selected photo is not in the app's "
                                   "list; %s." % outcome)
            name = self._names.get(uid)
            if self._projects.get(uid) != here:
                raise PhotoRefused("%s was brought into another project than "
                                   "the one open in Resolve; %s." % (
                                       name, outcome))
            if not self._pool_ids.get(uid):
                raise PhotoRefused("Resolve did not say which file %s is; "
                                   "%s." % (name, outcome))
        pool = _pool_by_id(project, [self._pool_ids[uid] for uid in ids])
        found = []
        for uid in ids:
            clip = pool.get(self._pool_ids[uid])
            if clip is None:
                raise PhotoRefused(
                    "%s is no longer in the Media Pool, so Companion cannot "
                    "be sure which photo it is; %s. Press Refresh to list "
                    "the photos again." % (self._names.get(uid), outcome))
            found.append((self._names.get(uid), clip))
        return found


def _album_names(project):
    """Return the names of the project's photo albums (read only)."""
    taken = []
    for index in range(1, (project.GetPhotoAlbumCount() or 0) + 1):
        other = project.GetPhotoAlbumByIndex(index)
        if other is not None:
            taken.append(other.GetName())
    return taken
