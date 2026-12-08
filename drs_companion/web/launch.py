"""Run the web app: server, browser app window, pickers, and a safe stop.

The window opens in the picked browser (Chrome or Edge). The app stops
when that window closes or the page stops checking in,
but never while Resolve is working.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time

from drs_companion.web.server import CompanionServer

HEARTBEAT_SECONDS = 30
_PICK_LOCK = threading.Lock()
# The pickers' own window titles, so a hand-run check can tell them from
# any other program's box.
PICKER_TITLES = {"folder": "DRS Companion - choose a folder",
                 "photos": "DRS Companion - choose photos"}


def find_edge(env=None):
    """Return msedge.exe's path, or None."""
    env = os.environ if env is None else env
    for base in (env.get("ProgramFiles(x86)"), env.get("ProgramFiles"),
                 env.get("LOCALAPPDATA")):
        if base:
            path = os.path.join(base, "Microsoft", "Edge", "Application",
                                "msedge.exe")
            if os.path.isfile(path):
                return path
    return None


def find_chrome(env=None):
    """Return chrome.exe's path, or None."""
    env = os.environ if env is None else env
    for base in (env.get("ProgramFiles"), env.get("ProgramFiles(x86)"),
                 env.get("LOCALAPPDATA")):
        if base:
            path = os.path.join(base, "Google", "Chrome", "Application",
                                "chrome.exe")
            if os.path.isfile(path):
                return path
    return None


def registered_path(exe):
    """Return the path Windows has registered for ``exe`` ("App Paths").

    The current user's entry is read first, then the computer's, as the
    setup file does. Returns None when there is none.
    """
    try:
        import winreg
    except ImportError:
        return None
    key = "Software\\Microsoft\\Windows\\CurrentVersion\\App Paths\\" + exe
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, key) as handle:
                value = winreg.QueryValueEx(handle, "")[0]
        except OSError:
            continue
        if isinstance(value, str) and value.strip():
            return value.strip().strip('"')
    return None


def find_browser(choice, env=None, registered=None):
    """Return the path of the picked browser ("chrome" or "edge"), or None.

    The usual folders are looked in first, then the path registered with
    Windows, so a browser the setup file found is found here too.
    """
    found = (find_chrome if choice == "chrome" else find_edge)(env)
    if found:
        return found
    path = (registered or registered_path)(
        "chrome.exe" if choice == "chrome" else "msedge.exe")
    return path if path and os.path.isfile(path) else None


def chrome_command(chrome, url, profile):
    """Return the command that opens ``url`` as a Chrome app window.

    Its own profile; no sign-in prompt on first run and no sync.
    """
    return [chrome, "--app=" + url, "--user-data-dir=" + profile,
            "--no-first-run", "--no-default-browser-check",
            "--disable-sync", "--window-size=1280,900"]


def window_command(choice):
    """Return the command builder for the picked browser."""
    return chrome_command if choice == "chrome" else edge_command


def edge_command(edge, url, profile):
    """Return the command that opens ``url`` as an app window.

    The window's own profile never signs in or syncs: on a first start
    Edge 158 signed a new profile in to the Windows account by itself
    (feature msImplicitSignin) and began syncing. These switches apply to
    this window only; Edge's and Windows' settings are not touched.
    """
    return [edge, "--app=" + url, "--user-data-dir=" + profile,
            "--no-first-run", "--no-default-browser-check",
            "--disable-sync", "--disable-features=msImplicitSignin",
            "--window-size=1280,900"]


def _ask(kind, start):
    """Show a tkinter picker on its own hidden root, one at a time."""
    with _PICK_LOCK:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        done = threading.Event()
        try:
            if sys.platform == "win32":
                try:
                    threading.Thread(target=keep_picker_on_screen,
                                     args=(PICKER_TITLES[kind], done),
                                     daemon=True).start()
                except Exception:  # noqa: BLE001 - the box opens anyway
                    pass
            root.withdraw()
            root.attributes("-topmost", True)
            options = {"parent": root, "title": PICKER_TITLES[kind]}
            if start and os.path.isdir(start):
                options["initialdir"] = start
            elif start and os.path.isfile(start):
                options["initialdir"] = os.path.dirname(start)
            if kind == "folder":
                chosen = filedialog.askdirectory(mustexist=True, **options)
            elif kind == "photos":
                chosen = filedialog.askopenfilenames(filetypes=[
                    ("Photos", "*.jpg *.jpeg *.png *.tif *.tiff *.dng"),
                    ("All files", "*.*")], **options)
                return [os.path.normpath(p) for p in chosen or ()]
            return os.path.normpath(chosen) if chosen else None
        finally:
            done.set()
            root.destroy()


