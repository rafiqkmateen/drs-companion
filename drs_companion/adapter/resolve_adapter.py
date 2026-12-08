"""The only code that talks to DaVinci Resolve.

Every Resolve call goes through a ``ResolveAdapter`` method marked as a
Resolve job; the window runs those on one worker thread
(``drs_companion.adapter.worker``). Each step checks Resolve's return value
and reads back what it set wherever the API allows, and reports failures in
plain words. Automated edits always go on a new, uniquely named timeline;
inside a project the only things ever removed are items this app has just
added to its own new timeline (``_remove_own_items``) and its own render
jobs (``_delete_own_job``). The one exception is the Projects list's
Delete, which the person asks for and confirms: it deletes only the listed
projects named (``_delete_listed_project``), closing the open one first
only when it is one of them (``_close_for_delete``).

Units (see ``api_table.UNITS``): cut ranges are source frames of their clip,
sent to ``AppendToTimeline`` with the end frame excluded (as Resolve
21.2.0.6 reads it); placed cuts are checked with GetLeftOffset and
GetDuration, in timeline frames; transition lengths are timeline frames.
"""

from __future__ import annotations

import datetime
import functools
import json
import os
import re
import sys
import threading
import time
from dataclasses import dataclass, field, replace

from drs_companion.adapter import connection
from drs_companion.adapter import readiness
from drs_companion.adapter.readiness import DrsReadiness
from drs_companion.logic import files, naming, paths, planning, timecode
from drs_companion.logic.buildsteps import BuildReport
from drs_companion.logic.clips import facts_from_properties, \
    timeline_settings_for
from drs_companion.logic.clips import fps_text as clip_fps_text
from drs_companion.logic.cutlist import (CutList, Limits, append_range,
                                         gap_spare_timeline_frames, problems,
                                         timeline_frames_in)
from drs_companion.logic import photos as photo_logic
from drs_companion.logic import requirements
from drs_companion.logic.logline import LogLine
from drs_companion.logic.luts import (ALBUM_RENDER_PRESETS,
                                      lut_readback_matches)
from drs_companion.logic.messages import SCRIPTING_STEPS, count
from drs_companion.logic.messages import count as _count
from drs_companion.logic.motion import measure_motion
from drs_companion.logic.motion_memory import MotionMemory
from drs_companion.logic.transitions import (WorkingRegistry, all_transitions,
                                             assign_starting,
                                             discover_installed,
                                             find_transition,
                                             transition_worked)

BUILD_STEPS = ("format", "clips", "transitions", "lut")
FAILED_STATES = ("Failed", "Cancelled", "Background Render Cancelled",
                 "Remote Render Cancelled")
# The names Resolve gives a project that was never saved (21.2.0.6): "Untitled
# Project", then a number or, once it holds work, a date and time. Any ending
# counts: a wrong "never saved" only skips or refuses, a wrong "saved" hangs.
UNTITLED_PROJECT = re.compile(r"Untitled Project( .+)?")
RENDER_NAME_TRIES = 5  # render names tried before the render step fails
# Media Pool "Type" values read on 21.2.0.6: a DNG is "Still"; timelines and
# photo albums are bin items too but are not clips.
PHOTO_TYPE = "Still"
NOT_CLIP_TYPES = ("Timeline", "Photo Album")
# Photo files that are finished pictures: the photo export puts no color
# file on them (a raw photo, such as a DNG, still gets one).
PLAIN_PHOTO_EXTENSIONS = (".png", ".jpg", ".jpeg")
CUT_PICTURE_SIZE = 480  # cut pictures are shown about 416 x 234
# Clip list pictures: small, and asked for at most this long per idle turn
# (a button pressed meanwhile waits that long for the worker).
CLIP_PICTURE_SIZE = 160
CLIP_PICTURE_SECONDS = 2.5
RATE_TOLERANCE = 0.01  # frame rates closer than this are the same
# A video render that shows no change of state or percent this long is
# reported as stalled (not stopped: StopRendering stops every render).
VIDEO_STALL_SECONDS = 20 * 60
# At most this many switch-backs to the person's timeline while the photo
# render runs (DRS may keep showing the copy); one more when it ends.
RUNNING_SWITCHES = 3


PLAN_STOPPED_TEXT = ("Plan cuts was stopped; no new cuts were planned. Your "
                     "cut list is as it was.")


class AdapterError(Exception):
    """A Resolve step that failed, described in plain words."""


class _EitherSet:
    """Answers ``is_set()`` True when any of the given events is set."""

    def __init__(self, *events):
        self._events = [e for e in events if e is not None]

    def is_set(self):
        """Return True when one of the events is set."""
        return any(e.is_set() for e in self._events)


def resolve_job(func):
    """Mark a method as a Resolve job: worker thread only, plain errors."""
    @functools.wraps(func)
    def wrapper(self, *args, **kwargs):
        self._check_thread()
        self._forget_closed_link()
        try:
            return func(self, *args, **kwargs)
        except AdapterError:
            raise
        except Exception as error:
            # Plain words on screen; the raw error goes to the log file.
            _detail(func.__name__, error)
            if self._still_answering():
                self._say("The app hit an error (Resolve is still "
                          "connected). Nothing more was done; the details "
                          "are in DRS_Companion.log.", "error")
                raise AdapterError("The app hit an error, not Resolve, so "
                                   "this step stopped. DRS is still "
                                   "connected. The details are in "
                                   "DRS_Companion.log.") from error
            self._lost(error)
            raise AdapterError("DaVinci Resolve stopped answering. If DRS "
                               "has closed, press Launch DRS; if it is "
                               "still open, press Refresh.") from error
    wrapper.is_resolve_job = True
    return wrapper


def _detail(what, error):
    """Print a raw error for DRS_Companion.log; never shown, never raises."""
    try:
        print("Companion detail (%s): %s: %s" % (what, type(error).__name__,
                                                 error), file=sys.stderr)
    except Exception:  # noqa: BLE001 - no log to write to
        pass


@dataclass
class Status:
    """The top bar readout and the not-connected state."""

    connected: bool
    product: str = ""
    version: str = ""
    studio: bool = False
    project: str = ""
    timeline: str = ""
    clip_count: int = 0      # bin items, not counting timelines or albums
    resolve_running: bool | None = None
    steps: tuple = ()
    message: str = ""
    video_count: int = 0
    photo_count: int = 0
    project_id: str = ""     # the open project's unique id (names repeat)
    after_lost: bool = False  # this connect follows a lost connection
    closed: bool = False      # Companion has just closed DRS
    starting: bool = False    # DRS runs but is not ready: it was not asked
    project_list: bool = False  # DRS shows no page: its project list is up
    folder: str = ""  # DRS's current project folder name ("" at the top)
    # The open project's creationDate when its name is listed in that
    # folder ("" when not known); 0.4.12, so notes are forgotten only for
    # the very project deleted.
    project_created: str = ""
    # DRS answered but is not Studio 21.2 or newer, or would not say:
    # Companion may not be used (only product, version, Studio were read).
    blocked: bool = False
    have: str = ""  # which DRS answered, in plain words (when blocked)
    readable: bool = True  # its version and Studio answers could be read


@dataclass
class ImportResult:
    """What import_folder brought in: a count and the photo items.

    ``photos`` are the imported Media Pool photo items, handed unchanged to
    ``PhotoWork.adopt``.
    """

    count: int = 0
    photos: tuple = ()


@dataclass
class Plan:
    """A planned cut list and the limits it is checked against."""

    cut_list: CutList
    limits: Limits


@dataclass
class BuildOptions:
    """What a build needs besides the cut list."""

    limits: Limits
    lut: object = None
    render: bool = False
    preset: str | None = None
    output_folder: str | None = None
    project_id: str | None = None  # the project the cuts were planned in


@dataclass
class BuildResult:
    """The new timeline's name, its step report and any render job id."""

    timeline_name: str
    report: BuildReport
    job_id: str | None = None


@dataclass
class RenderProgress:
    """How one render job is going."""

    state: str
    percent: int
    done: bool
    failed: bool
    text: str


@dataclass
class PhotoResult:
    """The photo file written and any photo render job."""

    path: str
    job_id: str | None = None
    render_file: str = ""  # target folder + OutputFilename, "" if unknown


@dataclass
class PhotoAlbumRun:
    """One album export: its new album, its one job and the files due.

    ``photos`` is [(photo name, file name, (width, height) or None)].
    ``started`` is the wall time the job started (file times are compared
    with it); ``elapsed`` and ``quiet`` count seconds between reads that
    returned, each read counted as at most READ_GAP_SECONDS.
    """

    folder: str
    album: str
    stamp: str
    photos: list = field(default_factory=list)
    before: object = None
    job: str | None = None
    notes: list = field(default_factory=list)
    started: float = 0.0
    limit: float = 0.0
    elapsed: float = 0.0
    quiet: float = 0.0
    last_read: float | None = None
    seen: tuple | None = None
    moved: bool = False  # the percent went above 0 at least once
    final: object = None
    colored: list = field(default_factory=list)  # photos given the color
    lut_name: str = ""                           # file by this run
    # Media Pool ids of the ticked PNG and JPG photos: they get no color
    # file (they are finished pictures already).
    plain: set = field(default_factory=set)
    # 0.4.12: photos of the same name (a.jpg, a.tif) go into separate albums,
    # one job each, started together. ``groups`` holds each photo's album
    # number; ``albums`` and ``jobs`` hold every one (``album`` and ``job``
    # are the first).
    groups: list = field(default_factory=list)
    albums: list = field(default_factory=list)
    jobs: list = field(default_factory=list)

    def album_text(self):
        """Return "album <name>", or "albums <a> and <b>" for several."""
        names = self.albums or [self.album]
        if len(names) == 1:
            return "album " + names[0]
        return "albums " + ", ".join(names[:-1]) + " and " + names[-1]

    def left_text(self):
        """Say the new album or albums were left in the project."""
        return "The new %s %s left in the project." % (
            self.album_text(), "was" if len(self.albums) < 2 else "were")

    def carry_text(self):
        """Name the photos this run gave the color file, or ""."""
        if not self.colored:
            return ""
        return (" These photos now carry the color file %s (it stays on "
                "them in every album): %s." % (self.lut_name,
                                              ", ".join(self.colored)))


def _megabytes(size):
    return "%.1f MB" % (size / 1e6)


def _clip_seconds(facts):
    """Return a clip's length in seconds (0 when not known)."""
    try:
        seconds = float(facts.frames) / float(facts.fps)
    except (TypeError, ValueError, ZeroDivisionError, AttributeError):
        return 0.0
    return seconds if seconds > 0 else 0.0


def _plan_progress(index, count, fraction, elapsed):
    """Return Plan cuts' {"percent", "detail"} while ffmpeg reads."""
    fraction = min(max(fraction, 0.0), 1.0)
    detail = "Reading clip %d of %d. Long videos can take several minutes." \
        % (index + 1, count)
    if fraction >= 0.02 and elapsed >= 2:
        left = elapsed / fraction * (1 - fraction)
        detail += " About %s left." % (
            "%d seconds" % max(1, round(left)) if left < 60 else
            "1 minute" if left < 90 else "%d minutes" % round(left / 60))
    return {"percent": int(fraction * 100), "detail": detail}


def _pool_id(item):
    """Return the Media Pool id of an album photo, or None (never raises)."""
    try:
        clip = item.GetMediaPoolItem()
        uid = clip.GetUniqueId() if clip is not None else None
    except Exception:  # noqa: BLE001 - not known
        return None
    return str(uid) if uid else None


def _is_plain_photo(name, clip):
    """True when a photo's file is a PNG or JPG (by "File Path", else name).

    Such a photo is a finished picture, so it gets no color file.
    """
    try:
        path = str(clip.GetClipProperty("File Path") or "")
    except Exception:  # noqa: BLE001 - unknown: the name decides
        path = ""
    extension = os.path.splitext(path or str(name or ""))[1].lower()
    return extension in PLAIN_PHOTO_EXTENSIONS


def _name_kind(item):
    """Return "plain" (PNG or JPG), "other" or None from a photo's name.

    For an album photo whose file DRS did not say: None when its name has
    no photo file type (or cannot be read), so it is never guessed.
    """
    try:
        name = str(item.GetName() or "")
    except Exception:  # noqa: BLE001 - not known
        return None
    extension = os.path.splitext(name)[1].lower()
    if extension in PLAIN_PHOTO_EXTENSIONS:
        return "plain"
    return "other" if extension in files.PHOTO_EXTENSIONS else None


def _safe_name(item):
    """Return a photo's name for a message ("a photo" if unreadable)."""
    try:
        return str(item.GetName() or "") or "a photo"
    except Exception:  # noqa: BLE001 - only for the words
        return "a photo"


def _photo_size(clip):
    """Return (width, height) from a photo's "Resolution", else None."""
    try:
        text = str((clip.GetClipProperty() or {}).get("Resolution") or "")
        width, height = (int(n) for n in text.lower().split("x"))
    except (ValueError, TypeError, AttributeError):
        return None
    return (width, height) if width > 0 and height > 0 else None


