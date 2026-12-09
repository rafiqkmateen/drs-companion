"""What the web page asks for, turned into adapter jobs and a state dict.

Every Resolve job goes through the adapter's single worker thread. Results
come back through ``pump()``, which runs under one lock, so the state the
page reads is never half-changed. Cut-list edits are refused while a build
or picture job holds the list, and quitting is refused while Resolve works.
"""

from __future__ import annotations

import base64
import contextlib
import os
import queue
import threading
from datetime import datetime

from drs_companion import __version__, newer, startup
from drs_companion.adapter import connection
from drs_companion.adapter.readiness import STARTING_TEXT, end_outcome
from drs_companion.adapter.resolve_adapter import (PLAN_STOPPED_TEXT,
                                                   UNTITLED_PROJECT,
                                                   AdapterError, BuildOptions,
                                                   Status, _detail)
from drs_companion.adapter.worker import ResolveWorker
from drs_companion.logic import clips as clip_logic
from drs_companion.logic import luts as lut_logic
from drs_companion.logic import paths, render_note, requirements, \
    settings as settings_logic
from drs_companion.logic.cutlist import (MAX_TARGET_SECONDS,
                                         MIN_TARGET_SECONDS, CutListBusy)
from drs_companion.logic.timecode import (position_label, seconds_text,
                                          span_label)
from drs_companion.logic.transitions import (BUILT_INS, all_transitions,
                                             find_transition)
from drs_companion.web import state as rules
from drs_companion.web.activity import ActivityFile

SLIDE_FRAMES = 10
LOG_KEEP = 200
# A project's recorded creationDate after two different readings: never
# equal to a date DRS lists, so that project's notes are never forgotten.
UNSURE_DATE = "unsure"
PROGRESS_SECONDS = 2.0
FINISH_KEYS = ("steady", "auto_color", "title_on", "title")
# The finishing switches of the drone build (voice clean-up was removed
# in 2026-11).
DRONE_FINISH = ("steady", "auto_color", "title")
# Plain words for the finishing steps and outcomes, as the page names them.
STEP_WORDS = {"steady": "Steadier shots",
              "auto_color": "Automatic color balance",
              "title": "Opening title"}
OUTCOME_TEXT = {"done": "done", "failed": "failed",
                "unchecked": "done (Resolve said yes; the app cannot read "
                             "it back)"}
PICKER_ACTIONS = ("import_folder", "browse_export_folder")
# Actions that start new work: the old Done or Stopped bar and the top
# notice go away when one is pressed.
FRESH_ACTIONS = ("refresh", "new_project", "import_folder", "plan_cuts",
                 "build", "grab_still", "export_photo", "photo_import",
                 "photo_export", "photo_album_only", "close_resolve",
                 "delete_projects", "open_project")
# Close DRS: after CLOSE_WAIT_SECONDS a hung close no longer holds
# Close Companion; the exit watch asks every EXIT_POLL_SECONDS whether DRS
# has gone, for up to EXIT_WAIT_SECONDS; then DRS is force-ended.
CLOSE_WAIT_SECONDS = 60
EXIT_WAIT_SECONDS = 60
# After that, DRS is force-ended (as End DRS does) and given this long to go.
FORCE_WAIT_SECONDS = 15
EXIT_POLL_SECONDS = 2.0
# DRS's crash record (adapter.crashlog) written during this close: DRS is
# force-ended no sooner than CRASH_MIN_SECONDS after it was seen, once its
# new .dmp has stopped growing, or after CRASH_NO_DUMP_SECONDS with none.
CRASH_MIN_SECONDS = 5
CRASH_NO_DUMP_SECONDS = 15
CRASH_SEEN_TEXT = "DaVinci Resolve wrote a crash record while it closed."
# A connect after a Companion close that still finds DRS running but not
# answering for this long gets the restart guard's words (provisional).
RESTART_GUARD_SECONDS = 90
# While DRS runs but does not answer scripts yet (normal for 20-30 seconds
# as it starts), Companion keeps trying quietly for this long, then says so.
AUTO_CONNECT_SECONDS = 180
# The DRS process watch asks every WATCH_POLL_SECONDS; two misses in a row
# count as gone.
WATCH_POLL_SECONDS = 3.0
GONE_TEXT = "DaVinci Resolve has closed. Press Launch DRS to open it again."
LOST_TEXT = ("DaVinci Resolve stopped answering. If DRS has closed, press "
             "Launch DRS. If it is still open, Companion connects again by "
             "itself if it answers within 3 minutes; otherwise press "
             "Refresh.")
# A quiet check, connect or status read that DRS has not answered for this
# long shows DRS as not answering (nothing is stopped; it recovers by
# itself once the call returns).
NOT_ANSWERING_SECONDS = 45
NOT_ANSWERING_JOBS = ("connect", "status")
RECOUNT_SECONDS = 30  # the status read after Import photos waits this long
BUSY_TEXT = ("DaVinci Resolve is busy (for example playing or loading) and "
             "is not answering Companion yet. Companion connects again by "
             "itself once DRS is free.")
NOT_ANSWERING_TEXT = ("DaVinci Resolve is not answering. Look at DRS for an "
                      "error box, or a window that has closed. Companion "
                      "connects again by itself once DRS answers.")
SILENT_TEXT = ("DaVinci Resolve is running but has not answered Companion "
               "for 3 minutes. Check that External scripting is set to "
               "Local in DRS (Preferences > System > General), then press "
               "Refresh.")
ALREADY_RUNNING_TEXT = ("DaVinci Resolve is already running, so it was not "
                        "started again. Companion connects by itself once "
                        "it is ready; otherwise press Refresh.")
PROJECT_LIST_TEXT = ("DaVinci Resolve is waiting for a project to be opened: "
                     "its project list is showing in the DRS window. Open "
                     "a project there; Companion carries on by itself.")
CLOSING_TEXT ="DRS is still closing; wait until it has closed."
HELD_TEXT = ("Companion is still starting; it contacts DRS by itself in a "
             "moment.")
# A job that fails with one of these after DRS has closed leaves the Launch
# DRS words on screen (the line still goes in the activity list).
UNANSWERED_STARTS = ("DaVinci Resolve stopped answering.",
                     NOT_ANSWERING_TEXT, BUSY_TEXT, SILENT_TEXT)
NOT_CONNECTED_START = "Not connected to DaVinci Resolve."
CLOSE_LATE_TEXT = ("DRS has not closed after 60 seconds. It may be showing "
                   "its own message; answer it in DRS. Close Companion "
                   "still works.")
EXIT_LATE_TEXT = ("DRS is still running after Companion asked it to close. "
                  "Look for a message in DRS, then press Refresh.")
EXIT_ENDED_TEXT = ("DaVinci Resolve did not close by itself, so Companion "
                   "ended it. Its work was saved before it was asked to "
                   "close.")
# 0.4.17 (item 22): a hidden render copy left from before that may still be
# writing a video is not ended on Companion's own (connection.RenderCopies).
LEFTOVER_LAUNCH_TEXT = ("DRS was not started: a hidden render copy of DRS "
                        "left from before may still be writing a video, and "
                        "with it there DRS would not answer. Wait for it to "
                        "finish, then press Launch DRS again.")
LEFTOVER_CHECKING_TEXT = ("A hidden render copy of DRS left from before is "
                          "still running. Companion is checking whether it "
                          "is still writing a video; press Launch DRS again "
                          "in a few seconds.")
LEFTOVER_RUNNING_TEXT = ("A hidden render copy of DRS left from before may "
                         "still be writing a video, and while it is there "
                         "DRS does not answer Companion. Wait: Companion "
                         "carries on by itself once it has finished.")
LEFTOVER_CLOSED_TEXT = ("DaVinci Resolve has closed. A hidden render copy of "
                        "DRS may still be writing a video, so Companion left "
                        "it running. Wait for it to finish before you press "
                        "Launch DRS; Companion tells you if it is still "
                        "writing.")
LEFTOVER_ASK = "End it anyway? The video it is writing may be unfinished."
LEFTOVER_ENDED_TEXT = ("Companion ended the hidden render copy of DRS, as "
                       "you asked.")
LEFTOVER_ENDING_TEXT = ("Companion ends the hidden render copy of DRS, as "
                        "you asked.")
LEFTOVER_CANNOT_END_TEXT = ("Companion cannot end the hidden render copy of "
                            "DRS from here. Press End DRS if Companion shows "
                            "it (it also ends DRS), or end DaVinci Resolve in "
                            "Task Manager.")
LEFTOVER_NOT_ENDED_TEXT = ("The hidden render copy of DRS could not be ended, "
                           "so DRS was not started. End DaVinci Resolve in "
                           "Task Manager, then press Launch DRS.")
RESTART_GUARD_TEXT = ("DRS was opened again while Companion stayed open and "
                      "is not answering it. Close DRS and Companion, then "
                      "start Companion and press Launch DRS.")
# Photo actions that touch no Resolve object, allowed while a photo render
# is followed (export and import are not).
PHOTO_APP_ONLY = ("photo_tick", "photo_tick_all", "photo_invert",
                  "photo_select", "photo_browse_folder")
# Photo export jobs that should answer within seconds; after this long the
# screen says Resolve is not answering (photo pictures are read from the
# files, so they are not counted).
PHOTO_JOBS = ("export_photos", "photo_export_progress",
              "after_photo_export")
SILENT_SECONDS = 45
# Same limit as the export's wait in photos.py (_WAIT); from here the note
# says what the error says.
PHOTO_STEP_LIMIT = 600
PICTURES = "Pictures"  # pictures go here inside the export folder
CUT_PICTURE_WIDTH = 480  # cut pictures are shown up to 416 x 234
# The clip list's small pictures are asked in the worker's idle slot; one
# clip listing stops asking after this much picture work.
PICTURE_BUDGET_SECONDS = 60
_NO_LOCK = contextlib.nullcontext()
GUIDE_NAME = "how-to-use.md"  # beside the program, or in docs\ (source)


class ActionError(Exception):
    """A request the app turns down, in plain words."""