# The picker box is looked at this many times, this far apart, once it
# shows (about 2 seconds).
PICKER_LOOKS = 8
PICKER_PAUSE = 0.25


def fit_rect(rect, area):
    """Return ``rect`` moved inside ``area``, or None if already inside.

    Both are (left, top, right, bottom). It shrinks only where it is
    bigger than the area.
    """
    left, top, right, bottom = rect
    a_left, a_top, a_right, a_bottom = area
    width = min(right - left, a_right - a_left)
    height = min(bottom - top, a_bottom - a_top)
    left = min(max(left, a_left), a_right - width)
    top = min(max(top, a_top), a_bottom - height)
    moved = (left, top, left + width, top + height)
    return None if moved == tuple(rect) else moved


def keep_picker_on_screen(title, done, pid=None, windows=None, place=None,
                          move=None, looks=PICKER_LOOKS,
                          pause=PICKER_PAUSE):
    """Keep this process's picker box (titled ``title``) on its monitor.

    Until ``done`` is set: once the box shows, it is looked at ``looks``
    times, ``pause`` seconds apart, and moved inside its monitor's work
    area (not under the taskbar) when it sticks out. ``windows``,
    ``place`` (handle -> (rect, work area)) and ``move`` (handle, rect)
    are injected by tests. Windows only; returns how many moves were
    made and never raises.
    """
    moved = 0
    if windows is None and sys.platform != "win32":
        return moved
    pid = os.getpid() if pid is None else pid
    try:
        windows = windows or _top_windows
        place = place or _window_place
        move = move or _move_window
        seen = 0
        while not done.is_set() and seen < looks:
            boxes = [hwnd for hwnd, owner, text, visible in windows()
                     if owner == pid and visible and text == title]
            for hwnd in boxes:
                rect, area = place(hwnd)
                inside = fit_rect(rect, area)
                if inside is not None:
                    move(hwnd, inside)
                    moved += 1
            if boxes:
                seen += 1
            done.wait(pause)
    except Exception:  # noqa: BLE001 - the box stays where it is
        pass
    return moved


def _window_place(hwnd):
    """Return (window rect, its monitor's work area) of one window."""
    import ctypes
    from ctypes import wintypes

    class MonitorInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.GetWindowRect.restype = wintypes.BOOL
    user.GetWindowRect.argtypes = [wintypes.HWND,
                                   ctypes.POINTER(wintypes.RECT)]
    user.MonitorFromWindow.restype = wintypes.HMONITOR
    user.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user.GetMonitorInfoW.restype = wintypes.BOOL
    user.GetMonitorInfoW.argtypes = [wintypes.HMONITOR,
                                     ctypes.POINTER(MonitorInfo)]
    rect = wintypes.RECT()
    if not user.GetWindowRect(hwnd, ctypes.byref(rect)):
        raise OSError("no window rect")
    monitor = user.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
    info = MonitorInfo()
    info.cbSize = ctypes.sizeof(MonitorInfo)
    if not monitor or not user.GetMonitorInfoW(monitor, ctypes.byref(info)):
        raise OSError("no monitor")
    work = info.rcWork
    return ((rect.left, rect.top, rect.right, rect.bottom),
            (work.left, work.top, work.right, work.bottom))


def _move_window(hwnd, rect):
    """Move (and size) one window to ``rect``; not raised, not focused."""
    import ctypes
    from ctypes import wintypes
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.SetWindowPos.restype = wintypes.BOOL
    user.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND,
                                  ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, wintypes.UINT]
    left, top, right, bottom = rect
    flags = 0x0004 | 0x0010  # SWP_NOZORDER | SWP_NOACTIVATE
    if not user.SetWindowPos(hwnd, None, left, top, right - left,
                             bottom - top, flags):
        raise OSError("not moved")


def pick_folder(start=None):
    """Ask for a folder; return it or None."""
    return _ask("folder", start)


def pick_files(start=None):
    """Ask for photo files; return a list (empty when cancelled)."""
    return _ask("photos", start)


# A window process that ran at least REAL_WINDOW_SECONDS was the window
# itself (not a browser handing its window to another process and exiting
# at once): once it ends, Companion stops QUICK_EXIT_SECONDS later if no
# page has asked anything since.
REAL_WINDOW_SECONDS = 10
QUICK_EXIT_SECONDS = 3
# A gap this long between two turns of the main loop means all of Python
# was held (a DRS call that hangs holds every thread); silence is counted
# again from the end of such a gap, never across it.
STALL_SECONDS = 2.0


