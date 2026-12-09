"""Start-up helpers: locations, the desktop shortcut and the command line.

Every outside location is gathered in ``Places`` so tests and picture runs
can point all of them inside a sandbox folder.
"""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
from dataclasses import dataclass, field

from drs_companion.logic import paths, shortcut

MIN_PYTHON = (3, 10)
SHOWN_PROFILE = r"C:\Users\you"
# The browser the person picked, kept beside Launch_DRS_Companion.bat.
BROWSER_FILE = "browser.txt"
BROWSERS = {"chrome": ("Google Chrome", "https://www.google.com/chrome/"),
            "edge": ("Microsoft Edge",
                     "https://www.microsoft.com/edge/download")}
# Each browser's window has its own profile under %LOCALAPPDATA%.
PROFILE_ROOT = "DRS Companion profiles"
PROFILE_NAMES = {"chrome": "Chrome", "edge": "Edge"}
# Setup leaves this file in the app folder: the next start may add the
# desktop shortcut again (uninstall removed it but kept the settings).
SHORTCUT_MARK = "add_shortcut.txt"
# Setup leaves this one when "Create a desktop icon" was unticked.
NO_SHORTCUT_MARK = "no_shortcut.txt"


@dataclass
class Places:
    """Every folder and file the app touches outside its own code."""

    app_folder: str
    config_path: str
    desktop: str | None
    downloads: str | None
    lut_root: str | None
    template_roots: list = field(default_factory=list)
    ffmpeg_dir: str = ""
    env: dict = field(default_factory=dict)
    sandbox: bool = False
    profile: str | None = None
    videos: str | None = None  # detected through Windows like Downloads

    @classmethod
    def real(cls, app_folder, env=None, resolver=None):
        """Return the real locations on this computer."""
        env = dict(os.environ if env is None else env)
        return cls(app_folder=app_folder,
                   config_path=os.path.join(app_folder, "config.json"),
                   desktop=paths.desktop_folder(env, resolver),
                   downloads=paths.downloads_folder(env, resolver),
                   lut_root=paths.resolve_lut_root(env),
                   template_roots=paths.template_roots(env),
                   ffmpeg_dir=app_folder, env=env,
                   profile=env.get("USERPROFILE"),
                   videos=paths.videos_folder(env, resolver))

    @classmethod
    def sandbox(cls, root):
        """Return locations that all sit inside ``root`` (tests, pictures)."""
        root = os.path.abspath(root)
        profile = os.path.join(root, "Profile")
        env = {"USERPROFILE": profile,
               "PROGRAMDATA": os.path.join(root, "ProgramData"),
               "APPDATA": os.path.join(root, "AppData"),
               "PROGRAMFILES": os.path.join(root, "ProgramFiles")}
        return cls(app_folder=root,
                   config_path=os.path.join(root, "config.json"),
                   desktop=os.path.join(root, "Desktop"),
                   downloads=os.path.join(root, "Downloads"),
                   lut_root=paths.resolve_lut_root(env),
                   template_roots=paths.template_roots(env),
                   ffmpeg_dir=root, env=env, sandbox=True, profile=profile,
                   videos=os.path.join(profile, "Videos"))

    def show(self, path):
        """Return ``path`` as shown on screen (sandbox: a neutral profile)."""
        if not path:
            return ""
        # "is True": the classmethod sandbox() shadows the field's default,
        # so on real places self.sandbox is that (truthy) method.
        if self.sandbox is True and self.profile and \
                path.lower().startswith(self.profile.lower()):
            return SHOWN_PROFILE + path[len(self.profile):]
        return path


def short_path(path, parts=2):
    """Return only the last folders of a long path, after an ellipsis."""
    if not path:
        return ""
    pieces = [p for p in path.replace("/", "\\").split("\\") if p]
    if len(pieces) <= parts + 1:
        return path
    return "…\\" + "\\".join(pieces[-parts:])


def powershell_exe():
    """Return Windows PowerShell's full path, or "powershell" to use PATH."""
    root = os.environ.get("SystemRoot") or os.environ.get("windir")
    if root:
        path = os.path.join(root, "System32", "WindowsPowerShell", "v1.0",
                            "powershell.exe")
        if os.path.isfile(path):
            return path
    return "powershell"


