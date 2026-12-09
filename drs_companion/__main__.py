"""Start DRS Companion: ``python -m drs_companion`` (used by the launcher).

With no flag the app opens its screens in a window of the browser picked
in browser.txt (Chrome or Edge). ``--demo`` runs them on a practice project
with no Resolve, ``--no-window`` serves them without opening a browser, and
``--check`` only checks Python and the picked browser. ``--web`` is
accepted and means the same as no flag.
"""

import os
import sys

APP_FOLDER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

from drs_companion import startup  # noqa: E402


def own_projects_file(places):
    """Where the ids of the projects this app made are kept."""
    return os.path.join(os.path.dirname(places.config_path),
                        "own_projects.json")


def motion_memory_file(places):
    """Where Plan cuts keeps what it read from each video."""
    from drs_companion.logic.motion_memory import FILE_NAME
    return os.path.join(os.path.dirname(places.config_path), FILE_NAME)


def build_web(places, demo=False, pick_folder=None, start_worker=True,
              pick_files=None, shortcut_check=None, practice_ffmpeg=False,
              auto_watch=None):
    """Return the web controller wired to Resolve (or the fake in a demo).

    ``practice_ffmpeg`` (the practice run only) gives Plan cuts a slow
    stand-in for ffmpeg, so its progress can be seen with no clip files.
    ``auto_watch`` (the practice run) watches the practice DRS as a real
    start watches DRS, so it connects by itself after Launch DRS.
    """
    from drs_companion.adapter.resolve_adapter import ResolveAdapter
    from drs_companion.logic import paths, settings as settings_logic
    from drs_companion.web.controller import WebController

    settings, warnings = settings_logic.load_settings(places.config_path)
    ffmpeg = paths.find_ffmpeg(places.ffmpeg_dir)
    if demo:
        from drs_companion.testing import demo as demo_world
        from drs_companion.testing.fake_resolve import FakeScriptModule
        demo_world.write_sandbox_files(places)
        resolve = demo_world.build_resolve() if demo is True else demo
        slow = demo_world.SlowFfmpeg if practice_ffmpeg else None
        # The practice DRS "runs" until Close DRS has made it quit; Launch
        # DRS opens it again (no program file is needed or started).
        practice_exe = paths.resolve_executable(places.env)

        def practice_start(path):
            resolve.has_quit = False

        def practice_ready():
            # Like the real start's readiness check: a practice DRS that
            # has quit is "not running", so a Refresh says Launch DRS.
            from drs_companion.adapter import readiness
            return readiness.NOT_RUNNING if getattr(
                resolve, "has_quit", False) else readiness.READY
        adapter = ResolveAdapter(script_module=FakeScriptModule(resolve),
                                 ready_check=practice_ready,
                                 env=places.env,
                                 process_check=lambda: not getattr(
                                     resolve, "has_quit", False),
                                 starter=practice_start,
                                 exists=lambda path: path == practice_exe or
                                 os.path.exists(path),
                                 own_projects_file=own_projects_file(places),
                                 motion_popen=slow,
                                 motion_memory_file=motion_memory_file(
                                     places),
                                 file_stat=demo_world.practice_stat,
                                 drive_state=demo_world.practice_drive)
        if slow is not None:
            ffmpeg = "ffmpeg (practice stand-in)"
    else:
        adapter = ResolveAdapter(env=places.env,
                                 own_projects_file=own_projects_file(places),
                                 motion_memory_file=motion_memory_file(
                                     places))
    decision = paths.decide_export_folder(settings.export_folder, places.env)
    first = not settings.first_start_done or decision.ask
    controller = WebController(places, adapter, settings,
                               ffmpeg=ffmpeg,
                               first_start=first, pick_folder=pick_folder,
                               start_worker=start_worker,
                               pick_files=pick_files,
                               shortcut_check=shortcut_check,
                               auto_watch=auto_watch)
    for warning in warnings:
        controller.say(warning)
    if decision.message and not first:
        controller.say(decision.message)
    return controller