class WindowWatch:
    """Follows the window process Companion opened, seen from the loop.

    ``tick(now, last_seen)`` is called on every turn of the main loop.
    Times are the loop's own, so a window that ended while Python was held
    counts as ended only once the loop runs again.
    """

    def __init__(self, window, now):
        """Start following ``window`` (None: no window)."""
        self.window = window
        self.started = now
        self.ended = None       # loop time the window process was seen gone
        self.alive = now        # last loop time it was seen running
        self.asked_after = False  # the page asked something after that
        self.resumed = now      # end of the last stall of the loop
        self._last_tick = now

    def tick(self, now, last_seen):
        """Take one look; never raises."""
        if now - self._last_tick > STALL_SECONDS:
            self.resumed = now
        self._last_tick = now
        if self.window is None:
            return
        if self.ended is None:
            try:
                gone = self.window.poll() is not None
            except Exception:  # noqa: BLE001 - unknown: still open
                gone = False
            if gone:
                self.ended = now
            else:
                self.alive = now
        if self.ended is not None and last_seen > self.ended:
            # Something still asks: the window lives on elsewhere (a
            # browser hand-off), so only the long silence counts.
            self.asked_after = True

    def quick(self, now):
        """True when the window really closed and the short wait is over.

        How long it ran is judged by the last turn that saw it running, so
        a stall that hides a quick hand-off never makes it look real.
        """
        return self.ended is not None and not self.asked_after and \
            self.alive - self.started >= REAL_WINDOW_SECONDS and \
            now - self.ended >= QUICK_EXIT_SECONDS


def should_stop(controller, server, window, now=None,
                heartbeat=HEARTBEAT_SECONDS, watch=None):
    """Return True when the app may stop: asked or gone, and not busy.

    Never while the window process Companion opened still runs (a reload
    keeps it running). With ``watch`` (the run loop's WindowWatch): about
    3 seconds after a real window ended, else after ``heartbeat`` seconds
    with no page request, counted from the end of any stall of the loop.
    """
    if not controller.can_quit():
        return False
    if controller.stopping.is_set():
        return True
    if window is None:
        return False
    now = time.monotonic() if now is None else now
    gone = window.poll() is not None
    if not gone:
        return False
    if watch is None:
        return now - server.last_seen > heartbeat
    if watch.quick(now):
        return True
    return now - max(server.last_seen, watch.resumed) > heartbeat


def close_window(window, wait=2.0):
    """Close Companion's own Edge window if it is still open.

    The page tries to close itself first; after ``wait`` seconds the
    window process is ended.
    """
    if window is None:
        return
    end = time.monotonic() + wait
    while window.poll() is None and time.monotonic() < end:
        time.sleep(0.05)
    if window.poll() is None:
        try:
            window.terminate()
        except OSError:
            pass


OWN_TITLE = "DRS Companion"  # the page's <title>, shown as the window's


def pick_own_windows(windows, pid, title=OWN_TITLE):
    """Return the handles of Companion's own visible windows.

    ``windows`` holds (handle, process id, title, visible). Only a visible
    window of the process Companion started, titled as its page, counts.
    """
    return [hwnd for hwnd, owner, text, visible in windows
            if owner == pid and visible and (text or "").startswith(title)]


def _top_windows():
    """List (handle, process id, title, visible) of top-level windows."""
    import ctypes
    from ctypes import wintypes
    user = ctypes.WinDLL("user32", use_last_error=True)
    found = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd, _):
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        size = user.GetWindowTextLengthW(hwnd)
        text = ctypes.create_unicode_buffer(size + 1)
        user.GetWindowTextW(hwnd, text, size + 1)
        found.append((hwnd, owner.value, text.value,
                      bool(user.IsWindowVisible(hwnd))))
        return True
    user.EnumWindows(proc(each), 0)
    return found


def minimize_own_window(pid, windows=None, show=None):
    """Minimize Companion's own window (process ``pid``); True if done.

    If no window can be told apart safely (none, or the browser handed the
    window to another process), nothing is touched.
    """
    if sys.platform != "win32" and windows is None:
        return False
    try:
        handles = pick_own_windows((windows or _top_windows)(), pid)
        if len(handles) != 1:
            return False
        if show is None:
            import ctypes
            show = ctypes.WinDLL("user32").ShowWindow
        show(handles[0], 6)  # SW_MINIMIZE
        return True
    except Exception:  # noqa: BLE001 - not minimized; the words still stand
        return False