def _powershell(script, env_extra, runner=subprocess.run):
    env = dict(os.environ)
    env.update(env_extra)
    done = runner([powershell_exe(), "-NoProfile", "-NonInteractive",
                   "-Command", script], capture_output=True, text=True,
                  env=env, timeout=60,
                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if done.returncode != 0:
        raise OSError((done.stderr or "PowerShell failed").strip())
    return done.stdout


def read_shortcut(path):
    """Return the ShortcutInfo of the ``.lnk`` at ``path`` (Windows)."""
    script = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut("
              "$env:DRS_LNK); @{t=$s.TargetPath;w=$s.WorkingDirectory;"
              "i=$s.IconLocation;d=$s.Description} | ConvertTo-Json")
    data = json.loads(_powershell(script, {"DRS_LNK": path}) or "{}")
    icon = (data.get("i") or "").rsplit(",", 1)[0]
    return shortcut.ShortcutInfo(data.get("t") or "", data.get("w") or "",
                                 icon, data.get("d") or "")


def write_shortcut(path, info):
    """Write ``info`` as the ``.lnk`` at ``path`` (Windows)."""
    script = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut("
              "$env:DRS_LNK); $s.TargetPath=$env:DRS_TARGET; "
              "$s.WorkingDirectory=$env:DRS_DIR; "
              "$s.IconLocation=$env:DRS_ICON + ',0'; "
              "$s.Description=$env:DRS_DESC; $s.Save()")
    _powershell(script, {"DRS_LNK": path, "DRS_TARGET": info.target,
                         "DRS_DIR": info.working_dir, "DRS_ICON": info.icon,
                         "DRS_DESC": info.description})


def ensure_shortcut(desktop, app_folder, reader=None, writer=None,
                    repair_only=False):
    """Create or repair our desktop shortcut; return (action, message).

    With ``repair_only`` (every start after the first) a missing shortcut
    is left missing, and only our own moved shortcut is repaired.
    """
    if os.path.isfile(os.path.join(app_folder, NO_SHORTCUT_MARK)):
        repair_only = True  # never add one the person said no to
    if not desktop or not os.path.isdir(desktop):
        if repair_only:
            return "skip", ""
        return "failed", "The desktop folder could not be found, so no " \
            "shortcut was added."
    reader = reader or read_shortcut
    writer = writer or write_shortcut
    path = os.path.join(desktop, shortcut.SHORTCUT_NAME)
    wanted = shortcut.wanted_shortcut(app_folder)
    try:
        existing = reader(path) if os.path.exists(path) else None
        action = shortcut.decide(existing, wanted,
                                 target_exists=os.path.exists)
        if action == "create" and repair_only:
            return "skip", ""
        if action in ("create", "repair"):
            writer(path, wanted)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        return "failed", "The desktop shortcut could not be written (%s)." \
            % error
    messages = {
        "create": "A DRS Companion shortcut was added to the desktop.",
        "repair": "The DRS Companion desktop shortcut was repaired.",
        "ok": "",
        "leave": "" if repair_only else
                 "A different shortcut called DRS Companion is on the "
                 "desktop; it was left alone.",
    }
    return action, messages[action]


def machine_name():
    """Return this computer's name (to know where the shortcut was made)."""
    return os.environ.get("COMPUTERNAME") or platform.node() or "this computer"


def shortcut_mode(saved_machine, this_machine):
    """Return "full" (may add the shortcut) or "repair" (only repair).

    The shortcut is added once per computer: a copy moved to another laptop
    together with its config.json gets one there too.
    """
    return "repair" if saved_machine and saved_machine == this_machine \
        else "full"


# Only one Companion at a time. Setup and uninstall look for this same
# name (no prefix: this Windows session only) and ask to close Companion.
LOCK_NAME = "DRSCompanionRunning_B0C9BE18"
ERROR_ALREADY_EXISTS = 183
ALREADY_RUNNING_TEXT = ("DRS Companion is already running. If you have just "
                        "closed its window, wait a few seconds, then start "
                        "it again. If you closed it while DRS was "
                        "rendering, it closes by itself when the render "
                        "ends. If this message keeps coming back, DRS may "
                        "be stuck: close DRS (if it does not close, end "
                        "DaVinci Resolve in Task Manager), wait a few "
                        "seconds, then start Companion again.")
_HELD = {}  # name -> handle, kept for the life of the process


def hold_single_lock(name=LOCK_NAME, kernel32=None, last_error=None):
    """Take the one-copy lock; return False if another copy holds it.

    A lock that cannot be made (not Windows, or any error) returns True:
    Companion never refuses to start on doubt. The handle is kept until
    the process ends, when Windows frees it (also after a forced close).
    It is not inherited, so the helper, the browser and ffmpeg never hold
    it.
    """
    if kernel32 is None:
        if sys.platform != "win32":
            return True
        try:
            import ctypes
            from ctypes import wintypes
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateMutexW.restype = wintypes.HANDLE
            kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL,
                                              wintypes.LPCWSTR)
            kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
            last_error = ctypes.get_last_error
        except Exception:  # noqa: BLE001 - no lock; never block on doubt
            return True
    try:
        handle = kernel32.CreateMutexW(None, False, name)
        error = last_error() if last_error is not None else 0
    except Exception:  # noqa: BLE001 - no lock; never block on doubt
        return True
    if not handle:
        return True
    if error == ERROR_ALREADY_EXISTS:
        try:
            kernel32.CloseHandle(handle)
        except Exception:  # noqa: BLE001 - freed when this copy exits
            pass
        return False
    _HELD[name] = handle
    return True


def python_ok(version=None):
    """Return True for Python 3.10 or later."""
    return tuple((version or sys.version_info)[:2]) >= MIN_PYTHON