class WebController:
    """Holds the app's state for the page and runs its actions."""

    def __init__(self, places, adapter, settings, ffmpeg=None,
                 first_start=False, pick_folder=None, opener=None,
                 start_worker=True, pick_files=None, shortcut_check=None,
                 auto_watch=None, force_end=None, window_probe=None):
        """Set up the controller.

        ``force_end`` (returns (ok, words)) ends the DRS process when Close
        DRS has not made it exit; ``window_probe`` says whether DRS's
        window answers (True/False/None). Both are wired only for a real
        start, so tests and practice runs never end a real DRS.

        ``shortcut_check`` says whether a start after the first checks the
        desktop shortcut; by default only real locations do, so practice
        and test runs (sandbox folders) leave shortcuts alone.
        ``auto_watch`` turns on the DRS process watch and the worker's
        idle check (connect by itself, notice a project open or DRS gone);
        by default only real locations do.
        """
        self._auto_watch = (places.sandbox is not True
                            if auto_watch is None else bool(auto_watch))
        self._watching = False
        self._drs_gone = False  # the process watch saw DRS end (until back)
        self._force_end = force_end
        # Ends DRS's left-over render helper after Close DRS; wired only
        # for a real start. 0.4.17: it ends only idle ones unless called
        # with force=True, and returns connection.Outcome; _look_copies
        # takes a reading of them, _allow_copies takes the person's Yes
        # for those an already running DRS waits on (both real start only).
        self._end_helpers = None
        self._look_copies = None
        self._allow_copies = None
        self._leftover_launch = False  # Launch was refused for such a copy
        # DRS's crash record (adapter.crashlog.CrashRecord), wired only for
        # a real start; its baseline is taken as Close DRS is pressed.
        self._crash_check = None
        self._crash_base = None
        self._crash_noted = False
        self._window_probe = window_probe
        self._not_answering = False  # a check, connect or status hangs
        self._handled_key = None  # project id the last connect dealt with
        self._relist = False      # list the photos again on return
        self._auto_until = None   # quiet retries end then (clock)
        self._auto_arm = False    # a Refresh may open the retry window
        self._peek_done = queue.Queue()
        self._watch_done = queue.Queue()
        # DRS waiting with its project list up: readings in a row, and
        # whether this episode was said (and Companion minimized).
        self._list_count = 0
        self._list_episode = False
        # Minimizes Companion's own window; returns True if it did. Set
        # only by launch.run for the real window, so tests, the practice
        # run and --check never touch a window.
        self.minimize_window = lambda: False
        self.places = places
        self._check_shortcut = (places.sandbox is not True
                                if shortcut_check is None
                                else bool(shortcut_check))
        self.adapter = adapter
        self.settings = settings
        self.ffmpeg = ffmpeg
        self.pick_folder = pick_folder or (lambda start=None: None)
        self.opener = opener or _open_path
        self.lock = threading.RLock()
        self.status = None
        self.facts = []
        self.ticks = {}
        self.plan = None
        self._plan_project = None  # project open when the cuts were planned
        self._plan_project_id = None  # and its unique id (set with a plan)
        self._plan_name = None
        self.selected = None
        self.presets = []
        self.luts = lut_logic.scan_luts(places.lut_root)
        self._match_saved_luts()
        self.talk = {"alsoRender": False}
        self.finishing = {k: False for k in FINISH_KEYS}
        self.finishing.update(title="")
        self.log = []
        # Every activity line is also kept in the activity file, next to
        # config.json (so practice and test runs stay in their sandbox).
        self._activity = ActivityFile(os.path.dirname(places.config_path))
        # 0.4.17: the render note sits there too (logic.render_note). The
        # adapter saves it when a render starts; it goes once the result is
        # shown; a note left by an earlier Companion is checked once.
        self._note_folder = os.path.dirname(places.config_path)
        self._note_looked = False
        adapter.note_render = self._save_render_note
        adapter.render_copy_running = self._render_copy_running
        self.job_name = ""
        self.result = None
        self.notice = ""
        self._connect_notice = False  # the notice says Resolve is not open
        self.name_in_use = None
        self.first_start = bool(first_start)
        self.render_percent = None
        self.thumb_version = 0
        self.stopping = threading.Event()
        self._pending = []
        self._done = queue.Queue()
        self._shortcut_done = queue.Queue()
        self.shortcut_action = None  # what the start-up check decided
        self._did_first_start = False
        self._timers = []
        self.adapter.set_log(self._adapter_log)
        self.worker = ResolveWorker(adapter)
        self.pick_files = pick_files or (lambda start=None: [])
        self._photo_active = False
        self._photo_following = False  # a photo render is being followed
        self._render_asked = False
        self._photo_thumbs = {}
        self._previews = False  # a photo previews job is queued or running
        # The waiting or running Plan cuts' own stop event, else None.
        self._plan_cancel = None
        # The clip list's small pictures: {clip id: base64 PNG}, clips DRS
        # gave none for (not asked again), the ids still wanted (read by
        # the idle check without the lock), picture work spent on this
        # listing (seconds), answers waiting for pump(), and a number per
        # picture so its address changes only when it arrives.
        self._clip_pictures = {}
        self._pictures_blank = set()
        self._pictures_stopped = False  # DRS gave an empty picture: stop
        self._pictures_wanted = ()
        self._pictures_spent = 0.0
        self._pictures_done = queue.Queue()
        self._picture_marks = {}
        self._picture_serial = 0
        self._pictures_project = None
        # Unique id of the project seen last; None until one is seen, and
        # again right after New project (that start was already fresh).
        self._project_seen = None
        # Close DRS: the exit watch runs while drs_closing is True and
        # posts its answers to _exit_done; pump() reads them.
        self.drs_closing = False
        self._exit_done = queue.Queue()
        self._closed_by_us = False  # Companion closed DRS; no connect since
        self._silent_since = None  # first "running, no answer" after that
        # The Projects list: the last listing ({"version", "folder",
        # "names", "open", "open_saved"}; the version goes up with every
        # listing, so an old page's request is refused), whether the list
        # is shown, and the names of projects seen this run by id.
        self._project_list = None
        self._list_version = 0
        self._projects_shown = False
        self._names_seen = {}
        # Set when the open project was deleted: ticks shown until the
        # next real project opens belong to no project.
        self._ticks_unowned = False
        # The DRS that did not qualify, last said in the activity list as
        # (product, version, studio); None once a qualifying DRS connects.
        self._blocked_said = None
        # True from a DRS that did not qualify until one that does connects:
        # the block holds after it closes or while it starts again.
        self._unproven = False
        # The newer-Companion check (newer.py): the request, set only by a
        # real start (so tests and practice runs never go online), asked at
        # most once per start; its answer waits in _newer_done for pump().
        self._newer_fetch = None
        self._newer_asked = False
        self._newer_done = queue.Queue()
        self.newer_version = None  # "X.Y.Z" when a newer one is out
        # begin() runs once. Until then nothing contacts DRS; ``held`` is
        # set by launch.run while it waits for the page (see run()).
        self._begun = False
        self.held = False
        # Help: the guide sits in the app folder (never a sandbox), and a
        # .md file with no program set opens in Notepad.
        self.guide_folder = paths.app_folder()
        self.notepad = _open_in_notepad
        self.photos = self._make_photos()
        if start_worker and not self.first_start:
            self.begin()

    # ----- plumbing -------------------------------------------------------

    def _adapter_log(self, line):
        with self.lock:
            self._add_log(line.when, line.message)

    def _add_log(self, when, text):
        self.log.append({"time": when.strftime("%H:%M:%S"), "text": text})
        del self.log[:-LOG_KEEP]
        self._activity.add(when, text)

    def say(self, text):
        """Add a line to the activity log."""
        with self.lock:
            self._add_log(datetime.now(), text)

    @property
    def busy(self):
        """Return True while a Resolve job runs or waits, or a render runs.

        A render the app started (video or photo) counts until it ends.
        """
        return bool(self._pending) or self.worker.busy or \
            getattr(self, "_photo_active", False) or \
            getattr(self, "_photo_following", False) or \
            getattr(self, "render_percent", None) is not None

    @property
    def not_answering(self):
        """True while DRS is shown as not answering (a call hangs)."""
        return self._not_answering

    def silent_text(self):
        """Return "Resolve has not answered ..." for a stuck photo job."""
        started = getattr(self.worker, "job_started", None)
        if started is None or \
                getattr(self.worker, "current_job", None) not in PHOTO_JOBS:
            return ""
        seconds = int(_clock() - started)
        if seconds < SILENT_SECONDS:
            return ""
        if seconds >= PHOTO_STEP_LIMIT:
            return ("Resolve has not answered for %d minutes. The export "
                    "may still start; if it does, the app follows it."
                    % (PHOTO_STEP_LIMIT // 60))
        return ("Resolve has not answered for %d seconds. It may be busy or "
                "may have stopped; the app keeps waiting and does not call "
                "it from elsewhere." % seconds)

    def begin(self):
        """Start the worker, check the desktop shortcut, connect.

        Runs once; a second call does nothing. It never raises (a busy or
        closing app still gets its first connect queued), so a Refresh
        pressed before launch.run's own call can never stop Companion.
        """
        if self._begun:
            return
        self._begun = True
        self.held = False
        if not self.worker.thread_ident:
            self.worker.start()
        if self._check_shortcut and not self._did_first_start:
            self._repair_shortcut()
        if self._auto_watch and not self._watching:
            self._watching = True
            self.worker.idle_check = self._idle_check
            self._watch_drs()
        self._ask_newer()
        self._auto_arm = True  # "running, no answer yet" is retried
        try:
            self._reconnect()
        except Exception as error:  # noqa: BLE001 - shown, never raised
            self._show_error(error)

    @property
    def blocked(self):
        """True while the DRS that answered may not be used (R1)."""
        return bool(getattr(self.status, "blocked", False))

    def _ask_newer(self):
        """Ask once, off the DRS worker, whether a newer Companion is out.

        Only when a real start wired the request and the box is selected;
        never again this start. Any failure is silent (not even logged on
        screen); the answer goes to pump() through _newer_done.
        """
        if self._newer_fetch is None or self._newer_asked or \
                not self.settings.update_check:
            return
        self._newer_asked = True
        try:
            newer.check_in_background(self._newer_fetch,
                                      self._newer_done.put)
        except Exception as error:  # noqa: BLE001 - silent on screen
            _detail("newer check", error)

    def _newer_came(self, tag):
        """Keep a strictly newer version from the check's answer (pump)."""
        found = requirements.newer_version(tag, __version__)
        if found:
            self.newer_version = found

    # ----- noticing DRS by itself -----------------------------------------

    def _idle_check(self):
        """Look at DRS quietly while the worker has nothing to do.

        Runs on the worker thread (the only thread that calls DRS), never
        counted as busy and without the lock: it only reads flags and
        posts what it saw to ``_peek_done``; pump() acts on it. Skipped
        while closing, rendering, during photo work, and while not
        connected outside the retry window.
        """
        if self.stopping.is_set() or self.drs_closing or self._pending or \
                self._photo_active or self._photo_following or \
                self._previews or self.render_percent is not None:
            return
        status = self.status
        # A DRS that does not qualify is looked at for as long as it lasts
        # (only its product, version and Studio), so it clears by itself.
        if not (status and status.connected) and \
                not getattr(status, "blocked", False):
            until = self._auto_until
            if until is None or _clock() > until:
                return
        answer = self.adapter.peek()
        if answer is not None:
            self._peek_done.put(answer)
        # The clip list's pictures, only while DRS answers well with a
        # project open (its project list not up) and nothing else runs.
        if answer and answer[0] == "project" and answer[1] and \
                not (len(answer) > 2 and answer[2]) and \
                status and status.connected:
            self._picture_turn()

    def _picture_turn(self):
        """Ask for some clip pictures (worker thread, no lock, no busy)."""
        wanted = self._pictures_wanted
        if not wanted or self._pictures_spent >= PICTURE_BUDGET_SECONDS or \
                self.stopping.is_set() or self._pending:
            return
        ask = getattr(self.adapter, "clip_pictures_now", None)
        if ask is None:
            return
        started = _clock()
        try:
            got = ask(wanted)
        finally:
            self._pictures_spent += _clock() - started
        if got:
            self._pictures_done.put(got)

    def _want_pictures(self):
        """Note which clips still need a picture (inside pump)."""
        connected = bool(self.status and self.status.connected)
        if not connected or self.drs_closing or self._pictures_stopped or \
                self._pictures_spent >= PICTURE_BUDGET_SECONDS:
            self._pictures_wanted = ()
            return
        self._pictures_wanted = tuple(
            f.uid for f in self.facts if f.uid not in self._clip_pictures
            and f.uid not in self._pictures_blank)

    def _pictures_came(self, got):
        """Keep the pictures that arrived for clips still listed."""
        listed = {f.uid for f in self.facts}
        for uid, data in got.items():
            if uid not in listed:
                continue
            if data:
                self._clip_pictures[uid] = data
                self._picture_serial += 1
                self._picture_marks[uid] = self._picture_serial
            else:
                self._pictures_blank.add(uid)
                self._pictures_stopped = True  # no more until Refresh

    def _retry_pictures(self):
        """Refresh: ask for the blank clips again (made pictures are kept)."""
        self._pictures_blank = set()
        self._pictures_stopped = False
        self._pictures_spent = 0.0

    def _forget_pictures(self):
        """Drop the clip list's pictures (another project, or a reset)."""
        self._clip_pictures, self._pictures_blank = {}, set()
        self._pictures_stopped = False
        self._picture_marks = {}
        self._pictures_wanted = ()
        self._pictures_spent = 0.0
        while not self._pictures_done.empty():
            self._pictures_done.get_nowait()

    def _watch_drs(self):
        """Watch the DRS program start and end, off the lock and worker.

        An unknown answer is ignored; two misses in a row count as gone.
        """
        adapter, stopping, done = self.adapter, self.stopping, \
            self._watch_done
        # 0.4.17: while DRS is closed, left-over render copies are read on
        # each look, so Launch DRS knows whether one is still writing.
        look_copies = self._look_copies

        def watch():
            seen, misses, had_copies = None, 0, False
            while not stopping.wait(WATCH_POLL_SECONDS):
                try:
                    running = adapter.resolve_process_running()
                except Exception:  # noqa: BLE001 - unknown: keep watching
                    running = None
                if running is False and look_copies is not None:
                    try:
                        look = look_copies()
                    except Exception:  # noqa: BLE001 - read next time
                        look = None
                    had_copies, went = _copies_went(had_copies, look)
                    if went:
                        done.put("no-copies")
                if running is None:
                    continue
                if running:
                    misses = 0
                    if seen is False:
                        done.put("appeared")
                    seen = True
                    continue
                misses += 1
                if misses >= 2 and seen is not False:
                    if seen is True:
                        done.put("gone")
                    seen = False
        threading.Thread(target=watch, daemon=True,
                         name="drs-watch").start()

    def _watch_seen(self, answer):
        """Take the process watch's answer (inside pump)."""
        connected = bool(self.status and self.status.connected)
        if answer == "gone":
            self._auto_until = None
            starting = getattr(self.status, "starting", False) or \
                self.notice == STARTING_TEXT
            # The quiet check often finds a closing DRS "lost" first; the
            # process watch is the stronger sign, so its words win.
            # Any message from before (press Refresh, does not answer,
            # wait) is out of date once DRS has gone.
            # The words after Close DRS left a render copy stay (0.4.17).
            if not self.drs_closing and (
                    connected or starting or
                    self.notice not in (GONE_TEXT, LEFTOVER_CLOSED_TEXT)):
                self._mark_gone(GONE_TEXT, running=False)
            self._drs_gone = True
        elif answer == "no-copies":
            # Audit finding 4: the copy Launch was refused for has gone.
            self._leftover_launch = False
        elif answer == "appeared":
            self._drs_gone = False
            self._leftover_launch = False
            if not connected:
                self._auto_until = _clock() + AUTO_CONNECT_SECONDS

    def _peek_seen(self, answer):
        """Take the idle check's answer (inside pump)."""
        kind = answer[0]
        connected = bool(self.status and self.status.connected)
        if kind == "silent":
            if getattr(self.status, "starting", False):
                # Ready by its log, or no longer running: no longer
                # "starting", so the window can end and say so.
                self.status = Status(False, resolve_running=True)
            return  # not answering yet: the window keeps trying quietly
        if kind == "starting":
            self._drs_starting()
            return
        if kind == "blocked":
            # Still a DRS that does not qualify: the card stays. Shown as
            # something else meanwhile (a hang, a close): check again.
            if not self.blocked and not self.busy and not self.drs_closing:
                self._reconnect()
            return
        if kind == "lost":
            if connected or getattr(self.status, "message", "") in \
                    (NOT_ANSWERING_TEXT, BUSY_TEXT):  # hung check: lost
                self._mark_gone(LOST_TEXT)
        elif kind == "answering" or not connected:
            # DRS answers (or still answers the old link) while shown as
            # not connected: connect again.
            if not connected and not self.busy and not self.drs_closing:
                self._reconnect()
        elif kind == "project":
            if len(answer) > 2:
                self._list_seen(answer[2])
            # Compared with what the last connect dealt with, so DRS's
            # blank project (which moves nothing else) asks only once.
            if connected and answer[1] != self._handled_key and \
                    not self.busy:
                self._reconnect()

    def _list_seen(self, up, reread=True):
        """Take one reading of "DRS shows its project list" (inside pump).

        Two readings in a row start an episode: the words are said once and
        Companion's own window is minimized once (brought back, it stays).
        Readings while Companion's own work runs (renders, photo work,
        imports, builds: any job) or while DRS closes are not counted and
        restart the count. When a page returns the words go and, with
        ``reread``, DRS is read again.
        """
        connected = bool(self.status and self.status.connected)
        if not connected or self.busy or self.drs_closing:
            self._list_count = 0
            return
        if not up:
            self._list_count = 0
            if self._list_episode:
                self._list_episode = False
                if self.notice == PROJECT_LIST_TEXT:
                    self.notice = ""
                if reread:
                    self._reconnect()
            return
        self._list_count += 1
        if self._list_episode:
            self.notice = PROJECT_LIST_TEXT  # kept while it lasts
            return
        if self._list_count < 2:
            return
        self._list_episode = True
        self.notice = PROJECT_LIST_TEXT
        self.say(PROJECT_LIST_TEXT)
        try:
            self.minimize_window()
        except Exception as error:  # noqa: BLE001 - the words still stand
            _detail("minimize", error)

    def _drs_starting(self):
        """DRS runs but is not ready: say so, keep the window open.

        Nothing was asked of DRS. The quiet retries go on for the full
        window after DRS is last seen starting, so they cannot run out
        before DRS is ready.
        """
        self._auto_until = _clock() + AUTO_CONNECT_SECONDS
        self._silent_since = None  # the restart guard does not count this
        # 0.4.17: an older render copy that may still be writing holds DRS
        # back; that is said instead (the page offers "End it anyway?").
        text = LEFTOVER_RUNNING_TEXT if self._copy_held() else STARTING_TEXT
        if self.status is None or self.status.connected or \
                not getattr(self.status, "starting", False):
            self.status = Status(False, resolve_running=True, starting=True,
                                 message=text)
        if self.notice != text:
            self.notice = text
            self._connect_notice = True
            self._relist = True
            self.say(text)

    def _hung_call(self):
        """Return True when a check, connect or status read has hung.

        Only those calls count; renders, photo work, imports and
        finishing can rightly take long. Read only: nothing is stopped.
        """
        now, worker = _clock(), self.worker
        started = getattr(worker, "check_started", None)
        if started is not None and now - started >= NOT_ANSWERING_SECONDS:
            return True
        started = getattr(worker, "job_started", None)
        return started is not None and \
            getattr(worker, "current_job", None) in NOT_ANSWERING_JOBS and \
            now - started >= NOT_ANSWERING_SECONDS

    def _window_answers(self):
        """True only when DRS's own window is seen answering (never raises)."""
        probe = self._window_probe
        if probe is None:
            return False
        try:
            return probe() is True
        except Exception:  # noqa: BLE001 - not known: the old words
            return False

    def _check_answering(self):
        """Show DRS as not answering while such a call hangs (in pump)."""
        hung = self._hung_call()
        if hung and not self._not_answering:
            self._not_answering = True
            # A DRS that does not qualify stays blocked through a hang: the
            # blocked card and the action block stay until DRS answers as
            # one that qualifies, or has closed.
            if not self.drs_closing and not self.blocked:
                # DRS's window answers but scripting stalls (a timeline
                # playing, a project loading): busy, not an error. An
                # unknown or silent window keeps the old words.
                text = BUSY_TEXT if self._window_answers() \
                    else NOT_ANSWERING_TEXT
                self.status = Status(False, resolve_running=True,
                                     message=text)
                self.notice = text
                self._connect_notice = True
                self._relist = True
                self.say(text)
        elif not hung:
            # The call came back: its own answer (a connect or status
            # result, or the quiet check's) puts the badge right.
            self._not_answering = False

    def _mark_gone(self, text, running=None):
        """DRS closed, crashed or stopped answering: show not connected."""
        self.status = Status(False, resolve_running=running, message=text)
        self._list_count, self._list_episode = 0, False
        self.notice = text
        self._connect_notice = True
        self._relist = True
        # A relaunch that never answers gets the restart guard's words.
        self._closed_by_us = True
        self._silent_since = None
        if running is not False:
            # Still running (a hiccup, or busy loading): keep looking
            # quietly, so it connects again by itself if DRS answers.
            self._auto_until = _clock() + AUTO_CONNECT_SECONDS
        self.say(text)

    def _auto_over(self):
        """The retry window ended with DRS still not answering."""
        self._auto_until = None
        status = self.status
        if getattr(status, "blocked", False):
            return  # the blocked card stays; the quiet watch goes on
        if getattr(status, "starting", False):
            # Not asked yet (a job kept the quiet check from running):
            # the wait goes on.
            self._auto_until = _clock() + AUTO_CONNECT_SECONDS
            return
        if (status and status.connected) or self.busy or \
                getattr(status, "resolve_running", None) is False:
            return
        text = SILENT_TEXT
        if self._closed_by_us:
            text = "%s %s" % (text, RESTART_GUARD_TEXT)
        self.say(text)
        self.notice = text
        self._connect_notice = True

    def _repair_shortcut(self):
        """Check the desktop shortcut on a start after the first.

        On the computer where it was made, only our own moved shortcut is
        repaired; on a new computer (a copied folder) it is added, and so
        it is right after setup installed the app (setup's mark file).
        The check runs apart from Resolve's worker; ``pump`` takes its
        answer.
        """
        machine = startup.machine_name()
        mode = startup.shortcut_mode(self.settings.shortcut_machine, machine)
        mark = os.path.join(self.places.app_folder, startup.SHORTCUT_MARK)
        marked = os.path.isfile(mark)

        def work():
            began = _clock()
            try:
                action, message = startup.ensure_shortcut(
                    self.places.desktop, self.places.app_folder,
                    repair_only=(mode == "repair" and not marked))
            except Exception as error:  # never stop the app over this
                action, message = "failed", \
                    "The desktop shortcut could not be checked (%s)." % error
            # 0.4.17 (item 30): a time-out seen once was not reproduced;
            # how long the check took goes in Companion's log.
            _log_detail("desktop shortcut check took %.1f s (%s)" % (
                _clock() - began, action))
            if marked and action in ("create", "repair", "ok", "leave"):
                _drop_mark(mark)
            self._shortcut_done.put((action, message, machine))
        threading.Thread(target=work, daemon=True,
                         name="shortcut-check").start()

    def _shortcut_checked(self, action, message, machine):
        if action in ("create", "repair", "ok", "leave") and \
                self.settings.shortcut_machine != machine:
            self.settings.shortcut_machine = machine
            self.save_settings()
        self.shortcut_action = action
        if message:
            self.say(message)

    def run_job(self, job, *args, on_ok=None, on_error=None, label="",
                **kwargs):
        """Send ``job`` to the worker; its callback runs inside pump()."""
        future = self.worker.submit(job, *args, **kwargs)
        self._submitted = getattr(self, "_submitted", 0) + 1
        self.job_name = label or job
        self._pending.append((future, on_ok, on_error))
        return future

    def pump(self):
        """Hand finished jobs to their callbacks (under the lock)."""
        with self.lock:
            while not self._shortcut_done.empty():
                self._shortcut_checked(*self._shortcut_done.get_nowait())
            while not self._exit_done.empty():
                self._exit_seen(self._exit_done.get_nowait())
            while not self._watch_done.empty():
                self._watch_seen(self._watch_done.get_nowait())
            self._check_answering()
            while not self._newer_done.empty():
                self._newer_came(self._newer_done.get_nowait())
            while not self._peek_done.empty():
                self._peek_seen(self._peek_done.get_nowait())
            if self._auto_until is not None and _clock() > self._auto_until:
                self._auto_over()
            now = _clock()
            due = [t for t in self._timers if t[0] <= now]
            self._timers = [t for t in self._timers if t[0] > now]
            for _, action in due:
                action()
            late = self.photos.late_run() if self.photos is not None and \
                hasattr(self.photos, "late_run") else None
            if late is not None:  # an export that answered after its wait
                self._photo_render(*late)
            for _ in range(20):
                ready = [p for p in self._pending if p[0].done()]
                if not ready:
                    break
                self._pending = [p for p in self._pending
                                 if not p[0].done()]
                for future, on_ok, on_error in ready:
                    error = future.exception()
                    try:
                        if error is None:
                            if on_ok:
                                on_ok(future.result())
                        elif on_error:
                            on_error(error)
                        else:
                            self._show_error(error)
                    except Exception as problem:  # keep the app alive
                        self._show_error(problem)
            if self.status and self.status.connected and \
                    getattr(self.adapter, "was_lost", False) is True and \
                    not self.worker.busy:
                self._mark_gone(LOST_TEXT)  # a job found DRS gone
            while not self._pictures_done.empty():
                self._pictures_came(self._pictures_done.get_nowait())
            self._want_pictures()
            if not self.busy:
                self.job_name = ""

    def wait_idle(self, timeout=10.0):
        """Pump until nothing is pending (tests and shutdown)."""
        end = _clock() + timeout
        while _clock() < end:
            self.pump()
            if not self.busy and not self._timers:
                return True
            threading.Event().wait(0.02)
        return False

    def _after(self, seconds, action):
        self._timers.append((_clock() + seconds, action))

    def _show_error(self, error):
        if isinstance(error, (AdapterError, ActionError)):
            text = str(error)
        else:  # plain words on screen; the raw error goes to the log file
            _detail("screen", error)
            text = ("The app hit an error, so this step stopped. The details "
                    "are in DRS_Companion.log.")
        self.say(text)
        if self._drs_gone and self.notice == GONE_TEXT and \
                text.startswith(UNANSWERED_STARTS + (NOT_CONNECTED_START,)):
            # A job that was already running when DRS closed: the screen
            # keeps saying to press Launch DRS (the line is in the log).
            self._connect_notice = True
            return
        self.notice = text
        self._connect_notice = False

    def save_settings(self):
        """Write the settings to config.json."""
        self._tidy_names()
        try:
            settings_logic.save_settings(self.places.config_path,
                                         self.settings)
        except OSError as error:
            self.say("The settings could not be saved (%s)." % error)

    # ----- actions --------------------------------------------------------

    # ----- photos (drs_companion.web.photos, when present) ----------------

    def _make_photos(self):
        """Return a PhotoSession wired to the worker, or None."""
        if not getattr(getattr(type(self.adapter), "photo_job", None),
                       "is_resolve_job", False):
            return None
        try:
            from drs_companion.adapter.photos import PhotoWork
            from drs_companion.web.photos import PhotoSession
        except ImportError:
            return None
        # 0.4.18: the photo export puts no color file on any photo.
        work = PhotoWork()
        work.previews_on = self.settings.photo_previews
        return PhotoSession(submit=self._photo_submit,
                            pick_files=self.pick_files,
                            pick_folder=self.pick_folder,
                            work=work,
                            on_render=self._photo_render,
                            default_folder=self._default_pictures)

    def _default_pictures(self):
        """Return ``<export folder>\\Pictures`` ("" with no export folder)."""
        folder = self.settings.export_folder
        return os.path.join(folder, PICTURES) if folder else ""

    def pictures_folder(self):
        """Return where pictures go (Photos Browse wins)."""
        if self.photos is not None:
            return self.photos.target_folder()
        return self._default_pictures()

    def _photo_render(self, run, folder):
        """Track a photo export's render; busy (and no quit) until it ends."""
        with self.lock:
            self.render_percent = 0
            self.result = None
            self._photo_following = True
            self._poll_render(run, None, path=folder, photo_run=True)

    def _photo_submit(self, job, *args, **kwargs):
        """Queue a photo job on the one worker, counted as busy."""
        with self.lock:
            if not (self.status and self.status.connected):
                raise ActionError("Resolve is not connected.")
            future = self.worker.submit(job, *args, **kwargs)
            self._submitted = getattr(self, "_submitted", 0) + 1
            self.job_name = "Photos"
            self._pending.append((future, None, lambda error: None))
            return future

    def _photo_action(self, name, args):
        if self.photos is None:
            return False, "Photos needs a Resolve check first."
        self.pump()  # hand back jobs that have ended, so they are not busy
        with self.lock:
            following = getattr(self, "_photo_following", False)
            # Ticks and Browse touch no Resolve object, so they also work
            # while a render is followed or the previews load.
            app_only = (following or self._previews) and \
                name in PHOTO_APP_ONLY and not self._photo_active
        if app_only:
            # Outside the lock: the folder picker waits for the person.
            return self.photos.handle(name, args)
        with self.lock:
            if following and name == "photo_export":
                return False, "The last photo export is still rendering; " \
                    "wait for it to finish."
            if self.busy:
                return False, "Resolve is still working (%s); wait for it " \
                    "to finish." % (self.job_name or "a job")
            self._photo_active = True
            self.job_name = "Photos"
        try:
            outcome = self.photos.handle(name, args)
        finally:
            with self.lock:
                self._photo_active = False
        if outcome[0] and name == "photo_import":
            self._recount_photos()
        return outcome

    def _recount_photos(self):
        """Read the status again after Import photos, for the photo count.

        Waited for here (on the worker), so nothing is left running that
        would refuse the next photo click; a read that fails changes
        nothing.
        """
        try:
            status = self.worker.submit("status").result(RECOUNT_SECONDS)
        except Exception:  # noqa: BLE001 - the count stays as it was
            return
        with self.lock:
            if status.connected and self.status and self.status.connected:
                self.status = status

    def _photos_state(self):
        if self.photos is None:
            return {"available": False, "noteKind": "error",
                    "note": "Needs a Resolve check first", "items": []}
        try:
            data = self.photos.state()
        except Exception as error:  # another part's bug must not stop state
            _detail("photos screen", error)
            return {"available": False, "items": [], "noteKind": "error",
                    "note": "Photos hit an error; the details are in "
                            "DRS_Companion.log."}
        silent = self.silent_text()
        if silent:
            data["note"], data["noteKind"] = silent, "error"
        data["folder"] = self.places.show(data.get("folder") or "")
        thumbs = {}
        for index, item in enumerate(data.get("items") or []):
            raw = item.get("thumb") or ""
            if raw and not raw.startswith("/api/"):
                key = "p-%d-%x" % (index, hash(raw) & 0xffffffff)
                thumbs[key] = raw
                item["thumb"] = "/api/thumb/" + key
        self._photo_thumbs = thumbs
        return data

    def action(self, name, args=None):
        """Run action ``name``; return (ok, error text or None)."""
        args = args if isinstance(args, dict) else {}
        # A DRS that does not qualify: only check again and Close
        # Companion, before anything else (photo actions included).
        # The same after such a DRS has closed or restarts, until a DRS that
        # qualifies answers (Launch DRS is allowed then too).
        with self.lock:
            if self.blocked:
                refused = name not in requirements.BLOCKED_ALLOWED and \
                    requirements.BLOCKED_REFUSED_TEXT
            else:
                refused = self._unproven and \
                    name not in requirements.UNPROVEN_ALLOWED and \
                    requirements.UNPROVEN_REFUSED_TEXT
        if refused:
            return False, refused
        kept = None
        if name in FRESH_ACTIONS:
            with self.lock:
                # Kept for any refusal raised before work started (busy, not
                # connected, nothing ticked ...); never once a job was sent.
                kept = (self.result, self.notice, self._connect_notice)
                sent = getattr(self, "_submitted", 0)
                self.result = None
                self.notice = ""
                self._connect_notice = False
        ok, error = self._act(name, args)
        if not ok and kept is not None:  # refused: put the bar back
            with self.lock:
                if getattr(self, "_submitted", 0) == sent and \
                        self.result is None and not self.notice:
                    self.result, self.notice, self._connect_notice = kept
        return ok, error

    def _act(self, name, args):
        if isinstance(name, str) and name.startswith("photo_"):
            return self._photo_action(name, args)
        handler = getattr(self, "do_" + str(name), None) \
            if isinstance(name, str) and name.isidentifier() else None
        if handler is None:
            return False, "Unknown action."
        # A picker waits for the person: it runs without the lock, so the
        # page keeps reading the state meanwhile (the handler locks itself).
        lock = _NO_LOCK if name in PICKER_ACTIONS else self.lock
        with lock:
            try:
                handler(**args)
            except TypeError as error:
                return False, "Bad request for %s (%s)." % (name, error)
            except (ActionError, AdapterError, CutListBusy, ValueError,
                    IndexError) as error:
                return False, str(error)
        return True, None

    def _need_idle(self):
        if self.busy:
            raise ActionError("Resolve is still working (%s); wait for it "
                              "to finish." % (self.job_name or "a job"))

    def _need_connected(self):
        self._need_idle()
        if not (self.status and self.status.connected):
            raise ActionError("Resolve is not connected.")

    def do_refresh(self):
        """Action refresh (the first one, before begin(), begins).

        DRS's color file folder is read again too, so a color file added
        while Companion is open is listed without a restart.
        """
        if self.held:
            raise ActionError(HELD_TEXT)
        self._need_idle()
        if self.drs_closing:
            raise ActionError(CLOSING_TEXT)
        self.luts = lut_logic.scan_luts(self.places.lut_root)
        self._match_saved_luts()
        if not self._begun:
            self.begin()
            return
        self._auto_arm = True  # "running, no answer yet" is retried
        self._retry_pictures()
        self._reconnect()

    refresh = do_refresh

    def _reconnect(self):
        """Queue a connect (callbacks use this; it never waits)."""
        self.run_job("connect", on_ok=self._connected,
                     on_error=self._connect_failed, label="Connecting")

    def _connect_failed(self, error):
        self._show_error(error)
        self._connect_notice = True  # cleared by the next good connect
        if self.blocked:
            return  # the block stays (see _keeps_block)
        self.status = Status(False, message=self.notice)

    def _keeps_block(self, status):
        """True when a connect answer must not lift the version block.

        Only an answer from a DRS that qualifies, or one saying DRS is
        not running (or is starting again), lifts it. DRS still running
        but not answering keeps it.
        """
        return self.blocked and not status.connected and \
            not getattr(status, "starting", False) and \
            getattr(status, "resolve_running", None) is not False

    def _connected(self, status):
        was_connected = bool(self.status and self.status.connected) and \
            not getattr(status, "after_lost", False)
        if getattr(status, "starting", False):
            self._auto_arm = False
            self._drs_starting()
            return
        if getattr(status, "blocked", False):
            self._drs_blocked(status)
            return
        if self._keeps_block(status):
            self._auto_arm = False
            return
        self.status = status
        if not status.connected:
            self.notice = status.message or "Resolve is not connected."
            self._connect_notice = True
            self._restart_guard(status)
            if self._auto_arm and status.resolve_running:
                # DRS is starting: keep trying quietly for a while.
                self._auto_until = _clock() + AUTO_CONNECT_SECONDS
            self._auto_arm = False
            return
        self._auto_until = None
        self._auto_arm = False
        self._drs_gone = False
        self._closed_by_us = False
        self._silent_since = None
        self._blocked_said = None
        self._unproven = False  # a DRS that qualifies answered
        if self._connect_notice:  # "not open" goes once connected
            self.notice = ""
            self._connect_notice = False
        self._list_seen(getattr(status, "project_list", False),
                        reread=False)
        restore = self._project_changed(status, was_connected)
        # With no project open yet there are no clips or presets to read.
        # DRS's blank untitled project is not read either: its empty bin
        # would clear the person's ticks and cut list.
        project = bool(status.project or getattr(status, "project_id", "")) \
            and not _blank(status)
        if project:
            self.run_job("list_clips", on_ok=self._clips_listed,
                         label="Reading clips")
            self.run_job("render_presets", on_ok=self._presets_listed,
                         label="Reading presets")
        self.run_job("installed_transitions", self.places.template_roots,
                     label="Finding transitions")
        # The render note is checked first (audit finding 5): restoring
        # the photos can make an album current, and then it cannot tell.
        if project and not self._note_looked:
            self._look_at_render_note()
        if restore and project:
            self._restore_photos()

    # ----- the render note (0.4.17, item 19) -------------------------------

    def _save_render_note(self, note):
        """Save the note of a render that has started (worker thread)."""
        render_note.write_note(self._note_folder, note)

    def _render_copy_running(self):
        """True when a look finds a hidden render copy of DRS (worker).

        Only with the real start's left-over copy reading (_look_copies);
        otherwise, or when the list cannot be read, False.
        """
        look_copies = self._look_copies
        if look_copies is None:
            return False
        look = look_copies()
        return look is not None and bool(look.copies)

    def _drop_render_note(self):
        """The render's result has been shown: its note goes."""
        render_note.remove_note(self._note_folder)

    def _look_at_render_note(self):
        """Say how the render in a note left by an earlier Companion ended.

        Once per run, at the first connect with a project open. DRS is only
        read. "Still rendering" keeps the note for the next start; every
        other answer is said once and the note goes.
        """
        self._note_looked = True
        note = render_note.read_note(self._note_folder)
        if note is None:
            return
        folder = self._note_folder

        def seen(answer):
            if answer not in (render_note.FINISHED, render_note.FAILED,
                              render_note.RENDERING):
                answer = render_note.UNKNOWN
            self.say(render_note.words(answer, note))
            if answer != render_note.RENDERING and \
                    render_note.read_note(folder) == note:
                render_note.remove_note(folder)

        def failed(error):
            _detail("check the render note", error)
            seen(render_note.UNKNOWN)
        self.run_job("check_render_note", note, on_ok=seen, on_error=failed,
                     label="Checking the last render")

    def _drs_blocked(self, status):
        """DRS answered but may not be used: show the blocked card.

        Only its product, version and Studio were read. The quiet watch
        keeps looking (no retry window, no "has not answered" words), and
        it is said in the activity list once per DRS seen.
        """
        self.status = status
        self._unproven = True
        self._auto_until = None
        self._auto_arm = False
        self._list_count, self._list_episode = 0, False
        if self._connect_notice or self.notice == PROJECT_LIST_TEXT:
            self.notice = ""  # the card says it all
            self._connect_notice = False
        seen = (status.product, status.version, status.readable,
                status.studio)
        if self._blocked_said != seen:
            self._blocked_said = seen
            self.say("Companion cannot be used with this DRS: it needs %s. "
                     "You have: %s." % (requirements.NEEDED_TEXT, status.have))

    def _project_changed(self, status, was_connected=True):
        """Start fresh on another project; True to list photos.

        Never on the first project seen, never while Resolve works (the
        next connect does it), and never for a project with no id. The
        same project after a lost connection lists its photos again (the
        old list's items belonged to the closed Resolve), without a reset.
        DRS's empty untitled project (no timeline) is not a project: going
        to it resets nothing and the project seen stays, and the photos
        are listed again when a project comes back.
        """
        key = getattr(status, "project_id", "") or ""
        if not key:
            self._handled_key = ""
            return False
        if _blank(status):
            self._handled_key = key
            self._relist = True
            return False
        self._note_name(key, status)
        if key == self._project_seen:
            self._handled_key = key
            relist = (not was_connected or self._relist) and not self.busy
            if relist:
                self._relist = False
            return relist
        if self._project_seen is not None:
            if self.busy:
                # Not marked as dealt with: the idle check asks again.
                self.say("Another project is open in Resolve; Companion "
                         "starts fresh for it once Resolve has finished.")
                return False
            self._reset_for_project()
            self.say("Another project is open (%s), so Companion "
                     "started fresh: picks, cuts, photos, timing and "
                     "transitions are back to their defaults. The export "
                     "folder, color files and render presets stay."
                     % (status.project or "no name"))
        self._project_seen = key
        self._handled_key = key
        self._relist = False
        self._ticks_for(key)
        return True

    def _note_name(self, key, status):
        """Remember project ``key``'s name and folder (see _tidy_names).

        0.4.12: also its creationDate. A date once recorded is never
        replaced: a different reading makes the record UNSURE_DATE, which
        never matches a listed date, so its notes are kept.
        """
        name = getattr(status, "project", "") or ""
        if not name:
            return
        record = {"name": name, "folder": getattr(status, "folder", "") or ""}
        read = getattr(status, "project_created", "") or ""
        old = self._names_seen.get(key) or \
            self.settings.project_names.get(key) or {}
        known = old.get("created") or ""
        if known and read and known != read:
            read = UNSURE_DATE
        created = known if known and read != UNSURE_DATE else read
        if created:
            record["created"] = created
        self._names_seen[key] = record
        if self._has_note(key) and \
                self.settings.project_names.get(key) != record:
            self.save_settings()

    def _has_note(self, key):
        """True when Companion keeps a note for project ``key``."""
        if key in self.settings.ticks_by_project:
            return True
        try:
            return key in self.adapter.own_project_ids()
        except Exception:  # noqa: BLE001 - unknown: the ticks decide
            return False

    def _tidy_names(self):
        """Keep a name record for exactly the projects with a note.

        Names seen this run are recorded once their project has a note;
        a record whose project has no note any more is dropped, so the
        records never outgrow the notes.
        """
        names = self.settings.project_names
        for key, record in self._names_seen.items():
            if self._has_note(key):
                names[key] = dict(record)
        for key in [k for k in names if not self._has_note(k)]:
            del names[key]

    def _ticks_for(self, key):
        """Show the transition ticks saved for project ``key``.

        Each project keeps its own ticks (``ticks_by_project``, written on
        every tick), so going back to a project brings them back and a
        project with none saved starts with none. A settings file with no
        id (an older copy) keeps its ticks and gives them to this project.
        """
        settings = self.settings
        saved = settings.ticks_project
        if saved == key:
            self._store_ticks()
            return
        after_delete, self._ticks_unowned = self._ticks_unowned, False
        if saved is None:
            settings.ticks_project = key
            mine = settings.ticks_by_project.get(key) or {}
            if mine.get("builtins") or mine.get("extra"):
                # This project's own saved ticks always come back; ticks
                # shown meanwhile (for example on DRS's blank project after
                # a delete) never replace them.
                settings.ticked_builtins = list(mine.get("builtins") or [])
                settings.ticked_extra = list(mine.get("extra") or [])
                self.say("Brought back the transitions selected for this "
                         "project.")
            elif after_delete:
                # Ticks made with no project open belong to none: a
                # project with none saved starts with none.
                settings.ticked_builtins, settings.ticked_extra = [], []
            else:
                self._store_ticks()
            self.save_settings()
            return
        had = bool(settings.ticked_builtins or settings.ticked_extra or
                   settings.ticks_by_project.get(saved, {}).get("builtins")
                   or settings.ticks_by_project.get(saved, {}).get("extra"))
        mine = settings.ticks_by_project.get(key) or {}
        settings.ticked_builtins = list(mine.get("builtins") or [])
        settings.ticked_extra = list(mine.get("extra") or [])
        settings.ticks_project = key
        if settings.ticked_builtins or settings.ticked_extra:
            self.say("Brought back the transitions selected for this project.")
        elif had:
            self.say("No transitions were selected for this project yet, "
                     "so none are selected.")
        self.save_settings()

    def _store_ticks(self):
        """Remember the shown ticks as the current project's own."""
        settings = self.settings
        key = settings.ticks_project
        if not key:
            return
        if settings.ticked_builtins or settings.ticked_extra:
            settings.ticks_by_project[key] = {
                "builtins": list(settings.ticked_builtins),
                "extra": list(settings.ticked_extra)}
        else:
            settings.ticks_by_project.pop(key, None)

    def _reset_for_project(self):
        """Clear this project's work and put the choices back."""
        self.ticks, self.facts = {}, []
        self._forget_pictures()
        self._pictures_project = None
        self.plan = self.selected = None
        self._plan_project = self._plan_name = None
        self.finishing = {k: False for k in FINISH_KEYS}
        self.finishing.update(title="")
        self.talk["alsoRender"] = False
        self.result = None
        self.name_in_use = None
        settings_logic.reset_choices(self.settings)
        self._match_saved_luts()
        self.save_settings()
        if self.photos is not None:
            self.photos.clear()

    def _match_saved_luts(self):
        """Use the listed spelling of each saved color file that is found.

        A saved color file that is not in the list (for example while
        DRS's color file folder cannot be read) is kept as it is, so it is
        not lost; it is simply not used until it is listed again.
        """
        chosen = lut_logic.choose_lut(self.luts, self.settings.lut)
        if chosen is not None:
            self.settings.lut = chosen.relative

    # ----- photo lists filled by jobs --------------------

    def _restore_photos(self):
        """List the project's newest own import album, none ticked."""
        if self.photos is None:
            return
        self.run_job("photo_job", self.photos.work.restore_latest,
                     on_ok=self._photos_restored,
                     on_error=lambda error: self.say(
                         "The photo list could not be read back (%s)."
                         % error),
                     label="Reading photo albums")

    def _photos_restored(self, found):
        self.photos.fill(found)
        if found:
            self._load_previews()

    def _photos_adopted(self, found):
        self.photos.add(found)
        self.say(self.photos.note)
        if found:
            self._load_previews()

    def _photos_not_adopted(self, error):
        text = "The photos were imported, but Companion could not make " \
            "their photo album: %s" % error
        self.say(text)
        self.photos.failed(text)

    def _load_previews(self):
        """Ask for the photo previews as a job of their own."""
        self._previews = True

        def done(pictures):
            self._previews = False
            self.photos.set_thumbs(pictures)

        def failed(error):
            self._previews = False
            self.say("Resolve gave no photo previews (%s)." % error)
        self.run_job("photo_job", self.photos.work.thumbnails, on_ok=done,
                     on_error=failed, label="Loading photo previews")

    def _clips_listed(self, facts):
        project = getattr(self.status, "project_id", "") if self.status \
            else ""
        if project != self._pictures_project:
            self._forget_pictures()  # another project's clips
            self._pictures_project = project
        self._pictures_spent = 0.0  # each listing gets its own time
        self.facts = list(facts)
        self.ticks = {f.uid: self.ticks.get(f.uid, False) for f in facts}
        cut_list = self.cut_list
        project = self.status.project if self.status else None
        if cut_list is not None and not cut_list.locked and project and \
                self._plan_project and project != self._plan_project:
            # Another project is open: the old cuts' clips are not in it, so
            # they cannot be built here. (Another bin of the same project
            # keeps the list: the clip list is the current bin only.)
            self.plan = None
            self.selected = None
            self._plan_project = None
            if cut_list.cuts:
                self.say("The cut list was cleared: it was planned in the "
                         "project %s. Press Plan cuts." % self._plan_name)

    def _presets_listed(self, presets):
        if lut_logic.album_presets_only(presets):
            # A photo album is current: Resolve lists only its 8 photo
            # presets. Nothing is sent to find out more; the render checks
            # the preset again once the crash guard has cleared the album.
            keep = self.settings.render_preset
            if not keep:
                self.say("A photo album is current in Resolve, so its video "
                         "render presets cannot be read now. No render "
                         "preset is chosen; press Refresh once the album is "
                         "cleared, then choose one.")
                return
            if keep not in self.presets:
                self.presets = list(self.presets) + [keep]
            self.say("A photo album is current in Resolve, so its video "
                     "render presets cannot be read now; the app keeps %s "
                     "and checks it again before it renders." % keep)
            return
        self.presets = list(presets)
        saved = self.settings.render_preset
        chosen = lut_logic.choose_preset(presets, saved)
        if not saved:
            self.say("No render preset is chosen; choose one under Color "
                     "and export.")
        elif chosen is None:
            self.say("The render preset %s is not in Resolve; choose one."
                     % saved)

    def do_launch_resolve(self, confirm=False):
        """Action launch_resolve.

        0.4.17: a left-over render helper that may still be writing a
        video is not ended and DRS is not started (with the helper there
        DRS would not answer). ``confirm``: the person answered Yes to
        LEFTOVER_ASK, so it is ended anyway.
        """
        if self.drs_closing:
            raise ActionError(CLOSING_TEXT)
        confirm = _switch_on(confirm)
        try:
            running = self.adapter.resolve_process_running()
        except Exception:  # noqa: BLE001 - unknown: go ahead as before
            running = None
        if running:
            # A second copy would only get in the way of the first.
            raise ActionError(ALREADY_RUNNING_TEXT)
        if running is False and self._end_helpers is not None:
            # A left-over render helper stops the new DRS's script
            # link (seen on real DRS), so it goes first.
            try:
                outcome = self._end_helpers(force=True) if confirm \
                    else self._end_helpers()
            except Exception:  # noqa: BLE001 - DRS starts anyway
                outcome = None
            ended, held, unsure = end_outcome(outcome)
            if held and confirm:
                raise ActionError(LEFTOVER_NOT_ENDED_TEXT)
            if held:
                self._leftover_launch = True
                raise ActionError(LEFTOVER_LAUNCH_TEXT)
            if unsure and not confirm:
                raise ActionError(LEFTOVER_CHECKING_TEXT)
            if confirm and ended:
                self.say(LEFTOVER_ENDED_TEXT)
        self._leftover_launch = False
        self.adapter.launch_resolve()
        # Companion connects by itself once DRS answers.
        self._auto_until = _clock() + AUTO_CONNECT_SECONDS

    def do_end_leftover(self):
        """Action end_leftover: Yes to LEFTOVER_ASK while DRS already runs.

        DRS is not started again: the start-up check ends the older render
        copy it waits on at its next look (and then waits as after any
        ending), so a connect is queued for that look.
        """
        if self._allow_copies is None or not self._copy_held():
            raise ActionError("No hidden render copy of DRS is waiting to "
                              "be ended.")
        try:
            can_end = self._allow_copies()
        except Exception:  # noqa: BLE001 - none could be allowed
            can_end = 0
        if not can_end:
            # Audit finding 3: unreadable, or no handle on it.
            raise ActionError(LEFTOVER_CANNOT_END_TEXT)
        self.say(LEFTOVER_ENDING_TEXT)
        if not self.busy:
            self._reconnect()

    def _copy_held(self):
        """True when the start-up check holds back an older render copy."""
        check = getattr(self.adapter, "_ready_check", None)
        return getattr(check, "copy_held", False) is True

    # ----- Close DRS -------------------------------------------------

    def do_close_resolve(self):
        """Action close_resolve: save the open project, then close DRS."""
        self._need_connected()
        # Only what DRS's crash record gains from here counts (and only
        # when DRS may be force-ended at all).
        crash = self._crash_check if self._force_end is not None else None
        try:
            self._crash_base = crash.baseline() if crash else None
        except Exception:  # noqa: BLE001 - doubt: the full wait
            self._crash_base = None
        drop = getattr(getattr(self.photos, "work", None), "drop_links",
                       None)
        self.run_job("close_resolve", before_quit=drop,
                     on_ok=self._drs_closed, on_error=self._close_refused,
                     label="Closing DRS")

    def _drs_closed(self, status):
        """DRS was asked to close: clear this session's work, watch it go.

        The choices are not reset and nothing is saved. The project seen
        is kept: DRS's blank untitled project after a Launch is not a
        project, and another real project afterwards starts fresh.
        """
        self.status = status
        self.notice = status.message
        self._connect_notice = True
        self.ticks = {uid: False for uid in self.ticks}
        self.plan = self.selected = None
        self._plan_project = self._plan_name = None
        self.finishing = {k: False for k in FINISH_KEYS}
        self.finishing.update(title="")
        self._relist = True
        self._closed_by_us = True
        self._silent_since = None
        self.drs_closing = True
        self._watch_exit()

    def _close_refused(self, error):
        """Show why DRS was not closed, then read the link again."""
        self._show_error(error)
        self.run_job("status", on_ok=self._set_status, label="Refreshing")

    def _watch_exit(self):
        """Ask whether DRS is still running, off the lock and the worker.

        After EXIT_WAIT_SECONDS a DRS that has not gone is force-ended (the
        same way End DRS does it) and given FORCE_WAIT_SECONDS to go; the
        answer is "gone", "ended" (force-ended) or "late" (still there).
        A crash record DRS writes during this close ends the wait sooner
        (crashed below); any doubt about it keeps the full wait.
        """
        adapter, stopping, done = self.adapter, self.stopping, self._exit_done
        force_end = self._force_end
        end_helpers = getattr(self, "_end_helpers", None)
        # 0.4.17: render copies are read on every look, so whether one is
        # still writing is known once DRS has gone. One that may be is
        # left, and the answer is "left" (or "ended-left" after a
        # force-end, which spares it too).
        look_copies = getattr(self, "_look_copies", None)
        crash = getattr(self, "_crash_check", None)
        base = getattr(self, "_crash_base", None)
        if force_end is None or base is None:
            crash = None
        seen = {"at": None, "dumps": None}

        def running():
            try:
                return adapter.resolve_process_running()
            except Exception:  # an unknown answer: keep watching
                return None

        def crashed(now):
            """True when DRS's crash record says to end it now."""
            nonlocal crash
            if crash is None:
                return False
            try:
                found = crash.look(base)
            except Exception:  # noqa: BLE001 - doubt
                found = None
            if found is None:
                crash = None  # doubt: the full wait from here on
                return False
            marker, dumps = found
            if seen["at"] is None:
                if not marker:
                    return False
                seen["at"] = now
                self._crash_noted = True
            before, seen["dumps"] = seen["dumps"], dumps
            if now - seen["at"] < CRASH_MIN_SECONDS:
                return False
            if not dumps:
                return now - seen["at"] >= CRASH_NO_DUMP_SECONDS
            # Every new dump the same size, not empty, two looks in a row.
            return dumps == before and all(dumps.values())

        def look():
            if look_copies is not None:
                try:
                    look_copies()
                except Exception:  # noqa: BLE001 - read again next time
                    pass

        def left():
            """End idle render copies; True when one may still write."""
            if end_helpers is None:
                return False
            try:
                _, held, unsure = end_outcome(end_helpers())
            except Exception:  # noqa: BLE001 - it stays
                return False
            return bool(held or unsure)

        def spared():
            """True when the force-end left a render copy that may write."""
            if look_copies is None:
                return False
            try:
                found = look_copies()
            except Exception:  # noqa: BLE001 - not known
                return False
            return any(getattr(c, "state", None) != connection.IDLE
                       for c in getattr(found, "copies", None) or ())

        def watch():
            end = _clock() + EXIT_WAIT_SECONDS
            while not stopping.wait(EXIT_POLL_SECONDS):
                look()
                if running() is False:
                    done.put("left" if left() else "gone")
                    return
                now = _clock()
                if now >= end or crashed(now):
                    break
            else:
                return  # Companion is closing
            if force_end is None:
                done.put("late")
                return
            try:
                force_end()
            except Exception:  # noqa: BLE001 - checked by the look below
                pass
            end = _clock() + FORCE_WAIT_SECONDS
            while not stopping.wait(EXIT_POLL_SECONDS):
                if running() is False:
                    done.put("ended-left" if spared() else "ended")
                    return
                if _clock() >= end:
                    break
            else:
                return
            done.put("late")
        threading.Thread(target=watch, daemon=True,
                         name="drs-exit-watch").start()

    def _exit_seen(self, answer):
        """Take the exit watch's answer (inside pump)."""
        self.drs_closing = False
        if self._crash_noted:
            self._crash_noted = False
            self.say(CRASH_SEEN_TEXT)
        if answer in ("gone", "ended", "left", "ended-left"):
            ended = answer.startswith("ended")
            self.say(EXIT_ENDED_TEXT if ended
                     else "DaVinci Resolve has closed.")
            self._drs_gone = True
            if answer.endswith("left"):
                # 0.4.17: a render copy may still be writing; it was left.
                self.say(LEFTOVER_CLOSED_TEXT)
                if not (self.status and self.status.connected):
                    self.notice = LEFTOVER_CLOSED_TEXT
                    self._connect_notice = True
            elif not (self.status and self.status.connected):
                self.notice = GONE_TEXT  # says to press Launch DRS
                self._connect_notice = True
        else:
            self.say(EXIT_LATE_TEXT)
            self.notice = EXIT_LATE_TEXT
            self._connect_notice = False

    def _restart_guard(self, status):
        """Add the restart guard's words to a long silence after a close."""
        if not (self._closed_by_us and status.resolve_running):
            self._silent_since = None
            return
        if self._silent_since is None:
            self._silent_since = _clock()
        elif _clock() - self._silent_since >= RESTART_GUARD_SECONDS:
            self.notice = "%s %s" % (self.notice, RESTART_GUARD_TEXT)

    def _close_overdue(self):
        """True when the only work is a close_resolve past its wait."""
        worker = self.worker
        started = getattr(worker, "job_started", None)
        if getattr(worker, "current_job", None) != "close_resolve" or \
                started is None or \
                _clock() - started < CLOSE_WAIT_SECONDS:
            return False
        if getattr(self, "_photo_active", False) or \
                getattr(self, "_photo_following", False):
            return False
        return all(f.running() or f.done() for f, _, _ in self._pending)

    def do_new_project(self, name=""):
        """Action new_project."""
        self._need_connected()
        name = str(name).strip()
        if not name:
            raise ActionError("Type a name for the new project.")
        self.name_in_use = None

        def failed(error):
            if "already" in str(error).lower() or "in use" in str(error):
                self.name_in_use = {"name": name, "free": name + " 2"}
            self._show_error(error)
        def made(_):
            # A new project starts fresh now; the connect after it then
            # counts as a first connect, so it is not reset twice.
            self._reset_for_project()
            self._project_seen = None
            self._reconnect()
        self.run_job("create_project", name, on_ok=made,
                     on_error=failed, label="Creating project")

    # ----- the Projects list ----------------------------------------------

    def _need_projects_ok(self):
        """Refuse unless DRS is connected, idle and not closing."""
        self._need_connected()
        if self.drs_closing:
            raise ActionError(CLOSING_TEXT)

    def do_list_projects(self):
        """Action list_projects: show the Projects list (read again)."""
        self._need_projects_ok()
        self._projects_shown = True
        self._list_projects()

    def _list_projects(self):
        self.run_job("list_projects", on_ok=self._projects_listed,
                     on_error=self._show_error, label="Reading projects")

    def _projects_listed(self, found):
        self._list_version += 1
        self._project_list = dict(found, version=self._list_version)

    def do_close_projects(self):
        """Action close_projects: hide the Projects list."""
        self._projects_shown = False

    def _listed_names(self, names, version):
        """Return (names, listing) if they match the shown list; or raise.

        Exactly the names shown, compared exactly, from the latest listing
        (its number), with no repeats.
        """
        listing = self._project_list
        if listing is None or not self._projects_shown:
            raise ActionError("Open Projects first; nothing was changed.")
        if type(version) is not int or version != listing["version"]:
            raise ActionError("The project list has changed since it was "
                              "shown; nothing was changed. Look at the list "
                              "again.")
        if not isinstance(names, list) or not names or \
                not all(type(n) is str for n in names) or \
                len(set(names)) != len(names):
            raise ActionError("Select the projects first; nothing was "
                              "changed.")
        unknown = [n for n in names if n not in listing["names"]]
        if unknown:
            raise ActionError("%s is not in the project list; nothing was "
                              "changed." % unknown[0])
        return list(names), listing

    def do_delete_projects(self, names=None, version=None):
        """Action delete_projects: delete exactly the ticked projects.

        DRS keeps no copy; the page has asked once, naming them. Refused
        while DRS builds or renders, and for any name or listing that is
        not the latest one shown.
        """
        self._need_projects_ok()
        names, listing = self._listed_names(names, version)
        folder = listing["folder"]
        created = listing.get("created") or {}
        # 0.4.12: a record counts only with the very creationDate listed
        # (the adapter checks DRS still gives it); a record with no date
        # (an older file) or an unsure one keeps its notes.
        forget = {}
        for key, record in self.settings.project_names.items():
            name = record.get("name")
            if record.get("folder") == folder and name in names and \
                    created.get(name) and \
                    record.get("created") == created.get(name):
                forget.setdefault(name, []).append(key)
        self._project_list = None  # one delete per listing

        def done(result):
            self._projects_deleted(result)
            self._list_projects()
            self._reconnect()

        def failed(error):
            self._show_error(error)
            self._list_projects()
            self._reconnect()
        self.run_job("delete_projects", names, folder, forget,
                     {n: created.get(n) for n in names}, on_ok=done,
                     on_error=failed, label="Deleting projects")

    def _projects_deleted(self, result):
        """Forget the deleted projects' notes; start fresh if one was open."""
        settings = self.settings
        forgotten = set(result.get("forgotten_ids") or ())
        for key in forgotten:
            settings.ticks_by_project.pop(key, None)
            settings.project_names.pop(key, None)
            self._names_seen.pop(key, None)
        if result.get("closed") and \
                result.get("closed_name") in (result.get("deleted") or ()):
            # DRS now shows a blank untitled project, which on its own
            # keeps picks and cuts: so the deleted project's are cleared
            # here, and the next real project counts as the first. A
            # project closed but not deleted still exists: its work stays.
            self._reset_for_project()
            self._project_seen = None
            self._plan_project_id = None
            settings.ticks_project = None
            settings.ticked_builtins, settings.ticked_extra = [], []
            self._ticks_unowned = True
        elif settings.ticks_project in forgotten:
            settings.ticks_project = None
            settings.ticked_builtins, settings.ticked_extra = [], []
        self.save_settings()
        parts = []
        if result.get("deleted"):
            parts.append("Deleted from DRS: %s." % ", ".join(
                result["deleted"]))
        if result.get("missing"):
            parts.append("No longer in the project folder, so not deleted: "
                         "%s." % ", ".join(result["missing"]))
        for _, why in result.get("failed") or ():
            parts.append(why)
        text = " ".join(parts) or "No project was deleted."
        self.say(text)
        if result.get("failed") or result.get("missing"):
            self.notice = text
            self._connect_notice = False

    def do_open_project(self, name=None, version=None):
        """Action open_project: save the open project, open ``name``."""
        self._need_projects_ok()
        names, listing = self._listed_names([name], version)

        def done(_):
            self._projects_shown = False
            self._reconnect()

        def failed(error):
            # DRS may have closed the old project before failing.
            self._show_error(error)
            self._reconnect()
        created = listing.get("created") or {}
        self.run_job("open_project", names[0], listing["folder"],
                     {names[0]: created.get(names[0])},
                     on_ok=done, on_error=failed, label="Opening project")

    def _projects_state(self):
        """The Projects list for the page, or None while it is hidden.

        Hidden too while DRS may not be used: nothing in it would work.
        """
        if not self._projects_shown or self.blocked:
            return None
        listing = self._project_list
        if listing is None:
            return {"loading": True, "names": []}
        return {"version": listing["version"], "folder": listing["folder"],
                "names": list(listing["names"]), "open": listing["open"],
                "openSaved": bool(listing["open_saved"])}

    def do_import_folder(self):
        """Action import_folder (the picker runs without the lock).

        The folder box starts where the last import was picked (its
        nearest existing parent if it has gone, else Downloads). The
        folder is looked for outside the lock: a path on a drive that is
        not there can take a moment to answer.
        """
        with self.lock:
            self._need_connected()
            remembered = self.settings.last_import_folder
        start = _existing_folder(remembered) or self.places.downloads
        folder = self.pick_folder(start)
        if folder:
            with self.lock:
                self._need_connected()
                self.settings.last_import_folder = folder
                self.save_settings()
                self.run_job("import_folder", folder,
                             on_ok=self._folder_imported,
                             label="Importing")

    def _folder_imported(self, result):
        """Re-read DRS, then make the photos' album as a later job.

        Runs inside pump(): it only queues jobs and never waits, so the
        photos are not imported twice and nothing blocks the lock.
        """
        self._reconnect()
        photos = tuple(getattr(result, "photos", ()) or ())
        if photos and self.photos is not None:
            self.run_job("photo_job", self.photos.work.adopt, photos,
                         on_ok=self._photos_adopted,
                         on_error=self._photos_not_adopted,
                         label="Making the photo album")

    def do_browse_export_folder(self):
        """Action browse_export_folder (the picker runs without the lock)."""
        with self.lock:
            start = self.settings.export_folder
        chosen = self.pick_folder(start)
        if chosen:
            result = paths.ensure_folder(chosen)
            if not result.ok:
                raise ActionError(result.message)
            with self.lock:
                self.settings.export_folder = chosen
                self.save_settings()

    def do_set_clip(self, id, picked):
        """Action set_clip."""
        if id not in self.ticks:
            raise ActionError("There is no such clip.")
        self.ticks[id] = bool(picked)

    def do_auto_pick(self):
        """Action auto_pick."""
        best = clip_logic.auto_pick(self.facts, self.settings.handle_frames)
        for uid in self.ticks:
            self.ticks[uid] = uid in best
        names = [f.name for f in self.facts if f.uid in best]
        self.say("Auto-picked %s." % " and ".join(names))

    def do_set_timing(self, total=None, cuts=None, spare=None):
        """Action set_timing."""
        if total is not None:
            self.settings.max_total_seconds = _whole(total, MIN_TARGET_SECONDS,
                                                   MAX_TARGET_SECONDS)
        if cuts is not None:
            self.settings.auto_cuts = _whole(cuts, 1, 99)
        if spare is not None:
            self.settings.handle_frames = _whole(spare, 0, 500)
        self.save_settings()

    def do_set_transition(self, name, on):
        """Action set_transition (the name is matched ignoring case)."""
        ref = find_transition(str(name), self.adapter.installed)
        if ref is None:
            raise ActionError("There is no such transition.")
        if on and not self.adapter.registry.is_working(ref):
            # Refused, and the saved tick is left as it is.
            raise ActionError("%s does not work in DRS; it cannot be "
                              "selected until Companion is started again."
                              % ref.name)
        name = ref.name  # the shipped or installed spelling is stored
        target = self.settings.ticked_builtins if ref in BUILT_INS else \
            self.settings.ticked_extra
        if on and name not in target:
            target.append(name)
        elif not on and name in target:
            target.remove(name)
        self._store_ticks()
        self.save_settings()

    def do_set_transition_range(self, min, max):
        """Action set_transition_range."""
        low, high = _whole(min, 1, 250), _whole(max, 1, 250)
        if low > high:
            raise ActionError("Transition lengths must be whole frames, "
                              "shortest no longer than longest.")
        self.settings.transition_min = low
        self.settings.transition_max = high
        self.save_settings()

    def _lut_shown(self, shown):
        """Return the listed color file shown as ``shown``, or None."""
        names = lut_logic.shown_names(self.luts)
        return next((e for e in self.luts if names[e.relative] == shown),
                    None)

    def do_set_lut(self, lut):
        """Action set_lut."""
        entry = self._lut_shown(lut)
        self.settings.lut = entry.relative if entry else None
        self.save_settings()

    def do_set_preset(self, preset):
        """Action set_preset."""
        self.settings.render_preset = preset if preset in self.presets \
            else None
        self.save_settings()

    def do_set_photo_previews(self, on):
        """Action set_photo_previews: show each photo's own picture, or not.

        The pictures are read from the photo files (DRS is never asked).
        Off: names only. Switched on again, the listed photos are read.
        """
        on = _switch_on(on)
        self.settings.photo_previews = on
        self.save_settings()
        if self.photos is None:
            return
        self.photos.work.previews_on = on
        if not on:
            for item in self.photos.items:
                item["thumb"] = ""
        elif self.photos.items and self.status and \
                self.status.connected and not self.busy:
            self.photos.work.reset_pictures()
            self._load_previews()

    def do_set_still_preset(self, preset):
        """Action set_still_preset: the render preset for the still."""
        self.settings.still_preset = preset if preset in self.presets \
            else None
        self.save_settings()

    def do_set_finishing(self, key, value):
        """Action set_finishing."""
        if key not in FINISH_KEYS:
            raise ActionError("There is no such finishing option.")
        self.finishing[key] = value if key == "title" else _switch_on(value)

    def do_set_source(self, source):
        """Action set_source."""
        self.settings.cut_mode = "marked" if source == "marked" \
            else "automatic"
        self.save_settings()

    # ----- cut list -------------------------------------------------------

    @property
    def cut_list(self):
        """Return the current cut list, or None."""
        return self.plan.cut_list if self.plan else None

    def limits(self):
        """Return the limits for the current cut list."""
        if self.cut_list is None:
            return None
        return self.adapter.limits_for(self.cut_list, self.settings)

    def available(self):
        """Return the transitions that can still be chosen."""
        return set(self.adapter.available_transitions())

    def do_plan_cuts(self, confirm=False):
        """Action plan_cuts."""
        self._need_connected()
        uids = [f.uid for f in self.facts if self.ticks.get(f.uid)]
        if not rules.plan_enabled(len(uids), False, True):
            raise ActionError("Select the clips to cut first.")
        if rules.must_ask_before_replan(self.cut_list) and not confirm:
            raise ActionError("You changed the cut list by hand. Planning "
                              "again replaces it.")
        # Each run has its own stop event, so a Stop ends only this run
        # (one pressed before the job starts still stops it).
        cancel = threading.Event()
        self.run_job("plan_cuts", self.settings.cut_mode, uids,
                     self.settings, ffmpeg=self.ffmpeg, cancel=cancel,
                     on_ok=lambda plan: self._planned(plan, cancel),
                     on_error=lambda error: self._plan_failed(error, cancel),
                     label="Planning cuts")
        self._plan_cancel = cancel

    def do_stop_planning(self):
        """Action stop_planning: end this Plan cuts (allowed while busy).

        The video reading stops, no new cuts are planned and the cut list
        stays as it was.
        """
        cancel = self._plan_cancel
        if cancel is None or cancel.is_set():
            raise ActionError("Plan cuts is not running, so there is "
                              "nothing to stop.")
        cancel.set()
        self.say("Stopping Plan cuts.")

    def _plan_failed(self, error, cancel):
        if self._plan_cancel is cancel:
            self._plan_cancel = None
        self._show_error(error)

    def _planned(self, plan, cancel=None):
        if cancel is not None and self._plan_cancel is cancel:
            self._plan_cancel = None
        if self.stopping.is_set():
            return  # Companion is closing: a plan that lands late is dropped
        if cancel is not None and cancel.is_set():
            # Stop was pressed as the plan was finishing: it is dropped.
            self.say(PLAN_STOPPED_TEXT)
            return
        self.plan = plan
        self._plan_project = self.status.project if self.status else None
        self._plan_project_id = getattr(self.status, "project_id", "") or \
            None
        self._plan_name = self._plan_project
        self.selected = 0 if plan.cut_list.cuts else None
        if plan.cut_list.cuts:
            self._hold_list("cut_pictures", plan.cut_list, CUT_PICTURE_WIDTH,
                            label="Loading pictures")

    def _hold_list(self, job, *args, on_ok=None, label=""):
        """Run a job that fills the cut list, locking it until done."""
        cut_list = self.cut_list
        cut_list.locked = True

        def finish(value, ok=True):
            cut_list.locked = False
            self.thumb_version += 1
            if ok and on_ok:
                on_ok(value)

        def failed(error):
            finish(None, ok=False)
            self.render_percent = None
            self._show_error(error)
            self.result = {"kind": "stopped", "title": "Stopped",
                           "text": str(error), "path": ""}
        return self.run_job(job, *args, on_ok=finish, on_error=failed,
                            label=label)

    def _cut(self, index):
        cut_list = self.cut_list
        if cut_list is None:
            raise ActionError("No cuts planned yet.")
        index = int(index)
        if not 0 <= index < len(cut_list.cuts):
            raise ActionError("There is no such cut.")
        return cut_list, index

    def do_select_cut(self, index):
        """Action select_cut."""
        _, index = self._cut(index)
        self.selected = index

    def do_move_cut(self, index, delta):
        """Action move_cut."""
        cut_list, index = self._cut(index)
        cut_list.move(index, int(delta))
        self.selected = index + int(delta)

    def do_remove_cut(self, index):
        """Action remove_cut."""
        cut_list, index = self._cut(index)
        cut_list.remove(index)
        if not cut_list.cuts:
            self.selected = None
        elif self.selected is not None:
            self.selected = min(self.selected, len(cut_list.cuts) - 1)

    def do_trim_cut(self, index, start=None, end=None):
        """Action trim_cut."""
        cut_list, index = self._cut(index)
        cut = cut_list.cuts[index]
        cut_list.trim(index, start=_frame(start, cut.fps),
                      end=_frame(end, cut.fps))

    def do_slide_cut(self, index, direction):
        """Action slide_cut."""
        cut_list, index = self._cut(index)
        cut = cut_list.cuts[index]
        step = SLIDE_FRAMES if int(direction) > 0 else -SLIDE_FRAMES
        spare = self.settings.handle_frames
        start = cut.start + step
        if start < spare or start + cut.length > cut.clip_frames - spare:
            raise ActionError("That cut cannot slide further inside its "
                              "clip's spare frames.")
        cut_list.trim(index, start=start, end=start + cut.length)

    def do_set_cut_transition(self, index, name=None, frames=None):
        """Action set_cut_transition."""
        cut_list = self.cut_list
        if cut_list is None or not 0 <= int(index) < len(cut_list.joins):
            raise ActionError("There is no such gap between cuts.")
        index = int(index)
        join = cut_list.joins[index]
        ref = None if name in (None, "", "None") else find_transition(
            name, self.adapter.installed)
        if name not in (None, "", "None") and ref is None:
            raise ActionError("There is no such transition.")
        limits = self.limits()
        if frames is None:
            frames = join.frames or (limits.trans_min + limits.trans_max) // 2
        cut_list.set_join(index, ref, int(frames), self.available())

    def do_build(self, render=False, edits=None):
        """Build exactly the cut list shown, after typed edits.

        ``edits`` are values typed but not yet sent, as
        [{"name": "trim_cut"|"set_cut_transition", "args": {..}}]; if one
        cannot be used, nothing is built.
        """
        self._need_connected()
        render = _switch_on(render)
        if self.cut_list is None:
            raise ActionError("Plan the cuts first; nothing was built.")
        if self.cut_list.locked:
            raise ActionError("The cut list is busy; wait for it.")
        if render and not self.settings.render_preset:
            raise ActionError("No render preset is chosen; choose one under "
                              "Color and export. Nothing was built.")
        for edit in edits or ():
            try:
                name = edit["name"]
                if name not in ("trim_cut", "set_cut_transition"):
                    raise ValueError("%s is not a typed value" % name)
                getattr(self, "do_" + name)(**(edit.get("args") or {}))
            except (ActionError, ValueError, IndexError, KeyError, TypeError,
                    CutListBusy) as error:
                raise ActionError("A typed value could not be used (%s); "
                                  "nothing was built." % error) from None
        if not rules.build_enabled(self.cut_list, self.limits(),
                                   self.available(), False, True):
            raise ActionError("Fix the flagged cuts first; nothing was "
                              "built.")
        lut = self._drone_lut()
        self._render_asked = render
        if render and self._finish_options():
            render = False  # build.render starts at once; finish comes first
        options = BuildOptions(limits=self.limits(), lut=lut,
                               render=render,
                               preset=self.settings.render_preset,
                               output_folder=self.settings.export_folder,
                               project_id=self._plan_project_id)
        self.result = None
        self.render_percent = 0 if render else None
        self._hold_list("build", self.cut_list, options, on_ok=self._built,
                        label="Rendering" if render else "Building")

    def _drone_lut(self):
        """Return the chosen color file (a LutEntry), or None for none.

        A saved color file that is not listed is looked for once more;
        if it is still missing the build is refused, never skipped.
        """
        saved = self.settings.lut
        if not saved:
            return None
        lut = lut_logic.choose_lut(self.luts, saved)
        if lut is None:
            self.luts = lut_logic.scan_luts(self.places.lut_root)
            self._match_saved_luts()
            lut = lut_logic.choose_lut(self.luts, saved)
        if lut is None:
            raise ActionError(
                "The chosen color file (LUT) %s cannot be found right now, "
                "so nothing was built. Try again once it is back, or choose "
                "another color file or None." % _lut_name(saved))
        return lut

    def _timeline_text(self, name):
        """Return "New timeline: name", saying when no color file went on."""
        text = "New timeline: %s" % name
        if not self.settings.lut:
            text += " (no color file was applied)"
        return text

    def _built(self, result):
        self.run_job("status", on_ok=self._set_status, label="Refreshing")
        report = getattr(result, "report", None)
        problem = report.incomplete_message() if report is not None else None
        if problem:
            self.render_percent = None
            self.say(problem)
            self.result = {"kind": "stopped", "title": "Timeline incomplete",
                           "text": problem, "path": ""}
        elif self._finish_options():
            self._run_finishing(result)
        elif result.job_id:
            text = self._timeline_text(result.timeline_name)
            self._after(PROGRESS_SECONDS,
                        lambda: self._poll_render(result.job_id,
                                                  result.timeline_name,
                                                  done_text=text))
        else:
            self.render_percent = None
            self.result = {"kind": "done", "title": "Timeline built",
                           "text": self._timeline_text(result.timeline_name),
                           "path": ""}

    # ----- finishing (drs_companion.adapter.finishing) --------------------

    def finishing_available(self):
        """Return True when finishing can run on the worker thread."""
        return _finishing_module() is not None and getattr(
            getattr(type(self.adapter), "photo_job", None),
            "is_resolve_job", False)

    def _finish_options(self, keys=DRONE_FINISH):
        """Return the finishing options asked for, or {} when none.

        ``keys`` are the options of the build that asks (DRONE_FINISH).
        """
        if not self.finishing_available():
            return {}
        f = self.finishing
        options = {"steady": f["steady"], "auto_color": f["auto_color"],
                   "title": f["title"] if f["title_on"] else ""}
        options = {k: v for k, v in options.items() if k in keys}
        return options if any(options.values()) else {}

    def _run_finishing(self, built, keys=DRONE_FINISH):
        """Run finish() on the one worker thread, on the new timeline."""
        module = _finishing_module()
        adapter, options = self.adapter, self._finish_options(keys)
        name = built.timeline_name

        def work(_resolve, _project):
            return module.finish(adapter, name, options)

        def finished(outcome):
            self.render_percent = None
            lines = ["%s: %s%s" % (STEP_WORDS.get(s.name, s.name),
                                   OUTCOME_TEXT.get(s.outcome, s.outcome),
                                   " (%s)" % s.detail if s.detail else "")
                     for s in outcome.steps]
            for line in lines:
                self.say("Finishing " + line)
            failed = any(s.outcome == "failed" for s in outcome.steps)
            text = "%s. %s" % (self._timeline_text(name), "; ".join(lines))
            if built.job_id is None and self._render_asked:
                if failed:  # no render of a timeline finishing left wrong
                    text += (". Nothing was rendered because a finishing "
                             "step failed; render it in Resolve once fixed.")
                else:
                    self._render_finished(name, text)
                    return
            self.result = {"kind": "stopped" if failed else "done",
                           "title": "Finishing had problems" if failed
                           else "Timeline built and finished",
                           "text": text, "path": ""}

        def failed(error):
            self.render_percent = None
            self._show_error(error)
            self.result = {"kind": "stopped", "title": "Finishing stopped",
                           "text": "New timeline %s was built; finishing "
                           "stopped: %s" % (name, error), "path": ""}
        self.run_job("photo_job", work, on_ok=finished, on_error=failed,
                     label="Finishing")

    def _render_finished(self, name, text):
        """Render the finished timeline ``name``, then follow it."""
        lut = next((e for e in self.luts
                    if e.relative == self.settings.lut), None)
        options = BuildOptions(limits=self.limits(), lut=lut, render=True,
                               preset=self.settings.render_preset,
                               output_folder=self.settings.export_folder)
        self.render_percent = 0

        def started(job):
            self._after(PROGRESS_SECONDS, lambda: self._poll_render(
                job, name, done_text=text + ". Rendered."))

        def refused(error):
            self.render_percent = None
            self._show_error(error)
            self.result = {"kind": "stopped", "title": "Render stopped",
                           "text": "%s. %s" % (text, error), "path": ""}
        self.run_job("render_timeline", name, options, on_ok=started,
                     on_error=refused, label="Rendering")

    def _set_status(self, status):
        self.status = status

    def _poll_render(self, job, timeline_name, path=None, photo_run=False,
                     done_text=None, still=False):
        """Follow render ``job`` until it ends.

        With ``photo_run`` the job is a photo export (album) run: its one
        album job is followed, and once it has ended (finished, failed or
        unknown) Resolve is put back on the Edit page. With ``still`` it is
        the still photo's render: once it has ended (and could be checked)
        its finished job is removed from DRS's render queue.
        """
        def ended(checked=True):
            if photo_run:
                self._photo_following = False
                self.run_job("after_photo_export", job,
                             on_error=self._show_error,
                             label="Opening the Edit page")
            elif still:
                if checked:
                    self.run_job("after_still_render", job,
                                 on_error=lambda error: self.say(
                                     "Companion's render job %s stays in "
                                     "DRS's render queue (%s)." % (
                                         job, error)),
                                 label="Tidying the render queue")
            elif checked and timeline_name:
                # Back to the Edit page with the new timeline current; the
                # job does nothing while DRS still renders.
                self.run_job("after_render", timeline_name,
                             on_error=self._show_error,
                             label="Opening the Edit page")

        def seen(progress):
            self.render_percent = progress.percent
            if progress.failed:
                self.render_percent = None
                self.result = {"kind": "stopped", "title": "Render stopped",
                               "text": progress.text, "path": ""}
                self._drop_render_note()
                ended(checked=not still)  # a failed still job stays
            elif progress.done:
                self.render_percent = None
                self.result = {"kind": "done", "title": "Render finished",
                               "text": progress.text if photo_run else
                               done_text or
                               "New timeline: %s" % timeline_name,
                               "path": path or
                               self.settings.export_folder or ""}
                self._drop_render_note()
                ended()
            else:
                self._after(PROGRESS_SECONDS, lambda: self._poll_render(
                    job, timeline_name, path, photo_run, done_text, still))

        def failed(error):
            self.render_percent = None
            self._show_error(error)
            self.result = {"kind": "stopped", "title": "Render unknown",
                           "text": "The render could not be checked: %s"
                           % error, "path": ""}
            self._drop_render_note()
            ended(checked=False)
        self.run_job("photo_export_progress" if photo_run else
                     "render_progress", job, on_ok=seen, on_error=failed,
                     label="Rendering")

    def do_open_folder(self):
        """Action open_folder."""
        path = (self.result or {}).get("path") or self.settings.export_folder
        if not path or not os.path.isdir(path):
            raise ActionError("The export folder is not there.")
        self.opener(path)

    # ----- Help ------------------------------------------------------------

    def do_open_guide(self):
        """Action open_guide: open how-to-use.md (Notepad if no program)."""
        path = _guide_path(self.guide_folder)
        if path is None:
            raise ActionError("The guide (%s) was not found in the Companion "
                              "folder." % GUIDE_NAME)
        try:
            self.opener(path)
        except OSError:  # no program is set for .md files
            try:
                self.notepad(path)
            except OSError as error:
                raise ActionError("The guide could not be opened (%s). It is "
                                  "%s." % (error, path)) from None

    def do_open_logs(self):
        """Action open_logs: open the folder that holds Companion's logs."""
        folder = os.path.dirname(self.places.config_path)
        if not os.path.isdir(folder):
            raise ActionError("The log folder is not there yet.")
        try:
            self.opener(folder)
        except OSError as error:
            raise ActionError("The log folder could not be opened (%s). It "
                              "is %s." % (error, self.places.show(folder))) \
                from None

    def do_set_update_check(self, on):
        """Action set_update_check: the box for the newer-version check.

        Off: no request is made at a start and the notice is hidden. On
        again: the check runs at the next start (it decides whether
        Companion goes online; see _switch_on).
        """
        self.settings.update_check = _switch_on(on)
        self.save_settings()

    def do_open_newer(self):
        """Action open_newer: open the fixed releases page in a browser."""
        if not (self.newer_version and self.settings.update_check):
            raise ActionError("No newer version of Companion is known.")
        try:
            self.opener(newer.RELEASES_PAGE)
        except OSError as error:
            raise ActionError("The page could not be opened (%s). It is %s."
                              % (error, newer.RELEASES_PAGE)) from None

    def do_dismiss_result(self):
        """Action dismiss_result."""
        self.result = None
        self.notice = ""

    # ----- talking head ---------------------------------------------------

    def do_set_talk(self, alsoRender=None):
        """Action set_talk."""
        if alsoRender is not None:
            self.talk["alsoRender"] = _switch_on(alsoRender)

    def do_grab_still(self):
        """Action grab_still."""
        self._need_connected()
        self.run_job("grab_still", label="Grabbing still")

    def do_export_photo(self):
        """Action export_photo."""
        self._need_connected()
        render = bool(self.talk["alsoRender"])
        if render and not self.settings.still_preset:
            raise ActionError("No render preset is chosen for the still "
                              "photo; choose one first. Nothing was saved.")
        folder = self.pictures_folder()

        def saved(result):
            photo = os.path.basename(getattr(result, "path", "") or "")
            text = "Saved the photo %s." % (photo or "file")
            if getattr(result, "job_id", None):
                render = os.path.basename(
                    getattr(result, "render_file", "") or "")
                self.render_percent = 0  # no quitting until it finishes
                self._poll_render(result.job_id, None, path=folder,
                                  done_text="%s Rendered %s." % (
                                      text, render or "the frame"),
                                  still=True)
            else:
                self.result = {"kind": "done", "title": "Photo saved",
                               "text": text, "path": folder}
        self.run_job("export_photo", folder,
                     render_photo=render,
                     preset=self.settings.still_preset if render else None,
                     on_ok=saved, label="Exporting photo")

    # ----- first start and quitting ---------------------------------------

    def do_first_start(self, folder=None):
        """Action first_start."""
        folder = folder or self.settings.export_folder
        if not folder or not str(folder).strip():
            raise ActionError("Choose a folder for your exports first.")
        result = paths.ensure_folder(folder)
        if not result.ok:
            raise ActionError(result.message + " Choose another folder.")
        self.settings.export_folder = folder
        self.settings.first_start_done = True
        self.save_settings()
        action, message = startup.ensure_shortcut(self.places.desktop,
                                                  self.places.app_folder)
        if action != "failed":
            self.settings.shortcut_machine = startup.machine_name()
            self.save_settings()
            _drop_mark(os.path.join(self.places.app_folder,
                                    startup.SHORTCUT_MARK))
        if result.created:
            self.say(result.message)
        if message:
            self.say(message)
        self.first_start = False
        self._did_first_start = True  # the shortcut was just made
        self.begin()

    def can_quit(self):
        """Return True when nothing in Resolve is running.

        A close of DRS that has hung past CLOSE_WAIT_SECONDS does not count,
        so Close Companion still works while DRS shows its own message.
        """
        if self.render_percent is not None:
            return False
        return not self.busy or self._close_overdue() or \
            self._planning_only()

    def _planning_only(self):
        """True when the only work is Plan cuts (its reading can stop)."""
        if getattr(self.worker, "current_job", None) != "plan_cuts":
            return False
        if getattr(self, "_photo_active", False) or \
                getattr(self, "_photo_following", False):
            return False
        return all(f.running() or f.done() for f, _, _ in self._pending)

    def do_quit(self):
        """Action quit (Close Companion): save the settings and stop.

        While Plan cuts reads the videos, the reading is stopped first and
        no plan is kept; the worker ends as Companion stops.
        """
        if not self.can_quit():
            raise ActionError("Resolve is still working (%s); Companion "
                              "stays open until it finishes." %
                              (self.job_name or "rendering"))
        if self._planning_only():
            stop = getattr(self.adapter, "stop_planning", None)
            if stop is not None:
                stop()
            self.say("Plan cuts was stopped as Companion closed; no cuts "
                     "were planned.")
        self.save_settings()
        self.stopping.set()

    def shutdown(self):
        """Save settings and stop the worker (idle, or only planning cuts).

        Plan cuts' video reading is stopped first, so no ffmpeg is left
        running when the window was closed while it read.
        """
        self.stopping.set()
        stop = getattr(self.adapter, "stop_planning", None)
        if stop is not None:
            stop()
        self.save_settings()
        self.worker.stop(timeout=3)
        self._activity.flush(2)

    # ----- state for the page ---------------------------------------------

    def thumb(self, thumb_id):
        """Return PNG bytes for ``/api/thumb/<id>`` or None."""
        with self.lock:
            if str(thumb_id).startswith("p-"):
                return _picture_bytes(self._photo_thumbs.get(thumb_id))
            if str(thumb_id).startswith("c-"):  # a clip list picture
                try:
                    index = int(str(thumb_id).split("-")[1])
                    uid = self.facts[index].uid
                except (IndexError, ValueError, AttributeError):
                    return None
                return _picture_bytes(self._clip_pictures.get(uid))
            try:
                index = int(str(thumb_id).split("-")[0])
                data = self.cut_list.cuts[index].picture
                return base64.b64decode(data) if data else None
            except (AttributeError, IndexError, ValueError, TypeError):
                return None

    def state(self):
        """Return the whole state dict the page draws from."""
        self.pump()
        with self.lock:
            return self._state()

    def _state(self):
        status = self.status
        connected = bool(status and status.connected)
        return {
            "connected": connected, "busy": self.busy,
            "project": status.project if status else "",
            "timeline": status.timeline if status else "",
            "clipCount": status.clip_count if connected else 0,
            "videoCount": getattr(status, "video_count", 0)
            if connected else 0,
            "photoCount": getattr(status, "photo_count", 0)
            if connected else 0,
            "clips": [self._clip(f, i) for i, f in enumerate(self.facts)],
            "timing": {"total": self.settings.max_total_seconds,
                       "cuts": self.settings.auto_cuts,
                       "spare": self.settings.handle_frames},
            "transitions": self._transitions(),
            "export": self._export(),
            "finishing": dict(self.finishing,
                              available=self.finishing_available()),
            "plan": self._plan(),
            "talk": {"alsoRender": self.talk["alsoRender"]},
            "photos": self._photos_state(),
            "log": list(self.log),
            "job": self._job(),
            "result": self.result,
            "firstStart": {"folder": self.settings.export_folder or ""}
            if self.first_start else None,
            "nameInUse": self.name_in_use,
            "notice": self.notice,
            "drsClosing": bool(self.drs_closing),
            "projects": self._projects_state(),
            "projectList": bool(connected and self._list_episode),
            "drsStarting": bool(not connected and
                                getattr(status, "starting", False)),
            # 0.4.17: a hidden render copy may still be writing: "running"
            # (DRS waits on it; Yes is end_leftover) or "launch" (Launch was
            # refused; Yes is launch_resolve with confirm).
            "leftover": self._leftover_state(connected, status),
            # No connect has answered yet: neutral words, not "cannot".
            "waiting": status is None,
            "version": __version__,
            "blocked": {"needed": requirements.NEEDED_TEXT,
                        "have": getattr(status, "have", ""),
                        "unread": not getattr(status, "readable", True)}
            if self.blocked else None,
            # A DRS that did not qualify has closed or starts again: only
            # Launch DRS, Try again and Close Companion work until one that
            # qualifies answers, and the page says so.
            # ``running``: DRS runs but does not answer (Launch DRS would
            # be refused then, so the page does not offer it).
            "unproven": {"needed": requirements.NEEDED_TEXT,
                         "running": getattr(status, "resolve_running",
                                            None) is True}
            if self._unproven and not self.blocked else None,
            # Only the version number; the page links to a fixed address.
            "newer": {"on": bool(self.settings.update_check),
                      "version": self.newer_version
                      if self.settings.update_check and not self.blocked
                      else None},
        }

    def _leftover_state(self, connected, status):
        if connected:
            return None
        if getattr(status, "starting", False) and self._copy_held():
            return {"case": "running"}
        if self._leftover_launch and not self.drs_closing:
            return {"case": "launch"}
        return None

    def _clip(self, facts, index=None):
        row = clip_logic.clip_row(facts)
        mark = self._picture_marks.get(facts.uid)
        thumb = "/api/thumb/c-%d-%d" % (index, mark) \
            if index is not None and mark is not None and \
            facts.uid in self._clip_pictures else None
        return {"id": facts.uid, "name": facts.name,
                "info": " · ".join(row[k] for k in ("size", "fps", "format")
                                   if row.get(k)),
                "duration": row.get("length", ""),
                # Full length in seconds, so the page can add up the ticks.
                "seconds": round(facts.frames / float(facts.fps), 2)
                if facts.fps and facts.frames else 0,
                "picked": bool(self.ticks.get(facts.uid)),
                "thumb": thumb}

    def _transitions(self):
        """Built-ins under DRS's groups, then installed ones by pack.

        One DRS refused this session shows as not ticked and "does not
        work"; the saved tick is kept for the next start.
        """
        registry = self.adapter.registry
        rows = [(t, "builtin", t.group, self.settings.ticked_builtins)
                for t in BUILT_INS]
        rows += [(r, "pack", r.pack or "Installed",
                  self.settings.ticked_extra) for r in self.adapter.installed]
        items = []
        for ref, group, section, ticked in rows:
            working = registry.is_working(ref)
            items.append({"name": ref.name, "group": group,
                          "section": section,
                          "on": working and ref.name in ticked,
                          "note": "" if working else "does not work"})
        return {"items": items, "min": self.settings.transition_min,
                "max": self.settings.transition_max}

    def _export(self):
        names = lut_logic.shown_names(self.luts)
        lut = names.get(self.settings.lut, "") if self.settings.lut else ""
        if self.settings.lut and not lut:  # saved, not listed right now
            lut = "%s (not found)" % _lut_name(self.settings.lut)
        return {"luts": [names[e.relative] for e in self.luts], "lut": lut,
                "presets": list(self.presets),
                "preset": self.settings.render_preset or "",
                "photoPreviews": bool(self.settings.photo_previews),
                "stillPreset": self.settings.still_preset or "",
                "folder": self.places.show(self.settings.export_folder)
                if self.settings.export_folder else ""}

    def _plan(self):
        cut_list = self.cut_list
        source = "marked" if self.settings.cut_mode == "marked" else "auto"
        target = self.settings.max_total_seconds
        if cut_list is None:
            return {"source": source, "seconds": 0, "target": target,
                    "over": False, "selected": None, "cuts": [],
                    "hand_edited": False}
        seconds = float(cut_list.total_seconds())
        cuts = []
        names = {t.name for t in self.adapter.registry.available(
            all_transitions(self.adapter.installed))}
        for index, cut in enumerate(cut_list.cuts):
            join = cut_list.joins[index] if index < len(cut_list.joins) \
                else None
            cuts.append({
                "clip": cut.clip_name,
                "start": position_label(cut.start, cut.fps),
                "end": position_label(cut.end, cut.fps),
                # From the shown start and end (as CutList.rows does).
                "length": span_label(cut.start, cut.end, cut.fps),
                "seconds": round(float(cut.seconds), 2),
                "transition": join.transition.name
                if join and join.transition else ("None" if join else None),
                "frames": join.frames if join else 0,
                "thumb": "/api/thumb/%d-%d" % (index, self.thumb_version)
                if cut.picture else None})
        return {"source": source, "seconds": round(seconds, 2),
                "target": target, "over": seconds > target + 1e-9,
                "selected": self.selected, "cuts": cuts,
                "choices": ["None"] + sorted(names),
                "locked": bool(cut_list.locked),
                # The page asks before re-planning a hand-changed list.
                "hand_edited": bool(rules.must_ask_before_replan(cut_list))}

    def _job(self):
        if not self.busy and self.render_percent is None:
            return None
        detail = CLOSE_LATE_TEXT if self._close_overdue() \
            else self.silent_text()
        percent = self.render_percent
        # Plan cuts' own progress while ffmpeg reads (never render_percent,
        # which also decides busy and quitting).
        planning = getattr(self.adapter, "plan_progress", None) \
            if getattr(self.worker, "current_job", None) == "plan_cuts" \
            else None
        if isinstance(planning, dict):
            percent = planning.get("percent")
            detail = detail or planning.get("detail") or ""
        cancel = self._plan_cancel
        return {"title": self.job_name or "Rendering", "detail": detail,
                "percent": percent,
                # Stop is offered while Plan cuts waits or runs.
                "canStop": cancel is not None and not cancel.is_set()}


def _whole(value, low, high):
    number = int(round(float(value)))
    if not low <= number <= high:
        raise ActionError("Use a whole number from %d to %d." % (low, high))
    return number


def _frame(value, fps):
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value)
    return rules.parse_position(str(value), fps)


def _finishing_module():
    """Return drs_companion.adapter.finishing, or None if absent."""
    try:
        from drs_companion.adapter import finishing
    except ImportError:
        return None
    return finishing if hasattr(finishing, "finish") else None


def _picture_bytes(raw):
    """Return PNG/JPEG bytes from base64 text, a data URL or a file path."""
    if not raw:
        return None
    if os.path.isfile(raw):
        try:
            with open(raw, "rb") as handle:
                return handle.read()
        except OSError:
            return None
    if raw.startswith("data:"):
        raw = raw.split(",", 1)[-1]
    try:
        return base64.b64decode(raw, validate=False)
    except (ValueError, TypeError):
        return None


def _clock():
    import time
    return time.monotonic()


def _copies_went(had, look):
    """(copies seen now, True when the last copy has just gone).

    ``had``: the DRS watch's last look found render copies; ``look``: a
    connection.Look, or None when the list could not be read (no change).
    """
    if look is None:
        return had, False
    has = bool(getattr(look, "copies", None))
    return has, had and not has


def _log_detail(text):
    """Print a line for DRS_Companion.log; never shown, never raises."""
    import sys
    try:
        print("Companion detail: %s" % text, file=sys.stderr)
    except Exception:  # noqa: BLE001 - no log to write to
        pass


def _switch_on(value):
    """Read an on/off switch from the page; only a clear "on" is on.

    True, 1, or the text "true", "on", "yes" or "1" (any case, spaces
    ignored) is on. Anything else, the text "false" included, is off.
    """
    if isinstance(value, str):
        return value.strip().lower() in ("true", "on", "yes", "1")
    return value is True or (type(value) is int and value == 1)


def _lut_name(relative):
    """Return a color file's shown name from its saved relative path."""
    return os.path.splitext(relative.replace("/", "\\").split("\\")[-1])[0]


def _existing_folder(path):
    """Return ``path`` or its nearest existing parent folder, else None."""
    if not path:
        return None
    current = os.path.normpath(str(path))
    while True:
        try:
            if os.path.isdir(current):
                return current
        except (OSError, ValueError):
            return None
        parent = os.path.dirname(current)
        if not parent or parent == current:
            return None
        current = parent


def _blank(status):
    """True for DRS's empty untitled project (no timeline)."""
    return bool(UNTITLED_PROJECT.fullmatch(
        getattr(status, "project", "") or "")) and \
        not getattr(status, "timeline", "")


def _drop_mark(path):
    """Remove setup's shortcut mark; it is used once."""
    try:
        os.remove(path)
    except OSError:
        pass


def _open_path(path):
    os.startfile(path)  # noqa: S606 - opens the export folder in Explorer


def _guide_path(folder):
    """Return the guide in an install, else in a source copy, or None."""
    for path in (os.path.join(folder, GUIDE_NAME),
                 os.path.join(folder, "docs", GUIDE_NAME)):
        if os.path.isfile(path):
            return path
    return None


def _open_in_notepad(path):
    """Open a text file in Notepad (always on Windows)."""
    import subprocess
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    notepad = os.path.join(root, "System32", "notepad.exe")
    subprocess.Popen([notepad if os.path.isfile(notepad) else "notepad.exe",
                      path])


__all__ = ["WebController", "ActionError", "seconds_text"]