def attach_minimizer(controller, window, minimizer):
    """Let the controller minimize the window Companion opened, if any."""
    pid = getattr(window, "pid", None)
    if window is None or minimizer is None or not pid:
        return
    controller.minimize_window = lambda: minimizer(pid)


def _make_profile(path):
    os.makedirs(path, exist_ok=True)


# The first DRS contact waits at most this long for the page (see run()).
HOLD_SECONDS = 25
# A job or render that ran this long flashes the taskbar when it ends.
LONG_JOB_SECONDS = 20
# While Companion works it puts off sleep this often (Windows' shortest
# sleep timer is one minute).
AWAKE_PULSE_SECONDS = 20
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
FLASHW_TRAY = 0x2
FLASHW_TIMERNOFG = 0xC


def keep_awake(on, kernel32=None):
    """Put off sleep once (``on``) or allow sleep again; True if done.

    ``on`` resets Windows' idle timer one time only (no lasting request),
    so the caller asks again every AWAKE_PULSE_SECONDS while work runs: a
    Companion that is held by a DRS call that hangs stops asking, and the
    PC may sleep as usual. ``on=False`` also clears any lasting request.
    Only the system is kept awake; the screen may still turn off.
    """
    if kernel32 is None:
        if sys.platform != "win32":
            return False
        import ctypes
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.SetThreadExecutionState.restype = ctypes.c_uint32
        kernel32.SetThreadExecutionState.argtypes = (ctypes.c_uint32,)
    flags = ES_SYSTEM_REQUIRED if on else ES_CONTINUOUS
    return bool(kernel32.SetThreadExecutionState(flags))


def flash_own_window(pid, windows=None, flash=None):
    """Flash Companion's own taskbar button until it is looked at.

    Only when exactly one window of process ``pid`` can be told apart
    (as minimize_own_window); returns True if it was flashed.
    """
    if sys.platform != "win32" and windows is None:
        return False
    try:
        handles = pick_own_windows((windows or _top_windows)(), pid)
        if len(handles) != 1:
            return False
        (flash or _flash_handle)(handles[0])
        return True
    except Exception:  # noqa: BLE001 - not flashed; nothing else depends
        return False


def _flash_handle(hwnd):
    """Flash one window's taskbar button (not while it is in front)."""
    import ctypes
    from ctypes import wintypes

    class FlashInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("hwnd", wintypes.HWND),
                    ("dwFlags", wintypes.DWORD), ("uCount", wintypes.UINT),
                    ("dwTimeout", wintypes.DWORD)]
    user = ctypes.WinDLL("user32")
    user.GetForegroundWindow.restype = wintypes.HWND
    if user.GetForegroundWindow() == hwnd:
        return
    info = FlashInfo(ctypes.sizeof(FlashInfo), hwnd,
                     FLASHW_TRAY | FLASHW_TIMERNOFG, 0, 0)
    user.FlashWindowEx(ctypes.byref(info))


class AwakeWatch:
    """Keeps the PC awake while Companion works; flashes after long work.

    ``set_state(True)`` is called when work starts and again every
    AWAKE_PULSE_SECONDS while it goes on; ``set_state(False)`` once when
    it ends (and by clear()). While DRS is shown as not answering nothing
    is asked, so the PC may sleep. ``flash()`` runs when work that lasted
    at least LONG_JOB_SECONDS ends (not when DRS stops answering). A
    failing call never stops Companion.
    """

    def __init__(self, set_state, flash=None, clock=time.monotonic,
                 long_seconds=None):
        """Set up the watch (nothing is asked of Windows yet)."""
        self.set_state = set_state
        self.flash = flash
        self.clock = clock
        self.long_seconds = long_seconds
        self.on = False
        self.since = None  # when the work began
        self.pulsed = 0.0

    def _set(self, on):
        self.on = on
        if on:
            self.pulsed = self.clock()
        try:
            self.set_state(on)
        except Exception:  # noqa: BLE001 - sleep settings are not vital
            pass

    def update(self, busy, stuck=False):
        """Take one reading of "Companion is working" (and "DRS hangs")."""
        if busy and stuck:
            if self.on:
                self._set(False)  # no flash: the work has not finished
            return
        if busy and not self.on:
            self._set(True)
            if self.since is None:
                self.since = self.clock()
        elif busy and self.clock() - self.pulsed >= AWAKE_PULSE_SECONDS:
            self._set(True)
        elif not busy and self.on:
            self._set(False)
            limit = LONG_JOB_SECONDS if self.long_seconds is None \
                else self.long_seconds
            if self.flash is not None and \
                    self.clock() - self.since >= limit:
                try:
                    self.flash()
                except Exception:  # noqa: BLE001 - a flash is not vital
                    pass
        if not busy:
            self.since = None

    def clear(self):
        """Allow sleep again if it was held (every way out calls this)."""
        if self.on:
            self._set(False)