def read_browser(folder):
    """Return the browser picked in ``folder``'s browser.txt, or None.

    The file holds ``chrome`` or ``edge``; case, spaces, line ends and a
    byte-order mark do not matter. Anything else counts as no pick.
    """
    try:
        with open(os.path.join(folder, BROWSER_FILE), encoding="utf-8-sig",
                  errors="replace") as handle:
            choice = handle.read().strip().lower()
    except OSError:
        return None
    return choice if choice in BROWSERS else None


def save_browser(folder, choice):
    """Write ``choice`` (chrome or edge) to ``folder``'s browser.txt."""
    with open(os.path.join(folder, BROWSER_FILE), "w",
              encoding="ascii") as handle:
        handle.write(choice + "\n")


def _windows_user32():
    """Return user32 with the types the browser box needs (own copy)."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32")
    result = ctypes.c_ssize_t
    hook_proc = ctypes.WINFUNCTYPE(result, ctypes.c_int, wintypes.WPARAM,
                                   wintypes.LPARAM)
    user32.SetWindowsHookExW.restype = wintypes.HHOOK
    user32.SetWindowsHookExW.argtypes = (ctypes.c_int, hook_proc,
                                         wintypes.HINSTANCE, wintypes.DWORD)
    user32.CallNextHookEx.restype = result
    user32.CallNextHookEx.argtypes = (wintypes.HHOOK, ctypes.c_int,
                                      wintypes.WPARAM, wintypes.LPARAM)
    user32.SetDlgItemTextW.argtypes = (wintypes.HWND, ctypes.c_int,
                                       wintypes.LPCWSTR)
    user32.UnhookWindowsHookEx.argtypes = (wintypes.HHOOK,)
    user32.MessageBoxW.argtypes = (wintypes.HWND, wintypes.LPCWSTR,
                                   wintypes.LPCWSTR, wintypes.UINT)
    thread = ctypes.windll.kernel32.GetCurrentThreadId()
    return user32, hook_proc, thread


# The browser box's buttons: Yes becomes Chrome, No becomes Edge.
BROWSER_BUTTONS = ((6, "&Chrome"), (7, "&Edge"))


def ask_browser(user32=None):
    """Ask in a Windows box which browser to use; return it or None.

    The buttons say Chrome, Edge and Cancel; closing the box is Cancel, so
    nothing is picked. ``user32`` is replaced by tests.
    """
    hook_proc, thread = (lambda proc: proc), 0
    if user32 is None:
        user32, hook_proc, thread = _windows_user32()
    hook = []

    def on_event(code, wparam, lparam):
        if code == 5:  # the box is about to show: name its buttons
            for button, label in BROWSER_BUTTONS:
                user32.SetDlgItemTextW(wparam, button, label)
        return user32.CallNextHookEx(hook[0] if hook else None, code,
                                     wparam, lparam)
    proc = hook_proc(on_event)  # kept alive until the box has closed
    handle = user32.SetWindowsHookExW(5, proc, None, thread)
    if handle:
        hook.append(handle)
        text = ("Which browser should DRS Companion open in: Google Chrome "
                "or Microsoft Edge?")
    else:  # the buttons cannot be renamed: say which is which
        text = ("Which browser should DRS Companion open in?\n\n"
                "Yes: Google Chrome\nNo: Microsoft Edge")
    try:
        # 0x3 three buttons; 0x20 a question icon; 0x40000 in front.
        answer = user32.MessageBoxW(None, text, "DRS Companion",
                                    0x3 | 0x20 | 0x40000)
    finally:
        if handle:
            user32.UnhookWindowsHookEx(handle)
    return {6: "chrome", 7: "edge"}.get(answer)


def choose_browser(folder, ask=ask_browser):
    """Return the picked browser; with no pick, ask once and remember it.

    Returns None when the question is cancelled (nothing is saved).
    """
    choice = read_browser(folder)
    if choice is None:
        choice = ask()
        if choice in BROWSERS:
            try:
                save_browser(folder, choice)
            except OSError:
                pass  # used now; asked again next time
        else:
            choice = None
    return choice


def missing_browser_text(choice):
    """Return the plain words for a picked browser that is not installed."""
    name, address = BROWSERS[choice]
    return ("%s was not found. Install it from %s, then start DRS "
            "Companion again." % (name, address))


def profile_folder(choice, env=None, fallback=""):
    """Return Companion's own profile folder for ``choice``'s window."""
    env = os.environ if env is None else env
    return os.path.join(env.get("LOCALAPPDATA") or fallback, PROFILE_ROOT,
                        PROFILE_NAMES[choice])


def check_ready(print_line=print, folder=None, find=None):
    """Say whether Python and the picked browser are ready; return 0 or 1.

    With no pick yet it says the browser is asked for at the first start.
    """
    if not python_ok():
        print_line("Python %d.%d or later is needed." % MIN_PYTHON)
        return 1
    choice = read_browser(folder or paths.app_folder())
    if choice is None:
        print_line("No browser is picked yet; DRS Companion asks which "
                   "browser to use when it first opens.")
    else:
        if find is None:
            from drs_companion.web import launch
            find = launch.find_browser
        if find(choice) is None:
            print_line(missing_browser_text(choice))
            return 1
        print_line("%s was found." % BROWSERS[choice][0])
    print_line("DRS Companion is ready to start.")
    return 0
