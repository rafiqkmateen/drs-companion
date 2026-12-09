"""Folder locations and the export-folder rules.

Every location is built at run time from environment variables or from
Windows itself; nothing personal is written into the code. Functions take the
environment and helpers as parameters so tests can point them anywhere.
"""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass

# Windows Known Folder IDs (KNOWNFOLDERID, Microsoft documentation). The test
# suite checks each one resolves to the matching folder on Windows.
KNOWN_FOLDER_IDS = {
    "downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
    "videos": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}",
    "desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
}

_BMD = ("Blackmagic Design", "DaVinci Resolve")


def _shell_known_folder(folder_id):
    """Ask Windows for a known folder path; return None if that fails."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                        ("Data3", wintypes.WORD),
                        ("Data4", ctypes.c_ubyte * 8)]

        guid = GUID()
        ole32 = ctypes.OleDLL("ole32")
        ole32.CLSIDFromString(ctypes.c_wchar_p(folder_id), ctypes.byref(guid))
        out = ctypes.c_wchar_p()
        shell32 = ctypes.WinDLL("shell32")
        shell32.SHGetKnownFolderPath.argtypes = [
            ctypes.POINTER(GUID), wintypes.DWORD, wintypes.HANDLE,
            ctypes.POINTER(ctypes.c_wchar_p)]
        shell32.SHGetKnownFolderPath.restype = ctypes.c_long
        result = shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None,
                                              ctypes.byref(out))
        try:
            if result != 0:
                return None
            return out.value
        finally:
            ole32.CoTaskMemFree(out)
    except (OSError, AttributeError, ValueError):
        return None


def known_folder(key, resolver=None):
    """Return the Windows folder for ``key`` (downloads, videos, desktop)."""
    resolver = resolver or _shell_known_folder
    return resolver(KNOWN_FOLDER_IDS[key]) or None


def _env(env):
    return os.environ if env is None else env


def _profile_folder(key, name, env, resolver):
    found = known_folder(key, resolver)
    if found:
        return found
    profile = _env(env).get("USERPROFILE")
    return os.path.join(profile, name) if profile else None


def downloads_folder(env=None, resolver=None):
    """Return the Downloads folder (Windows first, then the profile)."""
    return _profile_folder("downloads", "Downloads", env, resolver)


def videos_folder(env=None, resolver=None):
    """Return the Videos folder (Windows first, then the profile)."""
    return _profile_folder("videos", "Videos", env, resolver)


def desktop_folder(env=None, resolver=None):
    """Return the Desktop folder (Windows first, then the profile)."""
    return _profile_folder("desktop", "Desktop", env, resolver)


def resolve_lut_root(env=None):
    """Return Resolve's master LUT folder under %PROGRAMDATA%."""
    base = _env(env).get("PROGRAMDATA")
    if not base:
        return None
    return os.path.join(base, *_BMD, "Support", "LUT")


def template_roots(env=None):
    """Return Resolve's Fusion template folders (user's, then all users')."""
    env = _env(env)
    roots = []
    if env.get("APPDATA"):
        roots.append(os.path.join(env["APPDATA"], *_BMD, "Support", "Fusion",
                                  "Templates"))
    if env.get("PROGRAMDATA"):
        roots.append(os.path.join(env["PROGRAMDATA"], *_BMD, "Fusion",
                                  "Templates"))
    return roots


def resolve_script_modules(env=None):
    """Return the folder holding Resolve's DaVinciResolveScript module."""
    base = _env(env).get("PROGRAMDATA")
    if not base:
        return None
    return os.path.join(base, *_BMD, "Support", "Developer", "Scripting",
                        "Modules")


def resolve_script_lib(env=None):
    """Return the path of Resolve's fusionscript.dll."""
    base = _env(env).get("PROGRAMFILES")
    if not base:
        return None
    return os.path.join(base, *_BMD, "fusionscript.dll")


def resolve_executable(env=None):
    """Return the path of Resolve.exe."""
    base = _env(env).get("PROGRAMFILES")
    if not base:
        return None
    return os.path.join(base, *_BMD, "Resolve.exe")


def app_folder():
    """Return the folder that holds the drs_companion package."""
    return os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))


def find_ffmpeg(app_dir, which=shutil.which):
    """Return ffmpeg from the app's bin folder, else from PATH, else None."""
    local = os.path.join(app_dir, "bin", "ffmpeg.exe")
    if os.path.isfile(local):
        return local
    return which("ffmpeg") or None


@dataclass(frozen=True)
class FolderResult:
    """Outcome of making sure a folder exists."""

    ok: bool
    created: bool
    message: str


def ensure_folder(path, makedirs=os.makedirs):
    """Make sure ``path`` is a folder, creating it when missing.

    Never chooses a different folder: if this one cannot be made, the result
    says so in plain words.
    """
    if not path or not str(path).strip():
        return FolderResult(False, False, "No export folder has been chosen.")
    if os.path.isdir(path):
        return FolderResult(True, False, "")
    if os.path.exists(path):
        return FolderResult(False, False,
                            "%s is a file, not a folder." % path)
    try:
        makedirs(path, exist_ok=True)
    except OSError as error:
        reason = getattr(error, "strerror", None) or str(error)
        return FolderResult(False, False, "The folder %s could not be created "
                            "(%s)." % (path, reason))
    return FolderResult(True, True, "Created the folder %s." % path)


@dataclass(frozen=True)
class ExportDecision:
    """What to do about the export folder at start-up.

    ``ask`` means show the folder question, pre-filled with ``prefill``.
    Otherwise ``folder`` is ready to use.
    """

    ask: bool
    prefill: str | None
    folder: str | None
    message: str


def decide_export_folder(saved, env=None, makedirs=os.makedirs):
    """Decide the export folder from the saved setting."""
    if not saved:
        return ExportDecision(True, None, None, "")
    result = ensure_folder(saved, makedirs=makedirs)
    if not result.ok:
        return ExportDecision(True, saved, None, result.message +
                              " Choose where exports should go.")
    message = ""
    if result.created:
        message = "The export folder %s was missing and was created again." \
            % saved
    return ExportDecision(False, saved, saved, message)