def main_web(flags, alert=None, ask=None):
    """Run the screens (flags: ``--demo``, ``--no-window``).

    ``alert`` shows a Windows message box when there is no console.
    The window opens in the browser picked in browser.txt; with no pick
    ``ask`` (default: a Windows box) asks once. A picked browser that is
    not installed is said plainly and nothing starts.
    """
    import tempfile
    from drs_companion.web import launch
    open_window = "--no-window" not in flags
    choice, exe = "edge", None
    if open_window:
        choice = startup.choose_browser(APP_FOLDER,
                                        ask=ask or startup.ask_browser)
        if choice is None:
            print("No browser was picked, so DRS Companion did not start.")
            return 1
        exe = launch.find_browser(choice)
        if exe is None:
            text = startup.missing_browser_text(choice)
            print(text)
            if alert is not None:
                alert(text)
            return 1
    if "--demo" in flags:
        root = tempfile.mkdtemp(prefix="drs_web_demo_")
        places = startup.Places.sandbox(root)
        profile = os.path.join(root, startup.PROFILE_NAMES[choice] +
                               "Profile")
        controller = build_web(places, demo=True,
                               pick_folder=launch.pick_folder,
                               pick_files=launch.pick_files,
                               practice_ffmpeg=True, auto_watch=True,
                               start_worker=False)
        from drs_companion.testing import demo as demo_world
        demo_world.start_photo_preload(controller)
    else:
        places = startup.Places.real(APP_FOLDER)
        profile = startup.profile_folder(choice, fallback=APP_FOLDER)
        # Built without contacting DRS: run() begins once the page has
        # what it needs to show the stuck-DRS card (a hung DRS call stops
        # all of Companion, server included).
        controller = build_web(places, pick_folder=launch.pick_folder,
                               pick_files=launch.pick_files,
                               start_worker=False)
        # Only a real start may end the DRS process (Close DRS that does
        # not exit) or look at DRS's window; tests and practice never do.
        from drs_companion import winprobe
        from drs_companion.adapter import connection
        # 0.4.17: DRS's left-over render copies are ended only when their
        # writes show them idle; one watcher holds their readings.
        copies = connection.RenderCopies()
        # Close DRS's force-end spares a render copy that may be writing.
        controller._force_end = lambda: connection.end_drs_sparing(copies)
        controller._end_helpers = copies.end_helpers
        controller._look_copies = copies.look
        controller._allow_copies = copies.allow_held
        # And one left from an earlier run, which blocks a reopened DRS.
        controller.adapter._ready_check.end_stale = copies.end_stale
        # A script server left by a crash serves the new DRS (no line).
        controller.adapter._ready_check.old_server = \
            connection.older_script_server
        from drs_companion.adapter import crashlog, readiness
        controller._crash_check = crashlog.CrashRecord(
            readiness.log_folder(os.environ))
        controller._window_probe = winprobe.drs_window_responsive
        # Only a real start asks online whether a newer Companion is out
        # (once, when its DRS work begins, if the box is selected).
        from drs_companion import newer
        controller._newer_fetch = newer.fetch_latest_tag
    practice = "--demo" in flags
    # Only the real start may minimize its own window (never --demo).
    minimizer = None if practice else launch.minimize_own_window
    # A practice run must never be able to end DRS: no stuck-DRS helper.
    from drs_companion import rescue
    helper = None if practice else rescue.start_rescue
    return launch.run(controller, profile, open_window=open_window,
                      alert=alert, find=lambda: exe,
                      command=launch.window_command(choice),
                      minimizer=minimizer, rescue=helper,
                      begin_after_page=True,
                      hold_seconds=launch.HOLD_SECONDS,
                      awake=None if practice else launch.keep_awake,
                      flasher=None if practice else launch.flash_own_window)


SCREEN_FLAGS = ("--demo", "--no-window")
KNOWN_FLAGS = SCREEN_FLAGS + ("--web", "--check")
LOG_NAME = "DRS_Companion.log"  # in the app folder, added to each start
PREVIOUS_LOG_NAME = "DRS_Companion.previous.log"
LOG_LIMIT_BYTES = 1024 * 1024  # over this at start, it becomes the previous


def roll_log(log):
    """Rename a log over LOG_LIMIT_BYTES to the one previous log.

    The older previous log is replaced. A log that cannot be renamed (for
    example open in a running copy) is left as it is; the start goes on.
    """
    try:
        if os.path.getsize(log) > LOG_LIMIT_BYTES:
            os.replace(log, os.path.join(os.path.dirname(log),
                                         PREVIOUS_LOG_NAME))
    except OSError:
        pass