def _within(value, wanted, slack):
    """Return True when ``value`` is a number at most ``slack`` off."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return abs(value - wanted) <= slack


def _folder_key(path):
    """Return a folder path in one comparable form."""
    return os.path.normcase(os.path.normpath(str(path))).rstrip("\\/")


def _file_size(path):
    try:
        return os.path.getsize(path) if path else None
    except OSError:
        return None


def _read_ids(path):
    """Return the project ids saved in ``path`` (none when unreadable)."""
    if not path:
        return set()
    try:
        with open(path, encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return set()
    if not isinstance(data, list):
        return set()
    return {x for x in data if isinstance(x, str) and x}


def _write_ids(path, ids):
    """Save ``ids`` to ``path`` safely; return a problem text or ''."""
    if not path:
        return ""
    temp = path + ".tmp"
    try:
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(sorted(ids), handle, indent=1)
        os.replace(temp, path)
    except OSError as error:
        return str(error)
    return ""


class ResolveAdapter:
    """Everything the app asks of DaVinci Resolve."""

    def __init__(self, script_module=None, module_loader=None, env=None,
                 log=None, file_size=None, process_check=None, starter=None,
                 exists=os.path.exists, sleep=time.sleep, clock=None,
                 now=None, wall=None, png_facts=None,
                 own_projects_file=None, motion_popen=None,
                 ready_check=None, page_log=None, motion_memory_file=None,
                 file_stat=None, drive_state=None):
        """Set up; every outside effect can be replaced for tests.

        ``wall`` gives the wall time compared with file times, and
        ``png_facts`` reads a written photo (logic.photos.png_facts).
        ``motion_popen`` starts ffmpeg for Plan cuts (the practice run
        gives a slow stand-in). ``ready_check`` says whether DRS may be
        asked at all (readiness.READY, STARTING or NOT_RUNNING); the real
        start reads DRS's log (readiness.DrsReadiness), while an injected
        script module or loader (tests, practice run) is always ready.
        ``page_log`` gives DRS's log tail (None: unreadable) to confirm
        its project list; with an injected module it is unreadable.
        ``motion_memory_file`` keeps what Plan cuts read from each video
        (None: nothing is kept); ``file_stat`` and ``drive_state`` replace
        its file and drive looks (logic.motion_memory) for tests and the
        practice run.
        """
        self._motion_popen = motion_popen
        self._motion_memory_file = motion_memory_file
        self._file_stat = file_stat
        self._drive_state = drive_state
        self._motion_memory = None  # read on the first Plan cuts
        self.plan_progress = None  # Plan cuts' progress while ffmpeg reads
        # Set once by Close Companion: Plan cuts stops reading for good.
        self._plan_stop = threading.Event()
        # The running Plan cuts' own stop event (the Stop button), or None.
        self._plan_cancel = None
        # Photo render job -> (person's timeline, copy id, marks, copy name)
        self._switch_back = {}
        # Photo render job -> switch-backs tried while it runs, and whether
        # "current again" was said (once per render).
        self._switch_tries = {}
        # Still photo render job -> the person's timeline id, to remove the
        # finished job once that timeline is current again.
        self._still_theirs = {}
        self._wall = wall or time.time
        self._png_facts = png_facts or photo_logic.png_facts
        self._render_watch = {}
        self._album_running = None  # the album run not yet judged ended
        self._script_module = script_module
        self._module_loader = module_loader or connection.load_script_module
        self._env = os.environ if env is None else env
        self._log = log if log is not None else (lambda line: None)
        self._file_size = file_size or _file_size
        self._process_check = process_check or connection.resolve_running
        real = script_module is None and module_loader is None
        if ready_check is None:
            if real:
                ready_check = DrsReadiness(
                    lambda: self._process_check(), env=self._env)
            else:
                ready_check = lambda: readiness.READY  # noqa: E731
        self._ready_check = ready_check
        # Has the DRS the link was made with gone? Asked before every job.
        self._link_runs = ()  # the copies running when it was made
        self._runs_check = readiness.resolve_start_times if real \
            else (lambda: ())
        self._closed_check = (lambda: readiness.link_gone(
            self._link_runs, readiness.resolve_start_times())) if real \
            else (lambda: False)
        if page_log is None:
            folder = readiness.log_folder(self._env)
            page_log = (lambda: readiness.read_log_tail(folder)) if real \
                else (lambda: None)
        self._page_log = page_log
        self._starter = starter or connection.start_program
        self._exists = exists
        self._sleep = sleep
        self._clock = clock or time.monotonic
        self._now = now or datetime.datetime.now
        self._resolve = None
        self._was_lost = False  # DRS stopped answering since the last connect
        # This DRS run has answered Companion (cleared when DRS is seen
        # not running or starting): a later silence is not a setting.
        self._answered = False
        # The last project listing's library, open project and saved
        # dates (list_projects), checked before Delete and Open.
        self._listing = None
        # The last DRS that answered does not qualify (requirements): the
        # quiet look reads only its product, version and Studio.
        self._blocked = False
        self._thread_ident = None
        self._clips = {}
        self._own_timelines = set()
        # Projects this app made (ids), kept in ``own_projects_file`` so a
        # project it made is still its own after the app is opened again.
        self._own_projects_file = own_projects_file
        self._own_projects = _read_ids(own_projects_file)
        self._own_jobs = set()  # render jobs this app has added (ids)
        self._added = set()
        self._names = {}
        self.installed = []
        self.registry = WorkingRegistry()

    # ----- plumbing -------------------------------------------------------

    def set_log(self, log):
        """Send log lines to ``log`` from now on (the window's queue)."""
        self._log = log

    def bind_thread(self, ident):
        """Allow Resolve jobs only on thread ``ident`` (None: any thread)."""
        self._thread_ident = ident

    def _check_thread(self):
        if self._thread_ident is not None and \
                threading.get_ident() != self._thread_ident:
            raise AdapterError("Resolve calls must run on the app's worker "
                               "thread.")

    def _say(self, text, level="info"):
        self._log(LogLine.make(text, level, when=self._now()))

    def _still_answering(self):
        """Return True when Resolve still answers a simple question."""
        if self._resolve is None:
            return False
        try:
            return self._resolve.GetProjectManager() is not None
        except Exception:  # any failure here means Resolve is gone
            return False

    def _lost(self, error):
        if self._resolve is not None:
            self._resolve = None
            self._was_lost = True
            _detail("lost the connection", error)
            self._say("Lost the connection to DaVinci Resolve.", "warning")

    def _forget_closed_link(self):
        """Once the linked DRS has gone, never use the old link."""
        if self._resolve is None:
            return
        try:
            closed = self._closed_check()
        except Exception:  # noqa: BLE001 - doubt: the link stays
            closed = False
        if closed:
            self._lost("the DRS this link was made with has gone")
            self._clips = {}  # its clips are not asked either

    def _pm(self):
        if self._resolve is None:
            raise AdapterError("Not connected to DaVinci Resolve. Press "
                               "Refresh.")
        manager = self._resolve.GetProjectManager()
        if manager is None:
            self._lost("no project manager")
            raise AdapterError("DaVinci Resolve stopped answering. If DRS "
                               "has closed, press Launch DRS; if it is "
                               "still open, press Refresh.")
        return manager

    def _project(self):
        project = self._pm().GetCurrentProject()
        if not project:
            raise AdapterError("Open a project in Resolve first.")
        return project

    def _clip(self, uid):
        if uid not in self._clips:
            self._read_bin()
        if uid not in self._clips:
            raise AdapterError("A selected clip is no longer in the current "
                               "bin. Press Refresh.")
        return self._clips[uid]

    def _read_bin(self):
        project = self._project()
        folder = project.GetMediaPool().GetCurrentFolder()
        self._clips = {}
        found = []
        for item in (folder.GetClipList() or []) if folder else []:
            props = item.GetClipProperty() or {}
            uid = item.GetUniqueId()
            facts = facts_from_properties(
                uid, props, self._file_size(props.get("File Path")))
            self._clips[uid] = (item, facts)
            found.append(facts)
        return found

    @property
    def added_ids(self):
        """Return the ids of every timeline item this app has added."""
        return frozenset(self._added)

    def _track_added(self, items):
        for item in items:
            self._added.add(item.GetUniqueId())

    @staticmethod
    def _item_ids(timeline):
        """Return the ids of every picture and sound item on ``timeline``."""
        ids = set()
        for kind in ("video", "audio"):
            for index in range(1, (timeline.GetTrackCount(kind) or 0) + 1):
                ids.update(i.GetUniqueId() for i in
                           timeline.GetItemListInTrack(kind, index) or [])
        return ids

    def _track_appended(self, timeline, items, before):
        """Record what the app's own append placed, with its linked sound.

        Seen in 21.2.0.6: AppendToTimeline returns only the video item; the
        sound is on the audio track, reached with GetLinkedItems. A linked
        item counts only when it is on ``timeline`` and was not there
        before the append (``before``: the item ids read just before).
        """
        self._track_added(items)
        new = self._item_ids(timeline) - set(before)
        for item in items:
            for linked in item.GetLinkedItems() or []:
                uid = linked.GetUniqueId()
                if uid in new:
                    self._added.add(uid)

    def _require_own(self, timeline):
        """Refuse to change any timeline this app did not just make."""
        if timeline.GetUniqueId() not in self._own_timelines:
            raise AdapterError("The app only changes its own new timeline; "
                               "nothing was changed.")

    def _remove_own_items(self, timeline, items):
        """Remove items this app just added to its own new timeline only."""
        self._require_own(timeline)
        if any(i.GetUniqueId() not in self._added for i in items):
            raise AdapterError("The app only removes items it added itself; "
                               "nothing was removed.")
        return bool(timeline.DeleteClips(items))

    def _timeline_names(self, project):
        names = []
        for index in range(1, (project.GetTimelineCount() or 0) + 1):
            timeline = project.GetTimelineByIndex(index)
            if timeline:
                names.append(timeline.GetName())
        return names

    def _new_timeline(self, project, kind):
        name = naming.unique_name(naming.timeline_name(kind, self._now()),
                                  self._timeline_names(project))
        timeline = project.GetMediaPool().CreateEmptyTimeline(name)
        if not timeline:
            raise AdapterError("Resolve did not make the new timeline %s."
                               % name)
        self._own_timelines.add(timeline.GetUniqueId())
        self._say("Made the new timeline %s." % name)
        return timeline, name

    def _make_current(self, project, timeline):
        # Always sent, even when the timeline already reads as current:
        # on 21.2.0.6 only SetCurrentTimeline clears a current photo album
        # (crash-guard probe, 2026-11-30).
        wanted = timeline.GetUniqueId()
        project.SetCurrentTimeline(timeline)
        current = project.GetCurrentTimeline()
        return bool(current) and current.GetUniqueId() == wanted

    def _set_format(self, timeline, facts):
        """Give the app's new timeline the clip's size and frame rate.

        Resolve 21.2.0.6 refuses a dict holding a fractional rate (59.94)
        even when the timeline already has it, so the rate is only sent when
        the timeline reads another one. Success is judged by reading the
        size and rate back, not by the call's answer.
        """
        self._require_own(timeline)
        wanted = timeline_settings_for(facts)
        now = timecode.parse_fps(
            (timeline.GetSettings() or {}).get("timelineFrameRate"))
        send = dict(wanted)
        if now is not None and facts.fps and \
                abs(now - facts.fps) <= RATE_TOLERANCE:
            del send["timelineFrameRate"]
        accepted = timeline.SetSettings(send)
        back = timeline.GetSettings() or {}
        rate = timecode.parse_fps(back.get("timelineFrameRate"))
        if str(back.get("timelineResolutionWidth")) != \
                wanted["timelineResolutionWidth"] or \
                str(back.get("timelineResolutionHeight")) != \
                wanted["timelineResolutionHeight"] or \
                rate is None or abs(rate - facts.fps) > RATE_TOLERANCE:
            return False, "%sThe timeline reads back as %sx%s at %s fps, " \
                "not %sx%s at %s fps." % (
                    "" if accepted else "Resolve did not accept the "
                    "timeline settings. ",
                    back.get("timelineResolutionWidth"),
                    back.get("timelineResolutionHeight"),
                    back.get("timelineFrameRate"), facts.width,
                    facts.height, wanted["timelineFrameRate"])
        return True, "%d x %d at %s fps, matching %s." % (
            facts.width, facts.height, wanted["timelineFrameRate"],
            facts.name)

    def _current_timeline(self, project):
        timeline = project.GetCurrentTimeline()
        if not timeline:
            raise AdapterError("Open a timeline in Resolve first.")
        return timeline

    # ----- connection ----------------------------------------

    @resolve_job
    def thread_ident(self):
        """Return the thread this job ran on (for a check)."""
        return threading.get_ident()

    def _gate(self):
        """READY, STARTING or NOT_RUNNING: may DRS be asked at all?

        Asked before every outside call to DRS (connect and peek, the only
        two): a call while DRS starts breaks DRS's own script link. A
        check that fails counts as STARTING (nothing is asked).
        """
        try:
            gate = self._ready_check()
        except Exception:  # noqa: BLE001 - doubt means do not ask
            gate = readiness.STARTING
        if gate != readiness.READY:
            self._answered = False  # closed or starting: a new run next
        return gate

    def _drop_link(self):
        """Forget a link from an earlier DRS run without using it."""
        if self._resolve is not None:
            self._resolve = None
            self._was_lost = True
            self._clips = {}

    def _project_list_up(self):
        """True when DRS shows no page: it waits with its project list up.

        Proven on 21.2 (2026-12-04): GetCurrentPage() returns None then,
        and DRS logs "Main view page is changed to 12". When the log can
        be read, its last such line must be 12 too (no false alarm from a
        page read alone). A read that fails says nothing (False); the lost
        link is found by the calls around it.
        """
        try:
            if self._resolve.GetCurrentPage() is not None:
                return False
        except Exception:  # noqa: BLE001 - no false alarm from a bad read
            return False
        try:
            text = self._page_log()
        except Exception:  # noqa: BLE001 - unreadable: the page alone
            text = None
        if text is None:
            return True
        return readiness.last_main_page(text) == readiness.PROJECT_LIST_PAGE

    def _disconnected(self, message, running=None):
        if running is None:
            running = self._process_check()
        if not message and running and self._answered:
            # It answered this run: a quit, or a hang, not the setting.
            message = ("DaVinci Resolve stopped answering. If DRS is "
                       "closing, wait: Companion says when it has closed. "
                       "If DRS stays open, press Refresh.")
        if not message:
            message = ("DaVinci Resolve is running but does not answer. "
                       "Check that External scripting is set to Local."
                       if running else
                       "DaVinci Resolve is not open. Press Launch DRS to "
                       "open it; Companion connects by itself.")
        self._say(message, "warning")
        return Status(False, resolve_running=running, steps=SCRIPTING_STEPS,
                      message=message)

    @resolve_job
    def connect(self):
        """Connect (or reconnect) to Resolve and return the status.

        Nothing is asked of DRS unless the gate says it is ready.
        """
        gate = self._gate()
        if gate != readiness.READY:
            self._drop_link()
        if gate == readiness.NOT_RUNNING:
            return self._disconnected("", running=False)
        if gate == readiness.STARTING:
            return Status(False, resolve_running=True, starting=True,
                          message=readiness.STARTING_TEXT)
        self._resolve = None
        try:
            module = self._script_module or self._module_loader(self._env)
        except (ImportError, OSError) as error:
            return self._disconnected(
                "Resolve's scripting library could not be loaded (%s). "
                "Check that DaVinci Resolve Studio is installed." % error)
        try:
            resolve = module.scriptapp("Resolve")
        except (OSError, RuntimeError, AttributeError):
            resolve = None
        if not resolve:
            return self._disconnected("")
        self._answered = True
        # Checked before the link is kept: a DRS that does not qualify is
        # asked nothing more, and no other job can reach it.
        product, version, studio = self._identity(resolve)
        if not requirements.drs_qualifies(version, studio):
            self._blocked = True
            return Status(False, product=product, version=version,
                          studio=studio is True, resolve_running=True,
                          blocked=True,
                          have=requirements.have_text(product, version,
                                                      studio),
                          readable=requirements.readable(version, studio),
                          message=requirements.BLOCKED_REFUSED_TEXT)
        self._blocked = False
        self._resolve = resolve
        try:
            self._link_runs = tuple(self._runs_check())
        except Exception:  # noqa: BLE001 - unknown: only helpers count
            self._link_runs = ()
        status = self.status()
        status.after_lost, self._was_lost = self._was_lost, False
        self._say("Connected to %s %s." % (status.product, status.version),
                  "good")
        return status

    @staticmethod
    def _identity(resolve):
        """Read (product, version, studio); never raises.

        Nothing else is asked. A read that fails or gives the wrong kind
        of answer reads as "" (product, version) or None (studio), which
        does not qualify.
        """
        answers = []
        for name, kind in (("GetProductName", str),
                           ("GetVersionString", str), ("IsStudio", bool)):
            try:
                value = getattr(resolve, name)()
            except Exception:  # noqa: BLE001 - unreadable: fail closed
                value = None
            answers.append(value if isinstance(value, kind) else None)
        product, version, studio = answers
        return product or "", version or "", studio

    @resolve_job
    def status(self):
        """Return the readout: connection, project, timeline, clip count."""
        if self._resolve is None:
            return Status(False, resolve_running=self._process_check(),
                          steps=SCRIPTING_STEPS,
                          message="Not connected to DaVinci Resolve.")
        resolve = self._resolve
        status = Status(True, product=resolve.GetProductName() or "",
                        version=resolve.GetVersionString() or "",
                        studio=bool(resolve.IsStudio()),
                        project_list=self._project_list_up())
        manager = self._pm()
        try:
            folder = manager.GetCurrentFolder()
            status.folder = folder if isinstance(folder, str) else ""
        except Exception:  # noqa: BLE001 (a folder read never fails connect)
            status.folder = ""
        project = manager.GetCurrentProject()
        if project:
            status.project = project.GetName() or ""
            timeline = project.GetCurrentTimeline()
            status.timeline = timeline.GetName() if timeline else ""
            status.project_id = str(project.GetUniqueId() or "")
            if status.project:
                status.project_created = (self._created_now(manager) or
                                          {}).get(status.project, "")
            folder = project.GetMediaPool().GetCurrentFolder()
            for item in (folder.GetClipList() or []) if folder else []:
                try:
                    kind = str(item.GetClipProperty("Type") or "")
                except Exception:  # noqa: BLE001 (a count never fails connect)
                    kind = ""
                if kind in NOT_CLIP_TYPES:
                    continue
                status.clip_count += 1
                if "Video" in kind:
                    status.video_count += 1
                elif kind == PHOTO_TYPE:
                    status.photo_count += 1
        return status

    def launch_resolve(self):
        """Start DaVinci Resolve. Only ever called by the button."""
        path = paths.resolve_executable(self._env)
        if not path or not self._exists(path):
            raise AdapterError("DaVinci Resolve could not be found at %s."
                               % path)
        self._starter(path)
        self._say("Starting DaVinci Resolve. Companion connects by itself "
                  "once DRS answers.")

    @property
    def was_lost(self):
        """True when DRS stopped answering since the last connect."""
        return self._was_lost

    def peek(self):
        """A quiet, light look at DRS for the worker's idle check.

        Worker thread only; logs nothing and raises nothing. Returns
        ("answering",) or ("silent",) while not connected (does DRS answer
        scripts yet?), ("project", id, list_up) while connected ("" with
        no project open; list_up: DRS shows its project list, no page),
        ("lost",) when DRS no longer answers, or None while the app's
        photo export runs (nothing is asked then). While DRS is not
        ready nothing is asked: ("starting",) while it starts (an earlier
        run's link is dropped unused), and ("silent",) while it is not
        running (None if connected: the process watch decides). After a
        DRS that does not qualify, only its product, version and Studio
        are read: ("blocked",) while it still does not, ("answering",)
        once it does.
        """
        self._check_thread()
        if self._resolve is not None and self._album_running is not None:
            return None
        gate = self._gate()
        if gate == readiness.STARTING:
            self._drop_link()
            return ("starting",)
        if gate == readiness.NOT_RUNNING:
            if self._resolve is not None and \
                    getattr(self._ready_check, "helpers_only", False):
                # DRS is surely closed: the old link is never used again.
                self._drop_link()
                return ("lost",)
            # One missed process look is not "gone": the link is kept and
            # the process watch (two misses) decides.
            return ("silent",) if self._resolve is None else None
        if self._resolve is None:
            try:
                module = self._script_module or \
                    self._module_loader(self._env)
                resolve = module.scriptapp("Resolve")
            except Exception:  # noqa: BLE001 - not answering yet
                return ("silent",)
            if not resolve:
                return ("silent",)
            if not self._blocked:
                return ("answering",)
            # A DRS that did not qualify: only its product, version and
            # Studio are read again, so a passing glitch heals itself.
            _, version, studio = self._identity(resolve)
            return ("answering",) if requirements.drs_qualifies(
                version, studio) else ("blocked",)
        if self._album_running is not None:
            return None
        try:
            manager = self._resolve.GetProjectManager()
            if manager is None:
                raise AdapterError("no project manager")
            project = manager.GetCurrentProject()
            key = str(project.GetUniqueId() or "") if project else ""
        except Exception:  # noqa: BLE001 - DRS has gone or hung up
            self._resolve = None
            self._was_lost = True
            return ("lost",)
        return ("project", key, self._project_list_up())

    # ----- project, import, clips -------------------

    @resolve_job
    def create_project(self, name):
        """Save the open project, then create and open project ``name``.

        The save follows ``_save_open_project``; the duplicate-name check
        comes first, so a used name changes nothing.
        """
        clean, problem = naming.check_project_name(name)
        if problem:
            raise AdapterError(problem)
        manager = self._pm()
        listed = manager.GetProjectListInCurrentFolder() or []
        if clean in listed:
            raise AdapterError("A project called %s already exists; choose "
                               "another name." % clean)
        self._save_open_project(manager, "no new project was made",
                                listed)
        if not manager.CreateProject(clean):
            raise AdapterError("Resolve did not create the project %s."
                               % clean)
        opened = manager.GetCurrentProject()
        if not opened or opened.GetName() != clean:
            raise AdapterError("Resolve did not open the new project %s."
                               % clean)
        # DRS lists a new project (and keeps it) only once it is saved, so
        # it is saved now; the project is made either way.
        try:
            saved = bool(manager.SaveProject())
        except Exception:  # noqa: BLE001 - the create itself worked
            saved = False
        if not saved:
            self._say("The new project %s could not be saved yet. Until DRS "
                      "saves it, it is not in the Projects list, and it is "
                      "lost if DRS is ended." % clean, "warning")
        uid = opened.GetUniqueId()
        if uid:
            self._own_projects.add(uid)
            problem = _write_ids(self._own_projects_file, self._own_projects)
            if problem:
                self._say("The app could not note that it made this project "
                          "(%s); after a restart it will not set its frame "
                          "rate." % problem, "warning")
        self._clips = {}
        self._say("Created and opened the project %s." % clean, "good")
        return clean

    def _save_open_project(self, manager, stops, listed=None):
        """Save the open project before a step that leaves it; or raise.

        A never-saved project is not saved: SaveProject on it opens a box
        in Resolve and waits for a person (21.2.0.6). If it is empty it is
        left; otherwise nothing is done. An empty untitled project whose
        save fails is left too. ``stops`` ends the save-failed text.
        """
        if listed is None:
            listed = manager.GetProjectListInCurrentFolder() or []
        current = manager.GetCurrentProject()
        title = current.GetName() if current else None
        untitled = isinstance(title, str) and \
            bool(UNTITLED_PROJECT.fullmatch(title))
        if untitled and title not in listed:
            if not self._project_is_empty(current):
                raise AdapterError(
                    "The project open in Resolve has never been saved and "
                    "has work in it. Save it in Resolve under a name, then "
                    "try again. Nothing was changed.")
            self._say("The open project %s was empty and never saved, so "
                      "it was not saved." % title)
        elif current:
            if manager.SaveProject():
                self._say("Saved the project %s." % current.GetName())
            elif untitled and self._project_is_empty(current):
                # A blank project can share a listed name; its save returns
                # False (21.2.0.6) and it holds nothing to lose.
                self._say("The open project %s was empty and could not be "
                          "saved, so it was left." % title)
            else:
                raise AdapterError("The open project could not be saved, so "
                                   "%s." % stops)

    # ----- the Projects list ----------------------------------------------

    @staticmethod
    def _folder_now(manager):
        """Return DRS's current project folder name; or raise.

        A read that fails or is not text refuses the step, so a changed
        folder is never taken for the same one.
        """
        try:
            folder = manager.GetCurrentFolder()
        except Exception as error:  # noqa: BLE001 - doubt means refuse
            _detail("project folder", error)
            folder = None
        if not isinstance(folder, str):
            raise AdapterError("DRS did not say which project folder it "
                               "shows, so nothing was changed. Open "
                               "Projects again.")
        return folder

    @staticmethod
    def _names_now(manager):
        """Return the project names in DRS's current folder, or None."""
        listed = manager.GetProjectListInCurrentFolder()
        if not isinstance(listed, list):
            return None
        return [n for n in listed if isinstance(n, str)]

    @staticmethod
    def _created_now(manager, key="creationDate"):
        """Return {name: creationDate} for DRS's current folder, or None.

        ``key`` names another date to read (lastModifiedDate). Only names
        whose date is non-empty text are kept. A call that fails or does
        not give a dict (for example a DRS without it) gives None.
        """
        try:
            found = manager.GetProjectAttributesInCurrentFolder()
        except Exception as error:  # noqa: BLE001 - unknown: no dates
            _detail("project dates", error)
            return None
        if not isinstance(found, dict):
            return None
        dates = {}
        for name, info in found.items():
            date = info.get(key) if isinstance(info, dict) else None
            if isinstance(name, str) and isinstance(date, str) and date:
                dates[name] = date
        return dates

    def _same_projects(self, manager, names, created, outcome):
        """Refuse unless each of ``names`` is the very project listed.

        A project is the one listed only when DRS gives it the creationDate
        it had in the list (``created``: {name: date}); a same-named
        project in a same-named folder has another. Dates that cannot be
        read refuse too, with their own message (Open Projects again would
        only refuse again): do it in DRS itself. Nothing is changed before
        this check.
        """
        now = self._created_now(manager)
        for name in names:
            wanted = (created or {}).get(name) if isinstance(
                created, dict) else None
            if not isinstance(wanted, str) or not wanted or not now:
                raise AdapterError(
                    "DRS did not give its projects' creation dates, so "
                    "Companion cannot tell that %s is the project that was "
                    "listed; nothing was changed. %s it in DRS itself "
                    "instead." % (name, "Open" if "opened" in outcome
                                  else "Delete"))
            if now.get(name) != wanted:
                raise self._not_confirmed(name, outcome)

    @staticmethod
    def _not_confirmed(name, outcome):
        return AdapterError(
            "Companion could not confirm that %s in DRS is the project that "
            "was listed (DRS may show another folder of the same name), so "
            "%s. Open Projects again." % (name, outcome))

    @staticmethod
    def _library_now(manager):
        """Return DRS's project library (a dict), or None when unknown."""
        try:
            found = manager.GetCurrentProjectLibrary()
        except Exception as error:  # noqa: BLE001 - unknown library
            _detail("project library", error)
            return None
        return dict(found) if isinstance(found, dict) and found else None

    def _same_since_listing(self, manager, names, open_now, outcome):
        """Refuse unless the library and the saved dates are as listed.

        0.4.16: an exported and imported copy can keep a never-changed
        project's creationDate, but its lastModifiedDate is the import
        (real DRS, 2026-12-08). The library must be the listed one (read
        at one time only counts as changed). The open project's date is
        never compared (Live Save moves it), whether it was open at
        listing or is open now (``open_now``). Without a listing in this
        run nothing is compared here.
        """
        listing = self._listing
        if listing is None or not names:
            return
        if self._library_now(manager) != listing["library"]:
            raise self._not_confirmed(names[0], outcome)
        now = self._created_now(manager, "lastModifiedDate") or {}
        for name in names:
            if name in (listing["open"], open_now):
                continue
            if now.get(name) != listing["modified"].get(name):
                raise self._not_confirmed(name, outcome)

    @resolve_job
    def list_projects(self):
        """Return the projects in DRS's current project folder (read only).

        {"folder", "names", "open", "open_saved", "created"}: ``open`` is
        the open project's name ("" with none); ``open_saved`` says it is
        listed and not a never-saved untitled project; ``created`` maps a
        name to its creationDate ({} when DRS does not give them, and then
        Delete and Open refuse).
        """
        manager = self._pm()
        folder = self._folder_now(manager)
        names = self._names_now(manager)
        if names is None:
            raise AdapterError("DRS did not give its list of projects.")
        created = self._created_now(manager) or {}
        project = manager.GetCurrentProject()
        title = (project.GetName() or "") if project else ""
        untitled = bool(UNTITLED_PROJECT.fullmatch(title))
        # 0.4.16: compared again before Delete and Open.
        self._listing = {
            "library": self._library_now(manager), "open": title,
            "modified": self._created_now(manager, "lastModifiedDate") or {}}
        return {"folder": folder, "names": names, "open": title,
                "open_saved": bool(title) and title in names and
                not untitled,
                "created": {n: d for n, d in created.items() if n in names}}

    @resolve_job
    def open_project(self, name, folder, created=None):
        """Save the open project, then open the listed project ``name``.

        Refused during a render or the app's photo export, when DRS's
        project folder is no longer ``folder``, for a name not listed
        there, and (0.4.12) when that name's creationDate is not the one
        listed in ``created`` ({name: date}). The open project is saved as
        for New project (a never-saved one with work refuses). Returns the
        name.
        """
        manager = self._pm()
        self._refuse_during_album()
        current = manager.GetCurrentProject()
        if current and current.IsRenderingInProgress():
            raise AdapterError("DaVinci Resolve is rendering. Companion does "
                               "not open another project while it renders; "
                               "nothing was changed.")
        if self._folder_now(manager) != folder:
            raise AdapterError("DRS's project folder changed since the list "
                               "was shown; nothing was opened. Open Projects "
                               "again.")
        listed = self._names_now(manager) or []
        if name not in listed:
            raise AdapterError("The project %s is not in DRS's project folder "
                               "any more; nothing was opened." % name)
        self._same_projects(manager, [name], created, "nothing was opened")
        title = current.GetName() if current else None
        self._same_since_listing(manager, [name], title,
                                 "nothing was opened")
        if title == name and not UNTITLED_PROJECT.fullmatch(name):
            self._say("The project %s is already open." % name)
            return name
        self._save_open_project(manager, "no other project was opened",
                                listed)
        opened = manager.LoadProject(name)
        self._clips = {}
        shown = None
        for attempt in range(6 if opened else 0):
            shown = manager.GetCurrentProject()
            if shown and shown.GetName() == name:
                break
            shown = None
            if attempt < 5:
                self._sleep(1)
        if shown is None:
            raise AdapterError("Resolve did not open the project %s." % name)
        self._say("Opened the project %s." % name, "good")
        return name

    @resolve_job
    def delete_projects(self, names, folder, forget=None, created=None):
        """Delete the listed projects ``names``; DRS keeps no copy.

        Exactly these names, compared exactly, re-checked against DRS's
        current folder, which must still be ``folder``; (0.4.12) each name
        still listed must still have the creationDate listed in
        ``created`` ({name: date}), or nothing at all is done. Nothing is
        done while DRS renders or the app's photo export runs. The open
        project is saved and closed only when its name is ticked and DRS
        refuses to delete that name while it is open (a failed save keeps
        it), and never when it has the name DRS gives never-saved projects.
        ``forget`` maps a name to the ids of Companion's notes recorded
        for it in this folder; those of deleted names are dropped from the
        projects this app made, and so is the id of the open project when
        it was closed and deleted. Returns {"deleted", "missing", "failed":
        [(name, why)], "closed", "closed_name", "forgotten_ids"}.
        """
        if not isinstance(names, list) or not names or \
                not all(type(n) is str for n in names) or \
                len(set(names)) != len(names):
            raise AdapterError("No projects were named; nothing was deleted.")
        manager = self._pm()
        project = manager.GetCurrentProject()
        if project and project.IsRenderingInProgress():
            raise AdapterError("DaVinci Resolve is rendering. Companion "
                               "deletes no project while it renders; nothing "
                               "was deleted.")
        self._refuse_during_album()
        if self._folder_now(manager) != folder:
            raise AdapterError("DRS's project folder changed since the list "
                               "was shown; nothing was deleted. Open Projects "
                               "again.")
        listed = self._names_now(manager)
        if listed is None:
            raise AdapterError("DRS did not give its list of projects; "
                               "nothing was deleted.")
        targets = [n for n in names if n in listed]
        self._same_projects(manager, targets, created, "nothing was deleted")
        title = project.GetName() if project else None
        self._same_since_listing(manager, targets, title,
                                 "nothing was deleted")
        result = {"deleted": [], "missing": [n for n in names
                                             if n not in listed],
                  "failed": [], "closed": False, "closed_name": None,
                  "forgotten_ids": []}
        if isinstance(title, str) and title in targets:
            targets.remove(title)
            if UNTITLED_PROJECT.fullmatch(title):
                # Never asked of DRS: its blank project has this name too.
                result["failed"].append((title, (
                    "DRS's blank %s is open; open another project in DRS "
                    "first, then delete the saved one of that name."
                    % title)))
            else:
                self._delete_open_name(manager, project, title, listed,
                                       result)
        for name in targets:
            if self._delete_listed_project(manager, name) == "deleted":
                result["deleted"].append(name)
            else:
                result["failed"].append((name, "DRS did not delete %s."
                                         % name))
        keep = None
        if project and not result["closed"]:
            # Still open, so not deleted: its notes stay even when its
            # name record matches a deleted project of the same name.
            try:
                keep = str(project.GetUniqueId() or "") or None
            except Exception:  # noqa: BLE001 - unknown: nothing kept back
                keep = None
        # A closed and deleted open project is forgotten only through a
        # matching record in ``forget`` (folder, name and date), like any
        # other: its own id alone is not enough (audit, 0.4.12).
        result["forgotten_ids"] = self._forget_projects(
            result["deleted"], forget or {}, keep)
        for name in result["deleted"]:
            self._say("Deleted the project %s from DRS." % name, "good")
        for _, why in result["failed"]:
            self._say(why, "warning")
        return result

    def _delete_open_name(self, manager, project, title, listed, result):
        """Delete the listed project that has the open project's name.

        DRS is asked first: a same-named project in this folder while the
        open one came from another folder is deleted and the open one is
        left open. Only when DRS refuses (as it does for the open project),
        the name is still listed and the same project is still open, the
        open project is saved (for a DRS without Live Save), closed and
        deleted, with one retry. Fills ``result`` in place.
        """
        first = self._delete_listed_project(manager, title)
        if first == "deleted":
            result["deleted"].append(title)
            return
        listed_now = self._names_now(manager)
        try:
            still_open = manager.GetCurrentProject()
            same = still_open is not None and \
                still_open.GetUniqueId() == project.GetUniqueId()
        except Exception:  # noqa: BLE001 - unknown: nothing is closed
            same = False
        if first != "refused" or listed_now is None or \
                title not in listed_now or not same:
            result["failed"].append((title, "DRS did not delete %s." % title))
            return
        try:
            self._save_open_project(manager, "it was not closed or deleted",
                                    listed)
        except AdapterError as error:
            result["failed"].append((title, str(error)))
            return
        if not self._close_for_delete(manager, project):
            result["failed"].append((title, (
                "%s could not be closed, so it was not deleted." % title)))
            return
        result["closed"] = True
        result["closed_name"] = title
        if self._delete_listed_project(manager, title, retry=True) == \
                "deleted":
            result["deleted"].insert(0, title)
        else:
            result["failed"].append((title, "DRS did not delete %s." % title))

    def _close_for_delete(self, manager, project):
        """Close the open project so it can be deleted; True if it closed.

        The only CloseProject call. It counts only when DRS then shows no
        project or another one (DRS opens a blank untitled project). The
        app's links to the closed project are dropped.
        """
        try:
            uid, title = project.GetUniqueId(), project.GetName()
        except Exception:  # noqa: BLE001 - unknown id: cannot be checked
            uid = title = None
        if not uid or not manager.CloseProject(project):
            return False
        now = manager.GetCurrentProject()
        if now and now.GetUniqueId() == uid:
            return False
        # Safe only because every render refuses a delete before this.
        self._clips = {}
        self._own_timelines.clear()
        self._switch_back.clear()
        self._switch_tries.clear()
        self._still_theirs.clear()
        self._say("Closed the project %s so it can be deleted." % title)
        return True

    def _delete_listed_project(self, manager, name, retry=False):
        """Delete one listed project; return "deleted", "refused", "unclear".

        "deleted" only when DRS no longer lists it; "refused" when DRS
        answered no; "unclear" when it said yes but still lists it (or the
        list could not be read). The only DeleteProject call. ``retry``:
        right after a close, one more try a second later if DRS refused.
        """
        for attempt in range(2 if retry else 1):
            if attempt:
                self._sleep(1)
            answer = manager.DeleteProject(name)
            listed = self._names_now(manager)
            if answer and listed is not None and name not in listed:
                return "deleted"
            if answer:
                return "unclear"
        return "refused"

    def _forget_projects(self, deleted, forget, keep=None):
        """Drop the notes' ids recorded for ``deleted`` names; return them.

        ``keep`` (the id of a project still open) is never dropped.
        """
        gone = []
        for name in deleted:
            for uid in forget.get(name) or ():
                if isinstance(uid, str) and uid and uid not in gone and \
                        uid != keep:
                    gone.append(uid)
        if any(uid in self._own_projects for uid in gone):
            self._own_projects.difference_update(gone)
            problem = _write_ids(self._own_projects_file, self._own_projects)
            if problem:
                self._say("Companion could not update its list of projects "
                          "it made (%s)." % problem, "warning")
        return gone

    def own_project_ids(self):
        """Return the ids of the projects this app made (any thread)."""
        return frozenset(self._own_projects)

    @resolve_job
    def close_resolve(self, before_quit=None):
        """Save the open project, then ask DRS to quit.

        Refused when not connected, while DRS renders (or the app's photo
        export is not judged over), and for a never-saved project with work
        in it. The link is dropped before Quit, so nothing in the adapter
        is written after it; a Quit that raises counts as closing.

        0.4.7: every DRS object Companion holds is let go before Quit (DRS
        has crashed in its script link while quitting); ``before_quit`` (no
        DRS call) lets go of those held outside the adapter.
        """
        if self._resolve is None:
            raise AdapterError("DRS is not connected, so Companion cannot "
                               "close it.")
        manager = self._pm()
        project = manager.GetCurrentProject()
        album = self._album_running is not None and \
            not self._album_lock_over()
        if album or (project and project.IsRenderingInProgress()):
            raise AdapterError("DaVinci Resolve is rendering. Companion does "
                               "not close it while it renders; nothing was "
                               "changed.")
        self._save_open_project(manager, "DRS was not closed")
        resolve, self._resolve = self._resolve, None
        manager = project = None
        self._clips = {}
        # Photo render jobs keep the person's timeline (ids stay).
        self._switch_back.clear()
        if before_quit is not None:
            before_quit()
        self._say("Closing DaVinci Resolve.")
        ended = False
        try:
            answer = resolve.Quit()
        except Exception:  # noqa: BLE001 - the link ends as DRS closes
            answer, ended = None, True
        resolve = None
        if ended:
            self._say("The link to DRS ended as it closed.")
        if answer is False:
            raise AdapterError("DRS did not agree to close. Press Refresh to "
                               "connect again.")
        return Status(False, resolve_running=None, steps=SCRIPTING_STEPS,
                      message="Companion closed DaVinci Resolve.",
                      closed=True)

    def resolve_process_running(self):
        """Return whether the DRS program runs (no DRS call; any thread)."""
        return self._process_check()

    @staticmethod
    def _project_is_empty(project):
        """Return True only if the project plainly holds nothing.

        No timelines, no clips or bins in the Media Pool's root, no photo
        albums, no render jobs. Any read that errors or is not a plain
        answer counts as not empty, so work is never left unsaved. Changed
        project settings are not looked at: no call shows them reliably.
        """
        def is_zero(value):
            return type(value) is int and value == 0

        def is_empty_list(value):
            return isinstance(value, list) and not value
        try:
            root = project.GetMediaPool().GetRootFolder()
            return bool(root) and is_zero(project.GetTimelineCount()) and \
                is_empty_list(root.GetClipList()) and \
                is_empty_list(root.GetSubFolderList()) and \
                is_zero(project.GetPhotoAlbumCount()) and \
                is_empty_list(project.GetRenderJobList())
        except Exception:  # noqa: BLE001 (any doubt means not empty)
            return False

    @resolve_job
    def import_folder(self, folder):
        """Import the video and photo files in ``folder``.

        Returns an ImportResult: how many came in and the photo items, which
        the Photos tab turns into its album without importing again. A
        folder with no media of its own is looked into (a few levels, with
        a cap on the files: over it, nothing is imported).
        """
        if not folder or not os.path.isdir(folder):
            raise AdapterError("The folder %s cannot be found." % folder)
        wanted = files.media_files(folder)
        if not wanted:
            wanted, over = files.nested_media_files(folder)
            if over:
                raise AdapterError(
                    "More than %d media files are in the folders inside %s; "
                    "nothing was imported. Pick the folder that holds the "
                    "clips." % (files.NESTED_MAX_FILES, folder))
            if wanted:
                self._say("%s has no media of its own; found %s in the "
                          "folders inside it." % (
                              folder, count(len(wanted), "file")))
        if not wanted:
            self._say("There are no video or photo files in %s." % folder,
                      "warning")
            return ImportResult()
        pool = self._project().GetMediaPool()
        # A plain list of paths: Resolve 21.2.0.6 returned nothing for the
        # README's [{"FilePath": p}] form.
        made = pool.ImportMedia(list(wanted)) or []
        missing = len(wanted) - len(made)
        if missing > 0:
            self._say("%d file%s could not be imported." % (
                missing, "" if missing == 1 else "s"), "warning")
        if made:
            self._say("Imported %d file%s from %s." % (
                len(made), "" if len(made) == 1 else "s", folder), "good")
        self._clips = {}
        photos = tuple(item for item in made if self._is_photo_item(item))
        return ImportResult(len(made), photos)

    @staticmethod
    def _is_photo_item(item):
        """True for a Media Pool still photo (its Type, or its file name)."""
        try:
            if str(item.GetClipProperty("Type") or "") == PHOTO_TYPE:
                return True
            return photo_logic.is_photo_file(item.GetClipProperty("File Path"))
        except Exception:  # noqa: BLE001 (a read fault: the name decides)
            return photo_logic.is_photo_file(item.GetName())

    @resolve_job
    def list_clips(self):
        """Return the facts of the video clips in the current bin."""
        videos = [f for f in self._read_bin() if f.is_video]
        self._say("%d video clip%s in this bin." % (
            len(videos), "" if len(videos) == 1 else "s"))
        return videos

    @resolve_job
    def read_marks(self, uids):
        """Return {clip id: ClipMarks} read from Resolve."""
        found = {}
        for uid in uids:
            item = self._clip(uid)[0]
            found[uid] = planning.ClipMarks.from_api(item.GetMarkers(),
                                                     item.GetMarkInOut())
        return found

    @resolve_job
    def render_presets(self):
        """Return the render preset names."""
        return list(self._project().GetRenderPresetList() or [])

    # ----- transitions -------------------------------------

    @resolve_job
    def installed_transitions(self, roots):
        """Find the transitions installed in Resolve's template folders."""
        result = discover_installed(roots)
        for message in result.messages:
            self._say(message)
        self.installed = result.transitions
        self._say("Found %d installed transition%s." % (
            len(result.transitions),
            "" if len(result.transitions) == 1 else "s"))
        return list(result.transitions)

    def available_transitions(self):
        """Return every transition that can still be chosen."""
        return self.registry.available(all_transitions(self.installed))

    def working_name(self, ref):
        """Return the name Resolve accepted for ``ref``, if known."""
        return self._names.get(ref)

    def _ticked(self, settings):
        refs = []
        for name in list(settings.ticked_builtins) + \
                list(settings.ticked_extra):
            ref = find_transition(name, self.installed)
            if ref is not None and ref not in refs:
                refs.append(ref)
        return self.registry.available(refs)

    def _add_transition(self, timeline, item, join, index):
        ref = join.transition
        names = [self._names[ref]] if ref in self._names else \
            list(ref.type_names())
        reason = "Resolve did not add it"
        for name in names:
            made = item.AddTransition({"type": name,
                                       "category": ref.category,
                                       "position": "end",
                                       "alignment": "center",
                                       "duration": join.frames})
            if made is None:
                continue
            self._track_added([made])
            props = made.GetProperties() or {}
            if transition_worked(name, made, props):
                self._names[ref] = name
                back = props.get("TransitionDuration")
                if back != join.frames:
                    # The type worked, but the cut list was not
                    # built exactly: the step fails, no render follows.
                    self._say("Transition %d reads back as %s frames, not "
                              "%d." % (index + 1, back, join.frames),
                              "warning")
                    return "wrong length"
                self._say("Transition %d: %s, %d frames." % (
                    index + 1, ref.name, join.frames))
                return "ok"
            reason = "it came back as %s" % (
                props.get("TransitionType") or "nothing")
            if not self._remove_own_items(timeline, [made]):
                self._say("The wrong transition %d could not be removed from "
                          "the new timeline." % (index + 1), "warning")
        self.registry.mark_not_working(ref, reason)
        self._say("%s does not work in Resolve (%s); it can no longer be "
                  "chosen." % (ref.name, reason), "warning")
        return "not working"

    # ----- planning and pictures ------------------------

    def limits_for(self, cut_list, settings):
        """Return the limits for a cut list; the first cut sets the rate."""
        rate = cut_list.cuts[0].fps if cut_list.cuts else None
        return Limits(settings.max_total_seconds, settings.handle_frames,
                      settings.transition_min, settings.transition_max, rate)

    def _read_motion(self, facts, ffmpeg, popen=None):
        """Measure each clip's motion, keeping ``plan_progress`` up to date.

        ``plan_progress`` is {"percent", "detail"} while ffmpeg reads (the
        clips still to read weighted by their length), else None; the
        screens read it. A video read before and unchanged is taken from
        the motion memory; a new reading is kept there only once it has
        finished well (never a stopped, failed or timed-out one), and the
        file is saved after each clip so a Stop or Close keeps those done.
        """
        popen = popen or self._motion_popen
        options = {"popen": popen} if popen else {}
        memory = self._memory()
        motion, todo = {}, []
        for item in facts:
            kept = memory.lookup(item.file_path) \
                if memory is not None and item.file_path else None
            if kept:
                motion[item.uid] = kept
            else:
                todo.append(item)
        if motion:
            self._say("Remembered all %d videos; nothing to read." %
                      len(facts) if not todo else
                      "Remembered %d of %d videos; reading the rest." % (
                          len(motion), len(facts)))
        lengths = [_clip_seconds(f) for f in todo]
        total = sum(lengths)
        start = self._clock()
        done = 0.0
        problem = ""
        try:
            for index, (item, length) in enumerate(zip(todo, lengths)):
                def seen(seconds, index=index, done=done, length=length):
                    part = min(max(0.0, seconds), length)
                    self.plan_progress = _plan_progress(
                        index, len(todo), (done + part) / total
                        if total else 0.0, self._clock() - start)
                seen(0.0)
                self._plan_stopped()
                # The file's size and time before the reading: a file that
                # changes meanwhile (still being copied) is not remembered.
                before = memory.facts(item.file_path) \
                    if memory is not None and item.file_path else None
                found = measure_motion(item.file_path, ffmpeg,
                                       duration=length or None,
                                       progress=seen,
                                       stop=_EitherSet(self._plan_stop,
                                                       self._plan_cancel),
                                       **options)
                self._plan_stopped()
                done += length
                if found.samples:
                    motion[item.uid] = found.samples
                    if before is not None and \
                            memory.add(item.file_path, found.samples,
                                       before):
                        problem = memory.save() or problem
                else:
                    self._say(found.message, "warning")
        finally:
            self.plan_progress = None
            if memory is not None:
                problem = memory.save() or problem  # the "used" dates
        if problem:
            self._say("Companion could not keep what it read from the "
                      "videos (%s); the next Plan cuts reads them again."
                      % problem, "warning")
        return motion

    def _memory(self):
        """Return the motion memory, trimmed once per Plan cuts, or None."""
        if not self._motion_memory_file:
            return None
        if self._motion_memory is None:
            self._motion_memory = MotionMemory(
                self._motion_memory_file, stat=self._file_stat,
                drive_state=self._drive_state)
        self._motion_memory.prune()
        return self._motion_memory

    def stop_planning(self):
        """Stop Plan cuts' video reading for good (no DRS call; any thread).

        Used by Close Companion: the running ffmpeg is ended, no other clip
        is read and the planning ends with no plan.
        """
        self._plan_stop.set()

    def _plan_stopped(self):
        if self._plan_stop.is_set():
            raise AdapterError("Plan cuts was stopped as Companion closed; "
                               "no cuts were planned.")
        cancel = self._plan_cancel
        if cancel is not None and cancel.is_set():
            raise AdapterError(PLAN_STOPPED_TEXT)

    @resolve_job
    def plan_cuts(self, mode, uids, settings, ffmpeg=None, popen=None,
                  cancel=None):
        """Plan cuts ("automatic" or "marked") for the ticked clips.

        ``cancel`` is this run's own stop event (the Stop button): once set,
        the video reading ends and no plan is made. A Stop pressed before
        the job starts still stops it.
        """
        self._plan_cancel = cancel
        try:
            self._plan_stopped()
            plan = self._plan_cuts(mode, uids, settings, ffmpeg, popen)
            self._plan_stopped()
            return plan
        finally:
            self._plan_cancel = None

    def _plan_cuts(self, mode, uids, settings, ffmpeg, popen):
        facts = [self._clip(uid)[1] for uid in uids]
        if not facts:
            raise AdapterError("Select at least one clip first.")
        self._say("Picked %s." % " and ".join(f.name for f in facts))
        if mode == "marked":
            result = planning.plan_marked(facts, self.read_marks(uids))
        else:
            motion = None
            if ffmpeg:
                motion = self._read_motion(facts, ffmpeg, popen)
            result = planning.plan_automatic(
                facts, settings.auto_cuts, settings.max_total_seconds,
                settings.handle_frames, motion)
        for message in result.messages:
            self._say(message.text, message.level)
        cut_list = CutList(result.cuts)
        limits = self.limits_for(cut_list, settings)
        cut_list.joins = assign_starting(
            max(0, len(cut_list.cuts) - 1), self._ticked(settings),
            settings.transition_min, settings.transition_max,
            gap_spare_timeline_frames(cut_list, limits.timeline_fps))
        frames = sum(c.length for c in cut_list.cuts)
        self._say("%d cuts planned, %s frames (%s s)." % (
            len(cut_list.cuts), "{:,}".format(frames),
            timecode.seconds_text(cut_list.total_seconds())))
        return Plan(cut_list, limits)

    @resolve_job
    def cut_pictures(self, cut_list, size=CUT_PICTURE_SIZE):
        """Fill each cut's picture from Resolve; blanks are logged once."""
        missing = 0
        cut_list.locked = True  # no edits while pictures arrive
        try:
            for index, cut in enumerate(list(cut_list.cuts)):
                item = self._clip(cut.clip_uid)[0]
                result = item.ExportFrame(cut.start, {
                    "outputType": "encodedString",
                    "encodedImageFormat": "png",
                    "maxDimension": size}) or {}
                data = result.get("data") if result.get("success") else None
                cut_list.set_picture(index, data or None)
                missing += 0 if data else 1
        finally:
            cut_list.locked = False
        if missing:
            self._say("Resolve could not give a picture for %d cut%s; %s "
                      "blank." % (missing, "" if missing == 1 else "s",
                                  "it stays" if missing == 1 else
                                  "they stay"), "warning")

    def clip_pictures_now(self, uids, seconds=CLIP_PICTURE_SECONDS,
                          size=CLIP_PICTURE_SIZE):
        """Ask DRS for small pictures of clips, for the worker's idle check.

        Not a Resolve job (like ``peek``): worker thread only, never
        counted as busy and raises nothing. Every request is logged (clip,
        frame, size, answer, seconds); the first empty answer ends the turn
        (the controller then asks no more until Refresh). Each clip of the
        last clip listing is pictured at its middle frame until
        ``seconds`` have passed; returns {clip id: base64 PNG, or None
        when DRS gave none; the turn ends there}. A clip not in the listing
        is skipped. Nothing is asked while DRS renders (Companion's render
        or the person's own) or when that cannot be read. A clip whose
        picture is empty or whose call fails is marked as having none and
        the turn ends there; if DRS no longer answers, nothing is marked
        (the next quiet check finds the lost link).
        """
        self._check_thread()
        found = {}
        if self._resolve is None:
            return found
        try:
            project = self._resolve.GetProjectManager().GetCurrentProject()
            if project is None or project.IsRenderingInProgress():
                return found
        except Exception:  # noqa: BLE001 - unknown: ask nothing now
            return found
        deadline = self._clock() + seconds
        options = {"outputType": "encodedString",
                   "encodedImageFormat": "png", "maxDimension": int(size)}
        for uid in uids:
            if self._clock() > deadline:
                break
            known = self._clips.get(uid)
            if known is None:
                continue
            item, facts = known
            name = str(getattr(facts, "name", "") or uid)
            frames = int(getattr(facts, "frames", 0) or 0)
            middle = max(0, min(frames // 2, frames - 1))
            asked = self._clock()
            try:
                result = item.ExportFrame(middle, dict(options)) or {}
                data = result.get("data") if result.get("success") \
                    else None
                why = "" if data else str(result.get("error") or "no data")
            except Exception as error:  # noqa: BLE001 - never raises
                data, why = None, "the call failed (%s)" % error
                if not self._still_answering():
                    break  # DRS is gone: nothing marked, the next quiet
                    # check finds the lost link
            seconds = self._clock() - asked
            if data:
                self._say("Clip picture: %s, frame %d, asked at %d px: got "
                          "%d KB in %.1f s." % (
                              name, middle, int(size), len(data) // 1024,
                              seconds))
                found[uid] = data
                continue
            self._say("Clip picture: %s, frame %d, asked at %d px: DRS gave "
                      "no picture (%s) after %.1f s. No more clip pictures "
                      "are asked until you press Refresh." % (
                          name, middle, int(size), why, seconds), "warning")
            found[uid] = None  # this clip stays blank, and the turn ends
            break
        return found

    # ----- building and rendering --------------------

    def _check_render_ready(self, project, options):
        if not options.preset:
            raise AdapterError("Choose a render preset first.")
        presets = project.GetRenderPresetList() or []
        if presets and all(p in ALBUM_RENDER_PRESETS for p in presets):
            return  # a photo album is in force; _render checks once cleared
        if options.preset not in presets:
            raise AdapterError("The render preset %s is not in Resolve; "
                               "choose another." % options.preset)
        folder = paths.ensure_folder(options.output_folder or "")
        if not folder.ok:
            raise AdapterError(folder.message)
        if project.IsRenderingInProgress():
            raise AdapterError("Resolve is already rendering; wait for it to "
                               "finish, then build again.")

    @resolve_job
    def render_timeline(self, name, options):
        """Render the app's own new timeline ``name`` (after finishing).

        Goes through the same guarded render as a build (the photo album
        crash guard, the preset re-load and the never-replace check).
        Returns the job id; raises AdapterError saying why nothing rendered.
        """
        project = self._project()
        self._check_render_ready(project, options)
        timeline = None
        for index in range(1, (project.GetTimelineCount() or 0) + 1):
            found = project.GetTimelineByIndex(index)
            if found and found.GetName() == name:
                timeline = found
                break
        if timeline is None:
            raise AdapterError("The timeline %s was not found; nothing was "
                               "rendered." % name)
        report = BuildReport(name, required=("render",))
        job = self._render(project, timeline, name, options, report)
        if job is None:
            reason = report.steps[-1].detail if report.steps else "unknown"
            raise AdapterError("Nothing was rendered: %s." % reason)
        return job

    @resolve_job
    def build(self, cut_list, options):
        """Build exactly ``cut_list`` on a new timeline; render if asked.

        The list is locked for the whole build, so nothing can change it
        between the checks, the placing and the read-back.
        """
        cut_list.locked = True
        try:
            return self._build(cut_list, options)
        finally:
            cut_list.locked = False

    def _build(self, cut_list, options):
        project = self._project()
        if not cut_list.cuts:
            raise AdapterError("Plan cuts first.")
        if options.project_id and \
                str(project.GetUniqueId() or "") != options.project_id:
            # Seen on a test PC (2026-12-04): with DRS's project list open,
            # DRS held its blank untitled project, not the planned one.
            raise AdapterError(
                "The project open in DRS is not the one these cuts were "
                "planned in (DRS may be showing its project list), so "
                "nothing was built. Open that project in DRS, then build "
                "again; your picks and cuts are kept.")
        first = self._clip(cut_list.cuts[0].clip_uid)[1]
        limits = replace(options.limits, timeline_fps=first.fps)
        found = problems(cut_list, limits, set(self.available_transitions()))
        if found:
            raise AdapterError("Nothing was built: " + found[0].text)
        if options.render:
            self._check_render_ready(project, options)
        self._need_edit_page(project)
        self._match_project_rate(project, first)
        timeline, name = self._new_timeline(project, "drone")
        report = BuildReport(name, required=BUILD_STEPS)
        try:
            self._build_steps(project, timeline, cut_list, first, options,
                              report)
        except Exception as error:
            self._say("The new timeline %s is incomplete (%s). Nothing was "
                      "rendered." % (name, error), "warning")
            raise
        result = BuildResult(name, report)
        message = report.incomplete_message()
        if message:
            self._say(message, "warning")
        else:
            self._say("Built %s." % name, "good")
        if options.render and report.render_allowed():
            result.job_id = self._render(project, timeline, name, options,
                                         report)
        return result

    def _match_project_rate(self, project, facts):
        """Make sure a new timeline can take the first clip's frame rate.

        Seen in Resolve 21.2.0.6: a timeline refuses a fractional rate
        (59.94) but takes the project's rate when it is made, and the
        project rate can only be set to a fractional rate while the project
        has no timelines. So only a project this app made in this session,
        with no timelines yet, ever has its rate set, and only that one
        setting. Runs after every check that can refuse the build and before
        any timeline is made; raises with nothing made otherwise.
        """
        wanted = facts.fps
        if not wanted:
            return
        current = timecode.parse_fps(project.GetSetting("timelineFrameRate"))
        if current is not None and abs(current - wanted) <= RATE_TOLERANCE:
            return
        text = clip_fps_text(wanted)
        if project.GetUniqueId() in self._own_projects and \
                (project.GetTimelineCount() or 0) == 0:
            project.SetSetting("timelineFrameRate", text)
            back = timecode.parse_fps(
                project.GetSetting("timelineFrameRate"))
            if back is not None and abs(back - wanted) <= RATE_TOLERANCE:
                self._say("Set the new project's frame rate to %s fps to "
                          "match %s." % (text, facts.name))
                return
        if abs(wanted - round(wanted)) < 1e-6:
            return  # a whole rate is set on the timeline itself
        raise AdapterError(
            "Nothing was made: %s is %s fps, and this project's timelines "
            "cannot be set to that rate. Make a new project in the app, "
            "bring the clips in, then build again." % (facts.name, text))

    def _build_steps(self, project, timeline, cut_list, first, options,
                     report):
        if not self._make_current(project, timeline):
            report.add("clips", False, "%s could not be made the current "
                       "timeline, so nothing was added" % report.timeline_name)
            return
        ok, detail = self._set_format(timeline, first)
        report.add("format", ok, detail)
        self._say(detail, "info" if ok else "warning")
        if not ok:
            return
        video = self._place_cuts(project, timeline, cut_list, report)
        if video is None:
            return
        self._place_transitions(timeline, video, cut_list, report)
        self._apply_lut(project, video, options.lut, report)

    def _place_cuts(self, project, timeline, cut_list, report):
        infos = []
        for cut in cut_list.cuts:
            start, end = append_range(cut)
            infos.append({"mediaPoolItem": self._clip(cut.clip_uid)[0],
                          "startFrame": start, "endFrame": end})
        before = self._item_ids(timeline)
        items = project.GetMediaPool().AppendToTimeline(infos) or []
        self._track_appended(timeline, items, before)
        video = [i for i in items if i.GetType() == "video"]
        if len(video) != len(cut_list.cuts):
            report.add("clips", False, "Resolve placed %d of %d cuts"
                       % (len(video), len(cut_list.cuts)))
            return None
        on_track = timeline.GetItemListInTrack("video", 1) or []
        if len(on_track) != len(cut_list.cuts):
            report.add("clips", False, "the new timeline holds %d clips, not "
                       "%d" % (len(on_track), len(cut_list.cuts)))
            return None
        # Read back with GetLeftOffset and GetDuration (timeline frames):
        # in Resolve 21.2.0.6 GetSourceStartFrame read one low for some
        # starts at 59.94 and GetSourceEndFrame was unreliable. The
        # timeline has the first cut's rate.
        timeline_fps = cut_list.cuts[0].fps
        for index, (cut, item) in enumerate(zip(cut_list.cuts, video)):
            same = abs(cut.fps - timeline_fps) <= RATE_TOLERANCE
            if same:
                want_left, want_length, slack = cut.start, cut.length, 0
            else:
                want_left = timeline_frames_in(cut.start, cut.fps,
                                               timeline_fps)
                want_length = timeline_frames_in(cut.length, cut.fps,
                                                 timeline_fps)
                slack = 1
            left = item.GetLeftOffset()
            length = item.GetDuration()
            if not _within(left, want_left, slack) or \
                    not _within(length, want_length, slack):
                report.add("clips", False, "cut %d reads back as starting "
                           "%s frames in and %s frames long, not %d and %d"
                           % (index + 1, left, length, want_left,
                              want_length))
                return None
            self._say("Cut %d: %s frames %d to %d." % (
                index + 1, cut.clip_name, cut.start, cut.end - 1))
        report.add("clips", True, "%d clips placed" % len(video))
        return video

    def _place_transitions(self, timeline, video, cut_list, report):
        failed = []
        added = 0
        for index, join in enumerate(cut_list.joins):
            if join.transition is None:
                continue
            if not self.registry.is_working(join.transition):
                failed.append(join.transition.name)
                continue
            outcome = self._add_transition(timeline, video[index], join,
                                           index)
            if outcome == "ok":
                added += 1
            elif outcome == "wrong length":
                failed.append("%s (length)" % join.transition.name)
            else:
                failed.append(join.transition.name)
        if failed:
            report.add("transitions", False, "transitions that did not work "
                       "as asked: %s" % ", ".join(sorted(set(failed))))
        else:
            report.add("transitions", True, "%d transitions added" % added)

    def _apply_lut(self, project, video, lut, report):
        if lut is None:  # optional: none chosen means none applied
            report.add("lut", True, "no color file (LUT) was applied")
            self._say("No color file (LUT) is chosen, so no color file was "
                      "applied.")
            return
        if not project.RefreshLUTList():
            report.add("lut", False, "Resolve did not refresh its LUT list")
            return
        for index, item in enumerate(video):
            graph = item.GetNodeGraph()
            if not graph:
                report.add("lut", False, "clip %d has no color nodes"
                           % (index + 1))
                return
            if not (graph.SetLUT(1, lut.relative) or
                    graph.SetLUT(1, lut.absolute)):
                report.add("lut", False, "Resolve did not set %s on clip %d"
                           % (lut.relative, index + 1))
                return
            back = graph.GetLUT(1)
            if not lut_readback_matches(lut, back):
                report.add("lut", False, "clip %d reads back LUT %r, not %s"
                           % (index + 1, back, lut.relative))
                return
        report.add("lut", True, "color file checked on all clips")
        self._say("Color file %s checked on all %d clips." % (
            lut.relative, len(video)), "good")

    def _render(self, project, timeline, name, options, report):
        def fail(reason):
            report.add("render", False, reason)
            self._say("Nothing was rendered: %s." % reason, "warning")
            return None

        if project.IsRenderingInProgress():
            return fail("Resolve is already rendering")
        if not self._make_current(project, timeline):
            return fail("the new timeline is no longer the current one")
        try:  # the crash guard: no photo album may be in force
            self._leave_album(project, timeline)
        except AdapterError as error:
            return fail(str(error).rstrip("."))
        presets = project.GetRenderPresetList() or []
        if options.preset not in presets:
            return fail("the render preset %s is not in Resolve"
                        % options.preset)
        # Seen in 21.2.0.6: loading the preset that is already selected
        # re-applies nothing, so the render took the timeline's size. Load
        # another preset first, then the chosen one, so it is applied; when
        # that cannot be done the render does not start.
        others = [p for p in presets if p != options.preset]
        other = "H.264 Master" if "H.264 Master" in others else \
            (others[0] if others else None)
        if other is None:
            return fail("there is no other render preset to load before %s, "
                        "so it may not be applied and the render could take "
                        "the timeline's size" % options.preset)
        if not project.LoadRenderPreset(other):
            return fail("the render preset %s did not load before %s, so %s "
                        "may not be applied and the render could take the "
                        "timeline's size" % (other, options.preset,
                                             options.preset))
        if not project.LoadRenderPreset(options.preset):
            return fail("the render preset %s did not load" % options.preset)
        folder = paths.ensure_folder(options.output_folder or "")
        if not folder.ok:
            return fail(folder.message)
        # No "ReplaceExistingFilesInPlace": Resolve 21.2.0.6 refuses it for
        # mp4/mov. "UseUniqueFilenames" did not stop a replace there, so the
        # job's own file name is checked before it starts (_add_new_job).
        try:
            job, output, _ = self._add_new_job(
                project, options.output_folder, name,
                {"SelectAllFrames": True, "UseUniqueFilenames": True})
        except AdapterError as error:
            return fail(str(error).rstrip("."))
        try:
            if not project.GetRenderJobStatus(job):
                problem = "Resolve does not list the render job %s" % job
            elif not project.StartRendering([job]):
                problem = "Resolve did not start the render job %s" % job
            else:
                problem = None
        except Exception:
            self._drop_unstarted(project, job)
            raise
        if problem:
            self._drop_unstarted(project, job)
            return fail(problem)
        report.add("render", True, "render job %s started" % job)
        self._say("Render job %s started: writes %s into %s." % (
            job, output, options.output_folder), "good")
        return job

    def _add_new_job(self, project, folder, stem, settings, tried=None,
                     outputs=()):
        """Add one render job whose own file is new; return (job, file, info).

        The second never-replace guard, used by every render: after
        AddRenderJob the job is read back; when its own file already exists
        in ``folder`` (or is in ``outputs``, files this run already
        writes), the app's own job is deleted and the next name is tried,
        up to RENDER_NAME_TRIES. ``tried`` collects the names sent. Raises
        AdapterError with no job of this call left in the queue (or says
        which one could not be removed).
        """
        tried = [] if tried is None else tried
        problem = None
        for _ in range(RENDER_NAME_TRIES):
            custom = naming.unique_render_name(folder, stem,
                                               also_taken=tried)
            tried.append(custom)
            sent = dict(settings, TargetDir=folder, CustomName=custom)
            if not self._album_cleared(project):  # the crash guard, again
                raise AdapterError("Resolve shows a photo album, so no "
                                   "render setting was sent.")
            if not project.SetRenderSettings(sent):
                raise AdapterError("Resolve did not accept the output folder "
                                   "and name.")
            job = project.AddRenderJob()
            if not job:
                raise AdapterError("Resolve did not add a render job.")
            self._own_jobs.add(job)
            try:
                info, problem, retry = self._check_new_job(
                    project, job, folder, outputs)
            except Exception:
                self._drop_unstarted(project, job)
                raise
            if problem is None:
                return job, info["OutputFilename"], info
            if not self._delete_own_job(project, job):
                raise AdapterError(
                    "%s, and the render job %s could not be removed from "
                    "Resolve's render queue; remove it there before "
                    "rendering." % (problem, job))
            if not retry:
                raise AdapterError(problem + ".")
        raise AdapterError("%s; tried %d names." % (problem,
                                                    RENDER_NAME_TRIES))

    def _check_new_job(self, project, job, folder, outputs=()):
        """Return (job info, problem, worth another name) for a new job.

        The job is looked up by its id; it must write into ``folder`` and
        its file must not exist yet (Resolve replaces a file of the same
        name) nor be in ``outputs`` (casefolded file names).
        """
        found = [j for j in (project.GetRenderJobList() or [])
                 if isinstance(j, dict) and j.get("JobId") == job]
        if len(found) != 1:
            return None, "Resolve does not list the render job %s" % job, \
                False
        output = found[0].get("OutputFilename")
        target = found[0].get("TargetDir")
        if not output or not isinstance(output, str):
            return None, "Resolve does not say which file the render job " \
                "%s writes" % job, False
        if not isinstance(target, str) or _folder_key(target) != \
                _folder_key(folder):
            return None, "the render job %s would write into the folder " \
                "%s, not %s" % (job, target, folder), False
        if self._exists(os.path.join(folder, output)) or \
                output.casefold() in outputs:
            return None, "the render job %s would replace the file %s" % (
                job, output), True
        return found[0], None, False

    def _drop_unstarted(self, project, job):
        """Remove the app's own unstarted job after a failure; never raise."""
        if job is None:
            return
        try:
            if self._delete_own_job(project, job):
                return
        except Exception:  # noqa: BLE001 - the first failure is reported
            pass
        self._say("The app's own render job %s could not be removed from "
                  "Resolve's render queue; remove it there before rendering."
                  % job, "warning")

    def _delete_own_job(self, project, job, finished=False):
        """Delete a render job only if this app added it (in this run).

        ``finished``: the job has rendered (only the wording differs).
        """
        if job not in self._own_jobs:
            raise AdapterError("The app only removes render jobs it added "
                               "itself; nothing was removed.")
        removed = bool(project.DeleteRenderJob(job))
        if removed:
            self._own_jobs.discard(job)
            if finished:
                self._say("Removed Companion's finished render job %s from "
                          "DRS's render queue." % job)
            else:
                self._say("Removed the app's own render job %s before it "
                          "started." % job)
        return removed

    def _remove_finished_job(self, project, job):
        """Remove the app's own job once it reads Complete; never raise.

        Called only once the person's timeline is current again, and done
        only while DRS renders nothing and no photo album is current. A job
        that failed or was stopped stays, so the person can see it; a job
        from before a restart is not the app's own and stays too. Anything
        that goes wrong is one warning line, never an error.
        """
        try:
            if project.IsRenderingInProgress():
                self._say("DRS is still rendering, so Companion's render job "
                          "%s stays in DRS's render queue." % job)
                return False
            if project.GetCurrentPhotoAlbum() is not None:
                # A render call with an album current crashed DRS once.
                self._say("A photo album is still current in DRS, so "
                          "Companion's render job %s stays in DRS's render "
                          "queue." % job)
                return False
            status = project.GetRenderJobStatus(job)
            if not status:
                return False  # already gone from the queue: nothing to do
            if status.get("JobStatus") != "Complete":
                return False
            if self._delete_own_job(project, job, finished=True):
                return True
        except Exception as error:  # noqa: BLE001 - warn only
            _detail("remove the finished render job", error)
        self._say("Companion's finished render job %s stays in DRS's render "
                  "queue; you can remove it there." % job, "warning")
        return False

    @resolve_job
    def after_still_render(self, job):
        """Once the still photo's render ended, remove its finished job.

        Only while the person's timeline is current again (not the app's
        copy); otherwise, or on any doubt, the job stays. Never raises for
        the job itself.
        """
        theirs = self._still_theirs.pop(job, None)
        project = self._project()
        try:
            current = project.GetCurrentTimeline()
            back = theirs is not None and bool(current) and \
                current.GetUniqueId() == theirs
        except Exception as error:  # noqa: BLE001 - doubt: leave the job
            _detail("read the timeline after the still render", error)
            back = False
        if not back:
            self._say("Companion's render job %s stays in DRS's render "
                      "queue, because your timeline is not shown again; you "
                      "can remove it there." % job)
            return False
        return self._remove_finished_job(project, job)

    @resolve_job
    def render_progress(self, job_id):
        """Return how render job ``job_id`` is going."""
        try:
            status = self._project().GetRenderJobStatus(job_id) or {}
        except Exception:
            self._drop_switch_back(job_id)
            raise
        state = status.get("JobStatus") or "Unknown"
        percent = int(status.get("CompletionPercentage") or 0)
        done = state == "Complete"
        failed = state in FAILED_STATES or not status
        if done:
            text = "Render job %s is complete." % job_id
            self._say(text, "good")
        elif failed:
            text = "Render job %s stopped: %s." % (
                job_id, status.get("Error") or state)
            self._say(text, "warning")
        else:
            text = "Render job %s: %s, %d%%." % (job_id, state, percent)
            if self._render_stalled(job_id, state, percent):
                failed = True
                text = ("Render job %s has shown no change for %d minutes "
                        "(%s, %d%%). The app did not stop it; look at "
                        "Resolve's render queue." % (
                            job_id, VIDEO_STALL_SECONDS // 60, state,
                            percent))
                self._say(text, "warning")
        if job_id in self._switch_back:
            # DRS shows the copy a moment after the start, so it is put
            # right on the running reads too, and once more at the end.
            try:
                self._back_to_theirs(self._project(), job_id,
                                     ended=done or failed,
                                     running=not (done or failed))
            except Exception as error:  # noqa: BLE001 - warn only
                _detail("switch back after the photo render", error)
        return RenderProgress(state, percent, done, failed, text)

    def _drop_switch_back(self, job_id):
        """The render can no longer be followed: say the switch back ends."""
        entry = self._switch_back.pop(job_id, None)
        self._switch_tries.pop(job_id, None)
        if entry is None:
            return
        try:
            theirs = " " + entry[0].GetName()
        except Exception:  # noqa: BLE001 - DRS may not answer now
            theirs = ""
        self._say("Companion could not follow the photo render, so it will "
                  "not switch back to your timeline%s by itself. If Resolve "
                  "shows the app's copy %s, open the Edit page, then open "
                  "yours from the Media Pool." % (theirs, entry[3]),
                  "warning")

    def _render_stalled(self, job_id, state, percent):
        """Return True once a job showed no change for VIDEO_STALL_SECONDS.

        Only time between reads that returned counts, each read at most
        READ_GAP_SECONDS, so one slow answer is not taken for a stall.
        """
        now = self._clock()
        watch = self._render_watch.get(job_id)
        if watch is None or watch[0] != (state, percent):
            self._render_watch[job_id] = [(state, percent), 0.0, now]
            return False
        watch[1] += min(max(0.0, now - watch[2]),
                        photo_logic.READ_GAP_SECONDS)
        watch[2] = now
        return watch[1] >= VIDEO_STALL_SECONDS

    # ----- talking head ----------------------------------------------

    @resolve_job
    def grab_still(self):
        """Grab the current frame into Resolve's Gallery."""
        timeline = self._current_timeline(self._project())
        if not timeline.GrabStill():
            raise AdapterError("Resolve did not grab a still.")
        self._say("Grabbed a still into the Gallery.", "good")

    @resolve_job
    def photo_job(self, work, *args):
        """Run a Photos step ``work(resolve, project, *args)`` here."""
        project = self._project()
        return work(self._resolve, project, *args)

    @resolve_job
    def export_photo(self, folder, render_photo=False, preset=None):
        """Save the current frame as a new photo file; optionally render."""
        if render_photo and not preset:
            raise AdapterError("No render preset is chosen for the still "
                               "photo; choose one first. Nothing was saved.")
        project = self._project()
        timeline = self._current_timeline(project)
        if render_photo:
            # The render is made from a new copy of the timeline, refused on
            # the Deliver page; checked before anything is written.
            self._need_edit_page(project)
        made = paths.ensure_folder(folder or "")
        if not made.ok:
            raise AdapterError(made.message)
        stem = "Photo %s" % self._now().strftime("%Y-%m-%d %H%M%S")
        path = files.unique_file_path(folder, stem, ".png",
                                      exists=self._exists)
        if not project.ExportCurrentFrameAsStill(path) or \
                not self._exists(path):
            raise AdapterError("Resolve did not save the photo %s." % path)
        self._say("Saved the photo %s." % path, "good")
        result = PhotoResult(path)
        if render_photo:
            result.job_id, result.render_file = self._render_photo(
                project, timeline, folder, stem, preset)
        return result

    def _render_photo(self, project, timeline, folder, stem, preset):
        """Render the current frame from the app's own copy.

        A render range is the timeline's own In/Out marks in Resolve, so it
        is never set on the person's timeline: the app makes a new, uniquely
        named copy (clips and grades come with it), renders the frame from
        that copy, and puts the person's timeline back as the current one.
        """
        if project.IsRenderingInProgress():
            raise AdapterError("Resolve is already rendering; the photo was "
                               "saved but not rendered.")
        try:
            # Clear any photo album first (the crash guard); the preset
            # list is only true on Deliver once it is cleared.
            self._leave_album(project, timeline)
            self._open_edit_page()  # copies are refused on Deliver
        except AdapterError as error:
            raise AdapterError("The photo was saved but not rendered: %s"
                               % error) from error
        if preset not in (project.GetRenderPresetList() or []):
            raise AdapterError("The render preset %s is not in Resolve; the "
                               "photo was saved but not rendered." % preset)
        rate = timecode.parse_fps(
            (timeline.GetSettings() or {}).get("timelineFrameRate")) or 25
        frame = timecode.timecode_to_frames(timeline.GetCurrentTimecode(),
                                            rate)
        marks_before = timeline.GetMarkInOut()
        name = naming.unique_name(naming.timeline_name("photo", self._now()),
                                  self._timeline_names(project))
        twin = timeline.DuplicateTimeline(name)
        if not twin:
            raise AdapterError("Resolve did not make a copy of %s to render "
                               "the photo from; the photo was saved but not "
                               "rendered." % timeline.GetName())
        self._own_timelines.add(twin.GetUniqueId())
        self._say("The timeline %s was added, a copy of %s, to render the "
                  "photo from. Your timeline is not changed." % (
                      name, timeline.GetName()))
        job, render_file = None, ""
        try:
            job, render_file = self._photo_job(project, twin, folder, stem,
                                               preset, frame)
        finally:
            # Seen in 21.2.0.6 (2026-11-30): switching back on
            # the Deliver page, with the copy's render range set, gives the
            # person's timeline that range's Out mark. So the switch back
            # happens only from the Edit page; when Resolve will not show
            # it, the app does not switch at all and renders nothing.
            try:
                on_edit = self._try_edit_page()
                if self._is_current(project, timeline):
                    back = True
                elif on_edit:
                    back = self._make_current(project, timeline) or \
                        self._make_current(project, timeline)  # one retry
                else:
                    back = False
            except Exception:
                # Never leave the app's own unstarted job behind; only a job
                # this app just added can be removed (_delete_own_job).
                self._drop_unstarted(project, job)
                raise
            if not back:
                self._say("Resolve is showing the app's copy %s, not your "
                          "timeline %s; %sopen yours from the Media Pool."
                          % (name, timeline.GetName(),
                             "" if on_edit else "open the Edit page first, "
                             "then "), "warning")
        try:
            if not back and not on_edit:
                raise AdapterError(
                    "The photo was saved but not rendered: Resolve did not "
                    "open the Edit page, and switching back to your "
                    "timeline %s on the Deliver page can change its In and "
                    "Out marks, so the app left it alone. Resolve is "
                    "showing the app's copy %s. Open the Edit page, then "
                    "open %s from the Media Pool; it was not changed." % (
                        timeline.GetName(), name, timeline.GetName()))
            if not back:
                # Never render while the person is left on the copy: they
                # could take it for their own timeline and keep editing it.
                raise AdapterError(
                    "The photo was saved but not rendered: Resolve could not "
                    "switch back to your timeline %s and is showing the "
                    "app's copy %s. Open %s from the Media Pool before "
                    "editing; it was not changed." % (
                        timeline.GetName(), name, timeline.GetName()))
            if timeline.GetMarkInOut() != marks_before:
                self._say("The In and Out marks of %s changed during the "
                          "photo render; check them in Resolve." %
                          timeline.GetName(), "warning")
            if not project.StartRendering([job]):
                raise AdapterError("Resolve did not start the photo render.")
        except Exception:
            self._drop_unstarted(project, job)
            raise
        # Started. From here nothing may raise: a raise would lose the job,
        # and the app would stop following a render that runs. DRS shows
        # the copy once its render starts, so the switch back is done now
        # and again when the render ends (render_progress).
        self._switch_back[job] = (timeline, twin.GetUniqueId(),
                                  marks_before, name)
        try:
            # Kept apart from the switch back (which forgets the job when
            # the render ends) for removing the finished job afterwards.
            self._still_theirs[job] = timeline.GetUniqueId()
        except Exception as error:  # noqa: BLE001 - the job then stays
            _detail("note the person's timeline", error)
        try:
            self._say("Photo render job %s started with %s%s." % (
                job, preset, " into %s" % render_file if render_file
                else ""), "good")
            self._back_to_theirs(project, job, ended=False)
        except Exception as error:  # noqa: BLE001 - warn only
            _detail("switch back after the photo render started", error)
            self._say("Resolve may still show the app's copy %s; Companion "
                      "tries again when the render ends." % name, "warning")
        return job, render_file

    def _back_to_theirs(self, project, job, ended, running=False):
        """Put the person's timeline back after the app's photo render.

        Only through the Edit page (a switch on the Deliver page can change
        the In and Out marks), and only while the app's copy is current
        (or, right after the start, always, as DRS may show the copy a
        moment later). ``running``: a read while the render runs, which
        switches only when the copy is current and stays quiet if that
        fails (the end tries again). Warns, never raises. When the render
        has ended the job is forgotten.
        """
        entry = self._switch_back.get(job)
        if entry is None:
            return
        tries = self._switch_tries.setdefault(job, {"running": 0,
                                                    "said": False})
        if ended:
            self._switch_back.pop(job, None)
            self._switch_tries.pop(job, None)
        elif running and tries["running"] >= RUNNING_SWITCHES:
            return  # DRS keeps the copy: the end of the render tries again
        timeline, copy_id, marks, name = entry
        try:
            current = project.GetCurrentTimeline()
            on_copy = bool(current) and current.GetUniqueId() == copy_id
            if (ended or running) and not on_copy:
                return  # not on the copy: leave Resolve as it is
            if running:
                tries["running"] += 1
            back = self._try_edit_page() and \
                self._make_current(project, timeline)
            if back and timeline.GetMarkInOut() != marks:
                self._say("The In and Out marks of %s changed during the "
                          "photo render; check them in Resolve." %
                          timeline.GetName(), "warning")
        except Exception as error:  # noqa: BLE001 - warn only
            _detail("switch back to the person's timeline", error)
            back = False
        if back:
            if (ended or running) and not tries["said"]:
                tries["said"] = True  # once per render
                self._say("Your timeline %s is current again." %
                          timeline.GetName())
        elif running:
            return  # quiet: the end of the render tries again
        elif ended:
            self._say("Resolve is showing the app's copy %s, not your "
                      "timeline %s; open the Edit page, then open yours "
                      "from the Media Pool." % (name, timeline.GetName()),
                      "warning")
        else:
            self._say("Resolve did not switch back to your timeline %s yet; "
                      "Companion tries again when the render ends." %
                      timeline.GetName())

    def _photo_job(self, project, twin, folder, stem, preset, frame):
        """Set up the one-frame render on the app's own copy; return job."""
        if not self._make_current(project, twin):
            raise AdapterError("The photo copy could not be made the current "
                               "timeline; nothing was rendered.")
        try:
            self._leave_album(project, twin)
        except AdapterError as error:
            raise AdapterError("The photo was saved but not rendered: %s"
                               % error) from error
        if not project.LoadRenderPreset(preset):
            raise AdapterError("The render preset %s did not load; the photo "
                               "was saved but not rendered." % preset)
        # No "ReplaceExistingFilesInPlace": real DRS refuses it for video
        # presets. As for the build's render, the job's own file is checked
        # before it starts (_add_new_job), for every kind of preset.
        try:
            job, output, info = self._add_new_job(project, folder, stem, {
                "SelectAllFrames": False, "MarkIn": frame, "MarkOut": frame,
                "UseUniqueFilenames": True})
        except AdapterError as error:
            raise AdapterError("The photo was saved but not rendered: %s"
                               % error) from error
        finally:
            self._all_frames_again(project, twin)
        target = (info or {}).get("TargetDir") or folder
        render_file = os.path.join(target, output) \
            if isinstance(output, str) and output else ""
        return job, render_file

    def _all_frames_again(self, project, twin):
        """Set the project's render range back to all frames; never raise.

        The one-frame range is a project render setting; left in place, a
        later timeline switch on the Deliver page could mark the newly
        current timeline (seen in 21.2.0.6). Sent only while the app's own
        copy is current and no photo album is in force (the crash guard);
        the queued job keeps its own frame.
        """
        try:
            if not self._is_current(project, twin) or \
                    not self._album_cleared(project):
                return  # not sent: the copy or the crash guard says no
            accepted = bool(project.SetRenderSettings(
                {"SelectAllFrames": True}))
        except Exception:  # noqa: BLE001 - the render itself goes on
            accepted = False
        if not accepted:
            self._say("Resolve did not set the render range back to the "
                      "whole timeline after the photo render job was added; "
                      "the Deliver page may still show the one-frame In/Out "
                      "range for your next render.", "warning")

    def _is_current(self, project, timeline):
        """True when ``timeline`` reads as the current one (read only)."""
        current = project.GetCurrentTimeline()
        return bool(current) and \
            current.GetUniqueId() == timeline.GetUniqueId()

    def _try_edit_page(self):
        """Open the Edit page; True when Resolve shows it (never raises)."""
        try:
            self._open_edit_page()
            return True
        except AdapterError:
            pass
        try:
            return self._resolve.GetCurrentPage() == "edit"
        except Exception:  # noqa: BLE001 - unknown page: not the Edit page
            return False

    # ----- photo export, the album way (Photos tab) -----------------------

    @resolve_job
    def export_photos(self, work, folder, ids, lut):
        """Export the ticked photos as PNG files through a new album.

        The route seen working on Resolve 21.2.0.6: a new
        dated album holding only the ticked photos, the color file ``lut``
        on node 1 of each raw photo that has none (a PNG or JPG gets
        none, so ``lut`` may be None when only those are ticked), then ONE
        album render job with photo render settings PNG, 16 bit, original
        size (a video render preset cannot be loaded for an album). Photos
        of the same name (a.jpg, a.tif) would be written to one file, so
        they go into separate albums, one job each, all started together
        (0.4.12; the later files end " (2)" and so on). Never
        SetRenderSettings, LoadRenderPreset or AddVersion here. Everything
        checkable is checked before anything changes; returns a
        PhotoAlbumRun.
        """
        project = self._project()
        if not ids:
            raise AdapterError("Select the photos to export first; nothing "
                               "was exported.")
        self._refuse_during_album()
        photos = work.export_items(self._resolve, project, ids)
        plain = set()
        needing = []
        for name, clip in photos:
            if _is_plain_photo(name, clip):
                plain.add(str(clip.GetUniqueId() or ""))
            else:
                needing.append(name)
        if lut is None and needing:
            raise AdapterError("No color file (LUT) is chosen for the photos; "
                               "choose one on the Photos tab (%s need%s "
                               "one; PNG and JPG photos get none). Nothing "
                               "was exported." % (
                                   ", ".join(needing),
                                   "s" if len(needing) == 1 else ""))
        self._refuse_never_saved(project)
        if project.IsRenderingInProgress():
            raise AdapterError("Resolve is already rendering; nothing was "
                               "exported. Wait for it to finish.")
        if not folder or not os.path.isdir(folder):
            raise AdapterError("The folder %s cannot be found; nothing was "
                               "exported." % folder)
        stamp = photo_logic.export_stamp(self._now())
        run = PhotoAlbumRun(folder, "", stamp)
        run.plain = plain
        seen, twice = set(), []
        run.groups = photo_logic.stem_groups([n for n, _ in photos])
        for (name, clip), group in zip(photos, run.groups):
            output = photo_logic.output_name(name, stamp, group)
            if output.casefold() in seen:
                twice.append(output)
            seen.add(output.casefold())
            run.photos.append((name, output, _photo_size(clip)))
        if twice:
            raise AdapterError("Two selected photos would both be written as "
                               "%s; select only one of them. Nothing was "
                               "exported." % ", ".join(twice))
        taken = [o for _, o, _ in run.photos
                 if self._exists(os.path.join(folder, o))]
        if taken:
            raise AdapterError("%s already in %s and would be replaced; "
                               "nothing was exported." % (
                                   ", ".join(taken) + (" is" if len(taken)
                                                       == 1 else " are"),
                                   folder))
        run.before = project.GetCurrentTimeline()
        self._open_page("photo")
        albums = self._make_export_albums(project, [c for _, c in photos],
                                          run)
        try:
            self._queue_album(project, albums, run, lut)
        except AdapterError as error:
            for job in run.jobs:
                self._drop_unstarted(project, job)
            text = "Nothing was exported: %s %s" % (
                str(error).rstrip(".") + ".", run.left_text())
            if "now carry the color file" not in text:
                text += run.carry_text()
            self._say(text, "warning")
            raise AdapterError(text) from error
        except Exception as error:  # unexpected: still drop the own jobs
            if self._album_running is not run:
                for job in run.jobs:
                    self._drop_unstarted(project, job)
            if not run.colored or self._album_running is run:
                raise
            _detail("photo export", error)
            text = "Nothing was exported: the app hit an error (the "\
                "details are in DRS_Companion.log). %s%s" % (
                    run.left_text(), run.carry_text())
            self._say(text, "warning")
            raise AdapterError(text) from error
        self._say("Started the photo render of %s from the new %s into %s "
                  "(PNG, 16 bit, original size)." % (
                      count(len(run.photos), "photo"), run.album_text(),
                      folder), "good")
        return run

    def _refuse_never_saved(self, project):
        """Refuse a never-saved project: SaveProject would block on it."""
        title = project.GetName()
        if isinstance(title, str) and UNTITLED_PROJECT.fullmatch(title) and \
                title not in (self._pm().GetProjectListInCurrentFolder()
                              or []):
            raise AdapterError("The project open in Resolve has never been "
                               "saved. Save it in Resolve under a name, then "
                               "export again. Nothing was exported.")

    def _make_export_albums(self, project, clips, run):
        """Make the new dated album (or one per ``run.groups``); return them.

        Photos of the same name go into separate albums (see
        photo_logic.stem_groups); with none, there is one album, as before.
        """
        taken = []
        for index in range(1, (project.GetPhotoAlbumCount() or 0) + 1):
            other = project.GetPhotoAlbumByIndex(index)
            if other is not None:
                taken.append(other.GetName())
        albums = []
        for group in range(max(run.groups or [0]) + 1):
            members = [c for c, g in zip(clips, run.groups or
                                         [0] * len(clips)) if g == group]
            name = photo_logic.export_album_name(run.stamp, taken)
            taken.append(name)
            album = project.GetMediaPool().CreatePhotoAlbumFromPhotos(
                name, members)
            if not album:
                raise AdapterError("Resolve did not make the photo album %s; "
                                   "nothing was exported.%s" % (
                                       name, " " + run.left_text()
                                       if run.albums else ""))
            run.albums.append(name)
            run.album = run.albums[0]
            albums.append(album)
            self._say("Made the photo album %s with the %s." % (
                name, count(len(members), "selected photo")))
        return albums

    def _queue_album(self, project, albums, run, lut):
        """Open the albums, save, set the color file, add and start the jobs.

        One job per album; all of them start in one StartRendering call
        (seen working on DRS 21.2.1.7 with two albums, 2026-12-07).
        """
        # Each album the way one album was proven: current, saved, then
        # the color file on its own photos (on the Photo page).
        run.notes = []
        for group, album in enumerate(albums):
            if not project.SetCurrentPhotoAlbum(album):
                raise AdapterError("Resolve did not open the album%s." % (
                    " " + run.albums[group] if group else ""))
            if not self._pm().SaveProject():
                raise AdapterError("Resolve did not save the project, so the "
                                   "app set no color file%s." % (
                                       " on the album " + run.albums[group]
                                       if group else ""))
            items = album.GetPhotoList() or []
            wanted = run.groups.count(group) if run.groups else \
                len(run.photos)
            if len(items) != wanted:
                raise AdapterError("the album holds %s, not %d." % (
                    count(len(items), "photo"), wanted))
            run.notes += self._photo_color_file(project, items, lut, run)
        # Then each album's job, as probe 2 did (21.2.1.7): current,
        # saved, Deliver page, settings, job.
        current = albums[-1]
        for group, album in enumerate(albums):
            if album is not current and not (
                    project.SetCurrentPhotoAlbum(album) and
                    self._pm().SaveProject()):
                raise AdapterError("Resolve did not open the album %s." %
                                   run.albums[group])
            current = album
            self._queue_one_album(project, album, run, group)
        run.started = self._wall()
        run.last_read = self._clock()
        run.limit = photo_logic.photo_time_limit(len(run.photos))
        if not project.StartRendering(list(run.jobs)):
            raise AdapterError("Resolve did not start the album render job%s."
                               % ("s" if len(run.jobs) > 1 else ""))
        self._album_running = run

    def _queue_one_album(self, project, album, run, group):
        """Add album ``group``'s render job (its album is current)."""
        self._open_page("deliver")
        current = project.GetCurrentPhotoAlbum()
        if current is None or current.GetUniqueId() != album.GetUniqueId():
            raise AdapterError("Resolve does not show the album %s on the "
                               "Deliver page." % run.albums[group])
        resolve = self._resolve
        if not project.SetPhotoRenderSettings({
                "TargetDir": run.folder,
                "CustomName": photo_logic.custom_name(run.stamp, group),
                "UsePhotoAlbumName": False,
                "Format": resolve.PHOTO_FORMAT_PNG, "BitDepth": 16,
                "ScaleMode": resolve.PHOTO_SCALE_ORIGINAL}):
            raise AdapterError("Resolve did not take the photo render "
                               "settings.")
        job = project.AddRenderJob()
        if not job:
            raise AdapterError("Resolve did not add the album render job.")
        self._own_jobs.add(job)
        run.jobs.append(job)
        run.job = run.jobs[0]
        problem = self._album_job_problem(project, run, group)
        if problem:
            raise AdapterError(problem + ".")

    def _photo_color_file(self, project, items, lut, run=None):
        """Give each photo the color file on node 1 unless it has one.

        The color file is shared: it follows the photo into every album.
        Every photo is read first; one with no color file gets ``lut``,
        read back; one with ``lut`` is fine; one with another color file
        is left alone and named in the notes returned. Raises, naming the
        photos that now carry the color file, if any step fails. Those
        photos are also kept on ``run.colored`` for any later failure.

        A PNG or JPG photo (its Media Pool id in ``run.plain``) gets no
        color file; one that already carries one is left as it is and
        named in the notes. A photo whose Media Pool id is not known is
        judged by its own file name (PNG or JPG: none; another file type:
        it needs one); with no file type in its name the export is refused
        before anything is set. With no photo needing one, nothing is set
        and ``lut`` may be None.
        """
        plain_ids = run.plain if run is not None else set()
        notes = []
        needing, skipped, unknown = [], 0, []
        for item in items:
            uid = _pool_id(item)
            if uid is None:
                # DRS did not say which file this is: the photo's own
                # file name decides; with no file type in it, refuse.
                kind = _name_kind(item)
                if kind is None:
                    unknown.append(item)
                    continue
                plain = kind == "plain"
            else:
                plain = uid in plain_ids
            if not plain:
                needing.append(item)
                continue
            skipped += 1
            try:
                graph = item.GetNodeGraph()
                current = graph.GetLUT(1) if graph else None
            except Exception:  # noqa: BLE001 - only read for the notes
                current = None
            if current:
                notes.append("%s already had the color file %s, so the app "
                             "left it and exported it as it is" % (
                                 item.GetName(), current))
        if unknown:
            raise AdapterError(
                "Companion could not tell what file %s %s, so it cannot "
                "tell whether %s a color file. Export again with %s not "
                "selected" % (
                    ", ".join(_safe_name(i) for i in unknown),
                    "is" if len(unknown) == 1 else "are",
                    "it needs" if len(unknown) == 1 else "they need",
                    "it" if len(unknown) == 1 else "them"))
        if skipped:
            self._say("%s got no color file (PNG and JPG photos get "
                      "none)." % count(skipped, "photo"))
        if not needing:
            for note in notes:
                self._say(note[:1].upper() + note[1:] + ".", "warning")
            return notes
        if lut is None:
            raise AdapterError("No color file (LUT) is chosen, and Companion "
                               "could not tell that %s is a PNG or JPG, so "
                               "it needs one" % ", ".join(
                                   i.GetName() for i in needing))
        if run is not None:
            run.lut_name = lut.relative
        if not project.RefreshLUTList():
            raise AdapterError("Resolve did not refresh its color file (LUT) "
                               "list, so no color file was set.")
        plan = []
        for item in needing:
            graph = item.GetNodeGraph()
            if not graph:
                raise AdapterError("Resolve gave no color nodes for %s, so no "
                                   "color file was set." % item.GetName())
            plan.append((item.GetName(), graph, graph.GetLUT(1)))
        carry = run.colored if run is not None else []
        before = len(notes)

        def fail(reason):
            if carry:
                reason += (". These photos now carry the color file %s (it "
                           "stays on them in every album): %s" % (
                               lut.relative, ", ".join(carry)))
            raise AdapterError(reason + ".")
        for name, graph, current in plan:
            if current and lut_readback_matches(lut, current):
                continue
            if current:
                notes.append("%s already had the color file %s, so the app "
                             "left it and exported it as it is" % (
                                 name, current))
                continue
            if not (graph.SetLUT(1, lut.relative) or
                    graph.SetLUT(1, lut.absolute)):
                fail("Resolve did not set the color file %s on %s" % (
                    lut.relative, name))
            back = graph.GetLUT(1)
            if not lut_readback_matches(lut, back):
                carry.append(name)
                fail("%s reads back the color file %s, not %s" % (
                    name, back, lut.relative))
            carry.append(name)
        self._say("Color file %s checked on %s." % (
            lut.relative, count(len(plan) - (len(notes) - before), "photo")),
            "good")
        for note in notes:
            self._say(note[:1].upper() + note[1:] + ".", "warning")
        return notes

    def _album_job_problem(self, project, run, group=0):
        """Return why album ``group``'s new job is not as sent, or None."""
        job = run.jobs[group] if run.jobs else run.job
        album = run.albums[group] if run.albums else run.album
        photos = sum(1 for g in run.groups if g == group) if run.groups \
            else len(run.photos)
        found = [j for j in (project.GetRenderJobList() or [])
                 if isinstance(j, dict) and j.get("JobId") == job]
        if len(found) != 1:
            return "Resolve does not list the render job %s" % job
        info = found[0]
        for key, wanted in (("PhotoAlbumName", album),
                            ("PhotoCount", photos),
                            ("PhotoFormat", "PNG")):
            if info.get(key) != wanted:
                return "the render job reads %s %s, not %s" % (
                    key, info.get(key), wanted)
        scale = info.get("PhotoScaleMode")
        if not _within(scale, self._resolve.PHOTO_SCALE_ORIGINAL, 0):
            return "the render job reads PhotoScaleMode %s, not the " \
                "original size" % scale
        target = info.get("TargetDir")
        if not isinstance(target, str) or \
                _folder_key(target) != _folder_key(run.folder):
            return "the render job would write into %s, not %s" % (
                target, run.folder)
        output = info.get("OutputFilename")
        if not isinstance(output, str) or \
                not output.lower().endswith(".png"):
            return "the render job writes %s, not PNG files" % output
        return None

    def _album_progress(self, project, run):
        """Follow an album run's one job (see photo_export_progress)."""
        if run.final is not None:
            return run.final
        now = self._clock()
        gap = 0.0 if run.last_read is None else \
            min(max(0.0, now - run.last_read), photo_logic.READ_GAP_SECONDS)
        run.last_read = now
        run.elapsed += gap
        # 0.4.12: one job per album; the run ends once every job has.
        reads = []
        for job in run.jobs or [run.job]:
            status = project.GetRenderJobStatus(job) or {}
            if not status:
                return self._album_end(run, False, "Resolve no longer lists "
                                       "the render job %s" % job)
            try:
                percent = int(status.get("CompletionPercentage") or 0)
            except (TypeError, ValueError):
                percent = 0
            reads.append((status.get("JobStatus") or "", percent,
                          status.get("Error")))
        if all(s == "Complete" for s, _, _ in reads):
            return self._album_end(run, True, None)
        open_ = [r for r in reads if r[0] != "Complete" and
                 r[0] not in FAILED_STATES]
        if not open_:
            state, _, error = next(r for r in reads if r[0] in FAILED_STATES)
            return self._album_end(run, False, "the render job reads %s%s" % (
                state, ": %s" % error if error else ""))
        state = open_[0][0]
        percent = sum(p for _, p, _ in reads) // len(reads)
        seen = tuple((s, p) for s, p, _ in reads)
        if seen != run.seen:
            run.seen, run.quiet = seen, 0.0
        else:
            run.quiet += gap
        if percent > 0 and not run.moved:
            # The overall limit counts from the first move.
            run.moved, run.limit = True, run.limit + run.elapsed
        stall, limit = photo_logic.album_limits(run.moved, run.limit)
        count = len(run.photos)
        why = None
        if run.quiet >= stall:
            why = "Resolve showed no change for %d seconds (%s, %d%%)" % (
                stall, state, percent)
        elif run.elapsed >= limit:
            why = "the render went past the time limit of %d seconds for " \
                "%d photo%s" % (limit, count, "" if count == 1 else "s")
        if why:
            project.StopRendering()
            return self._album_end(run, False, "the app stopped the photo "
                                   "render in Resolve: %s" % why)
        if state in ("Ready", "Ready for background render"):
            text = "Exporting %s: waiting for Resolve to start " \
                "rendering (%s)." % (_count(count, "photo"), state)
        else:
            text = "Exporting %s: %s, %d%%." % (
                _count(count, "photo"), state or "Unknown", percent)
        return RenderProgress("Rendering", percent, False, False, text)

    def _album_files(self, run):
        """Return (good [(file, size)], problems [text]) for ``run``."""
        good, bad = [], []
        for _, output, size in run.photos:
            facts = self._png_facts(os.path.join(run.folder, output))
            problem = photo_logic.png_problem(facts, size, run.started)
            if problem:
                bad.append("%s %s" % (output, problem))
            else:
                good.append((output, facts["size"]))
        wanted = {o.casefold() for _, o, _ in run.photos}
        try:
            names = os.listdir(run.folder)
        except OSError:
            names = []
        for name in sorted(names):
            if ("DRS %s" % run.stamp).casefold() in name.casefold() and \
                    name.casefold() not in wanted:
                bad.append("%s is an unexpected file" % name)
        return good, bad

    def _album_end(self, run, complete, problem):
        """Judge an ended album job by its state AND its files."""
        if self._album_running is run:
            self._album_running = None
        good, bad = self._album_files(run)
        listed = ", ".join("%s (%s)" % (n, _megabytes(s)) for n, s in good)
        notes = "".join(" %s." % (n[:1].upper() + n[1:]) for n in run.notes)
        if complete and not bad:
            self._say("Files written and checked: %s." % listed, "good")
            text = "Photos exported: %d PNG file%s in %s from the %s.%s" % (
                len(good), "" if len(good) == 1 else "s", run.folder,
                run.album_text(), notes)
            run.final = RenderProgress("Complete", 100, True, False, text)
            self._say(text, "good")
            return run.final
        reasons = [problem] if problem else []
        if complete:
            reasons.append("Resolve says the job is complete, but not every "
                           "file is good")
        text = "The photo export did not finish: %s." % "; ".join(reasons)
        if bad:
            text += " " + "; ".join(bad) + "."
        stopped = bool(problem) and problem.startswith("the app stopped")
        if stopped:
            # Seen on 21.2.0.6: a whole file can still land after the stop.
            text += (" Good files when it stopped: %s." % listed) if good \
                else " No file was finished when it stopped."
            text += " Resolve may still write some into %s; check it." % \
                run.folder
            # Seen too: after a stop Resolve started no new album render
            # (still waiting 2 minutes later) until it was restarted.
            text += (" Restart DaVinci Resolve before the next export: after "
                     "a stopped render it did not start new ones.")
        else:
            text += (" Good files: %s." % listed) if good else \
                " No file is good."
        text += notes + run.carry_text() + " The app did not try it again."
        run.final = RenderProgress("Failed", 0, False, True,
                                   text[:1] + text[1:])
        self._say(text, "warning")
        return run.final

    def _open_edit_page(self):
        """Open the Edit page; raise when Resolve shows another page."""
        self._open_page("edit")

    def _open_page(self, page):
        """Open ``page``; raise when Resolve shows another page."""
        title = page.title()
        if not self._resolve.OpenPage(page):
            # Seen on a test PC (2026-12-04): refused while DRS showed an
            # error box or its project list.
            raise AdapterError("Resolve did not open the %s page. DRS may "
                               "be showing a message box or its project "
                               "list; look in the DRS window, close it, "
                               "then try again." % title)
        shown = self._resolve.GetCurrentPage()
        if shown is not None and shown != page:
            raise AdapterError("Resolve stayed on the %s page, not the %s "
                               "page." % (shown, title))

    def _refuse_during_album(self):
        """Refuse any page or timeline switch while the album job runs.

        IsRenderingInProgress is not proven True while a job reads "Ready
        for background render", so the app's own unfinished photo export
        is remembered and counted as rendering until it is judged ended.
        If no progress read judged it (a read failed), the lock clears once
        Resolve is not rendering AND the job reads ended or is gone.
        """
        if self._album_running is not None and not self._album_lock_over():
            raise AdapterError("The photo export is still rendering in "
                               "Resolve; wait for it to finish. Nothing was "
                               "changed.")

    def _album_lock_over(self):
        """Clear the album lock when its job has ended (read only)."""
        run = self._album_running
        try:
            project = self._project()
            if project.IsRenderingInProgress():
                return False
            states = []
            for job in run.jobs or [run.job]:
                status = project.GetRenderJobStatus(job) or {}
                state = status.get("JobStatus") or ""
                if status and state != "Complete" and \
                        state not in FAILED_STATES:
                    return False
                states.append(state)
        except Exception:  # noqa: BLE001 - unknown: keep refusing
            return False
        state = ", ".join(s for s in states if s)
        self._album_running = None
        self._say("The earlier photo export has ended in Resolve (%s); the "
                  "app no longer waits for it." % (
                      state or "its render job is gone"), "warning")
        return True

    def _album_cleared(self, project):
        """Return True when no photo album is in force (read only).

        Seen in 21.2.0.6 (probe 2026-11-30), read on the Deliver page: the
        album context is gone only when GetCurrentPhotoAlbum() is None AND
        the render preset list holds a preset beyond the 8 photo ones.
        Neither reading alone is a signal.
        """
        if project.GetCurrentPhotoAlbum() is not None:
            return False
        presets = project.GetRenderPresetList() or []
        return any(p not in ALBUM_RENDER_PRESETS for p in presets)

    def _leave_album(self, project, timeline):
        """Clear any photo album before a timeline render; or refuse.

        The crash guard (Resolve crashed on 2026-11-30 when render marks
        were sent with an album current): SetCurrentTimeline(timeline)
        always, open Deliver, then both readings of ``_album_cleared``.
        Nothing is switched while Resolve renders. Raises AdapterError,
        with no render setting or preset sent, when it cannot be confirmed.
        """
        self._refuse_during_album()
        if project.IsRenderingInProgress():
            raise AdapterError("Resolve is rendering, and the app does not "
                               "switch its page or timeline while it "
                               "renders; nothing was sent.")
        if not self._make_current(project, timeline):
            raise AdapterError("Resolve did not make %s the current timeline;"
                               " nothing was sent." % timeline.GetName())
        self._open_page("deliver")
        if not self._album_cleared(project):
            album = project.GetCurrentPhotoAlbum()
            raise AdapterError(
                "Resolve still has a photo album%s in force on the Deliver "
                "page, and render settings sent then crashed Resolve once; "
                "the app sent nothing. Open the timeline %s in Resolve, then "
                "try again." % (
                    " (%s)" % album.GetName() if album is not None else "",
                    timeline.GetName()))

    def _need_edit_page(self, project):
        """Be on the Edit page before making a timeline.

        Resolve 21.2.0.6 refuses new timelines on the Deliver page,
        where adding a render job leaves it. Nothing is
        switched while Resolve renders. Raises, with nothing changed, when
        the Edit page is not open afterwards.
        """
        self._refuse_during_album()
        if self._resolve.GetCurrentPage() == "edit":
            return
        if project.IsRenderingInProgress():
            raise AdapterError("Resolve is rendering, and the app does not "
                               "switch it to the Edit page while it renders. "
                               "Wait for the render to finish. Nothing was "
                               "changed.")
        try:
            self._open_edit_page()
        except AdapterError as error:
            raise AdapterError("%s Nothing was changed." % error) from error

    @resolve_job
    def after_render(self, timeline_name):
        """Once a timeline render ended, show it on the Edit page.

        Only when DRS no longer renders: the Edit page is opened first
        (a timeline switch on the Deliver page can change In and Out
        marks), then the app's timeline ``timeline_name`` is made current.
        Returns the sentence said.
        """
        project = self._project()
        if project.IsRenderingInProgress():
            text = ("Resolve is still rendering, so the app did not switch "
                    "it from the Deliver page; open the Edit page later.")
            self._say(text)
            return text
        try:
            self._open_edit_page()
        except AdapterError as error:
            text = ("The app could not open the Edit page after the render "
                    "(%s)" % str(error).rstrip("."))
            self._say(text + ".", "warning")
            return text + "."
        timeline = self._own_timeline_named(project, timeline_name)
        if timeline is not None and self._make_current(project, timeline):
            text = ("Opened the Edit page in Resolve with the timeline %s."
                    % timeline_name)
        else:
            text = ("Opened the Edit page in Resolve; it did not switch to "
                    "the timeline %s, so open it from the Media Pool."
                    % timeline_name)
        self._say(text)
        return text

    def _own_timeline_named(self, project, name):
        """Return the app's own timeline called ``name`` (else by name)."""
        found = []
        for index in range(1, (project.GetTimelineCount() or 0) + 1):
            timeline = project.GetTimelineByIndex(index)
            if timeline and timeline.GetName() == name:
                found.append(timeline)
        own = [t for t in found if t.GetUniqueId() in self._own_timelines]
        return (own or found or [None])[0]

    @resolve_job
    def photo_export_progress(self, run):
        """Return how an album run (PhotoAlbumRun) is going.

        It ends only once its job has ended: done when it reads Complete
        AND each photo's file is good; on no change for STALL_SECONDS, or
        past its time limit, the render is stopped (StopRendering) and the
        good files are named.
        """
        project = self._project()
        if not isinstance(run, PhotoAlbumRun):
            raise AdapterError("That is not a photo export the app started.")
        return self._album_progress(project, run)

    @resolve_job
    def after_photo_export(self, run=None):
        """Once the renders ended, open the Edit page; return a sentence.

        After an album run the person's timeline is made current again,
        which also clears the photo album (seen in 21.2.0.6). The Edit page
        is opened first: a timeline switch on the Deliver page can mark the
        newly current timeline. Only pages change while the album is
        current; no render setting or mark is sent here at all.
        """
        project = self._project()
        before = getattr(run, "before", None) \
            if isinstance(run, PhotoAlbumRun) else None
        if project.IsRenderingInProgress():
            text = ("Resolve is still rendering, so the app did not switch "
                    "it from the Deliver page; open the Edit page later.")
        else:
            try:
                self._open_edit_page()
            except AdapterError as error:
                text = ("The app could not open the Edit page (%s); open it "
                        "before making timelines or words." % error)
                if before is not None:
                    text += (" It did not switch back to your timeline %s "
                             "on the Deliver page, where that can change its "
                             "In and Out marks; open it from the Media Pool "
                             "on the Edit page." % before.GetName())
            else:
                back = ""
                if before is not None:
                    if self._make_current(project, before):
                        back = " Your timeline %s is current again." % \
                            before.GetName()
                        # The album is cleared now, so the finished job
                        # can go (a render call with an album current
                        # crashed DRS once).
                        if getattr(run.final, "done", False):
                            for job in run.jobs or [run.job]:
                                self._remove_finished_job(project, job)
                    else:
                        back = " Resolve did not switch back to your " \
                            "timeline %s; open it from the Media Pool." % \
                            before.GetName()
                text = "Opened the Edit page in Resolve again." + back
        self._say(text)
        return text
