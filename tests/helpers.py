"""Shared helpers for the tests.

Temporary folders are made inside the project (``tests\\_work``) and always
removed, so tests never write to the user profile, the desktop or any Resolve
folder.
"""

import os
import shutil
import uuid
import zipfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(TESTS_DIR)
WORK_ROOT = os.path.join(TESTS_DIR, "_work")


class TempDir:
    """Context manager giving a fresh folder under ``tests\\_work``."""

    def __enter__(self):
        """Create and return the folder path."""
        self.path = os.path.join(WORK_ROOT, uuid.uuid4().hex[:12])
        os.makedirs(self.path)
        return self.path

    def __exit__(self, *exc):
        """Remove the folder, and the work root when it is empty."""
        shutil.rmtree(self.path, ignore_errors=True)
        try:
            os.rmdir(WORK_ROOT)
        except OSError:
            pass
        return False


def write_file(path, text="", binary=None):
    """Write a file, creating its folders, and return its path."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if binary is not None:
        with open(path, "wb") as handle:
            handle.write(binary)
    else:
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
    return path


def setting_text(macro_name):
    """Return a small invented Fusion macro text using ``macro_name``."""
    return (
        "{\n\tTools = ordered() {\n\t\t%s = MacroOperator {\n"
        "\t\t\tInputs = ordered() { },\n\t\t},\n\t},\n}\n" % macro_name
    )


def make_pack(path, entries):
    """Write an invented ``.drfx`` pack holding ``entries`` (name -> text)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with zipfile.ZipFile(path, "w") as pack:
        for name, text in entries.items():
            pack.writestr(name, text)
    return path


def find_ffmpeg_for_tests():
    """Return an ffmpeg path from the project's bin folder or PATH, or None."""
    local = os.path.join(PROJECT_DIR, "bin", "ffmpeg.exe")
    if os.path.isfile(local):
        return local
    return shutil.which("ffmpeg")


def choose_demo(controller):
    """Choose the practice project's color files and render presets."""
    from drs_companion.testing import demo
    chosen = controller.settings
    chosen.lut = chosen.photo_lut = demo.SAMPLE_LUT
    chosen.render_preset = "Sample Video"
    chosen.still_preset = "Sample Still"