def main(argv=None, alert=None, lock=None, takeover=None):
    """Run the app; return the process exit code.

    Only one Companion runs at a time (practice runs included, so setup
    never replaces files under a running copy): ``lock`` (default
    startup.hold_single_lock) answers False when another copy holds it.
    ``--check`` never takes it.

    0.4.12: when the lock is held, ``takeover`` may replace a copy that
    has gone silent: "started" goes on, "declined" stops quietly, anything
    else says Companion is already running, as before. Its default, only
    with the real lock, is rescue.take_over with the real record and a
    Yes/No box.
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    unknown = [a for a in argv if a not in KNOWN_FLAGS]
    if unknown:
        print("Unknown option: %s. The options are --demo (practice "
              "project, no Resolve), --no-window and --check."
              % " ".join(unknown))
        return 2
    if "--check" in argv:
        return startup.check_ready()
    if not startup.python_ok():
        print("DRS Companion needs Python 3.10 or later.")
        return 1
    held = lock or startup.hold_single_lock
    if not held():
        if takeover is None and lock is not None:
            # A lock given by a test never meets the real helper record.
            takeover = lambda: None  # noqa: E731
        outcome = _take_over(takeover, held)
        if outcome == "declined":
            print("DRS Companion was not started.")
            return 1
        if outcome == "busy":
            from drs_companion import rescue
            print(rescue.BUSY_TAKE_OVER)
            if alert is not None:
                alert(rescue.BUSY_TAKE_OVER)
            return 1
        if outcome != "started":
            print(startup.ALREADY_RUNNING_TEXT)  # a console shows it
            if alert is not None:  # no console (the launcher): a box
                alert(startup.ALREADY_RUNNING_TEXT)
            return 1
    flags = [a for a in argv if a in SCREEN_FLAGS]
    if alert is None:  # a console shows what happens
        return main_web(flags)
    return main_web(flags, alert=alert)


def _take_over(takeover, lock):
    """Run the take-over of a silent copy; any trouble counts as none."""
    try:
        if takeover is None:
            from drs_companion import rescue
            return rescue.take_over(rescue.record_path(), ask_yes_no, lock)
        return takeover()
    except Exception:  # noqa: BLE001 - doubt: say it is running, as before
        return None


def ask_yes_no(text, title="DRS Companion"):
    """Ask in a Windows box; return True for Yes."""
    import ctypes
    # 0x4 Yes and No, 0x20 a question icon, 0x40000 kept in front.
    return ctypes.windll.user32.MessageBoxW(
        None, str(text), title, 0x4 | 0x20 | 0x40000) == 6


def message_box(text, title="DRS Companion"):
    """Show a Windows message box (used when there is no console)."""
    import ctypes
    # 0x10 an error icon, 0x40000 kept in front of other windows.
    ctypes.windll.user32.MessageBoxW(None, str(text), title, 0x10 | 0x40000)


def start(streams=sys, folder=APP_FOLDER, box=message_box, main_fn=main):
    """Start the app as the launcher does; return the exit code.

    Under pyw or pythonw there is no console (``sys.stdout`` is None):
    output then goes to DRS_Companion.log in ``folder``, and a crash or a
    missing browser is shown in a message box.
    """
    windowless = streams.stdout is None or streams.stderr is None
    log = None
    if windowless:
        log = os.path.join(folder, LOG_NAME)
        roll_log(log)
        try:
            # Appended: a second start must not empty a running copy's log.
            handle = open(log, "a", encoding="utf-8", buffering=1)
        except OSError:
            log, handle = None, open(os.devnull, "w", encoding="utf-8")
        streams.stdout = streams.stderr = handle
    alert = box if windowless else None
    try:
        return main_fn(alert=alert)
    except Exception as error:  # noqa: BLE001 - said in a box, then logged
        import traceback
        traceback.print_exc(file=streams.stderr)
        if alert is None:
            raise
        alert("Companion stopped with a problem: %s\n\nThe details are in "
              "%s." % (error, log or "no log file (it could not be "
                       "written)"))
        return 1


if __name__ == "__main__":
    sys.exit(start())