def _begin(controller, out):
    """Start the controller's DRS work once (the hold is over)."""
    with controller.lock:
        controller.held = False
        try:
            controller.begin()
        except Exception as error:  # noqa: BLE001 - keep the page alive
            _say(out, "Companion could not start its DRS work: %s" % error)


def run(controller, profile, open_window=True, out=None, find=None,
        popen=None, alert=None, close_wait=2.0, make_profile=None,
        command=None, minimizer=None, rescue=None, begin_after_page=False,
        hold_seconds=HOLD_SECONDS, awake=None, flasher=None):
    """Serve until the window closes or quit is asked; return exit code.

    ``find``, ``popen``, ``alert`` (a message box) and ``make_profile``
    are injected by tests; ``alert`` is None when a console shows output.
    ``command`` builds the window's command (default: Edge's).
    ``minimizer`` (pid -> bool) lets the controller minimize the opened
    window; only the real start passes it (minimize_own_window).
    ``rescue`` (port -> helper) starts the stuck-DRS helper once the server
    runs; only the real start passes it. Its failures are ignored.

    ``begin_after_page``: the controller was built without starting its
    DRS work. A DRS call that hangs stops all of Companion, so the first
    one waits until the page has been sent one state reply carrying the
    helper's details (any reply with no helper), or ``hold_seconds``
    have passed; then ``controller.begin()`` runs. With no window it runs
    at once; on a first start the first-start screen begins it instead.
    ``awake`` (on -> None) keeps the PC awake while the controller is busy
    and ``flasher`` (pid -> bool) flashes the window after long work; only
    the real start passes them.
    """
    out = out or sys.stdout
    find = find or find_edge
    popen = popen or subprocess.Popen
    server = CompanionServer(controller)
    server.start()
    if rescue is not None:
        try:
            server.rescue = rescue(server.port)
        except Exception:  # noqa: BLE001 - no helper; Companion carries on
            server.rescue = None
    window = None
    if open_window:
        edge = find()
        if edge is None:
            _say(out, "Microsoft Edge was not found; open this address in "
                 "a browser:")
            if alert is not None:
                alert("Microsoft Edge was not found. Open this address in "
                      "a browser:\n\n%s\n\nTo stop Companion, press Close "
                      "Companion on that page." % server.url)
        else:
            (make_profile or _make_profile)(profile)
            window = popen((command or edge_command)(edge, server.url,
                                                     profile))
            attach_minimizer(controller, window, minimizer)
    hold_until = None
    if begin_after_page and not controller.first_start:
        if window is None:
            _begin(controller, out)
        else:
            controller.held = True
            hold_until = time.monotonic() + hold_seconds
    watch = None
    if awake is not None:
        pid = getattr(window, "pid", None)
        flash = (lambda: flasher(pid)) if flasher and pid else None
        watch = AwakeWatch(awake, flash)
    _say(out, server.url)
    follow = WindowWatch(window, time.monotonic())
    try:
        while True:
            follow.tick(time.monotonic(), server.last_seen)
            if should_stop(controller, server, window, watch=follow):
                break
            controller.pump()
            if hold_until is not None and (
                    server.page_ready.is_set() or
                    time.monotonic() >= hold_until):
                hold_until = None
                _begin(controller, out)
            if watch is not None:
                watch.update(bool(getattr(controller, "busy", False)),
                             bool(getattr(controller, "not_answering",
                                          False)))
            time.sleep(0.1)
    except KeyboardInterrupt:
        while not controller.can_quit():
            _say(out, "Resolve is still working; waiting for it to finish.")
            controller.wait_idle(5)
    finally:
        if watch is not None:
            watch.clear()
        asked = controller.stopping.is_set()  # Close Companion was pressed
        server.shutdown()
        server.server_close()
        controller.shutdown()
        if asked:
            close_window(window, close_wait)
        _close_rescue(server)
    return 0


def _close_rescue(server):
    """Let the stuck-DRS helper go; any trouble with it is ignored."""
    helper, server.rescue = server.rescue, None
    if helper is not None:
        try:
            helper.close()
        except Exception:  # noqa: BLE001 - it exits when Companion does
            pass


def _say(out, text):
    """Print a line if there is anywhere to print it (not under pythonw)."""
    if out is not None:
        print(text, flush=True, file=out)
