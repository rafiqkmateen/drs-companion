"""Project-wide rules: Python 3.10 syntax, no personal paths, folder names.

Covers Python 3.10+, no user name or personal path in code, and the
backup rule that no folder inside the package, tests or docs is named
lib, bin or backup.
"""

import ast
import os
import unittest

from tests.helpers import PROJECT_DIR

SOURCE_DIRS = ("drs_companion", "tests")
CHECKED_DIRS = ("drs_companion", "tests", "docs")
SKIP_PARTS = {"__pycache__", "_work"}


def source_files(extensions=(".py",), dirs=SOURCE_DIRS):
    for top in dirs:
        for folder, subdirs, names in os.walk(os.path.join(PROJECT_DIR, top)):
            subdirs[:] = [d for d in subdirs if d not in SKIP_PARTS]
            for name in names:
                if name.lower().endswith(extensions):
                    yield os.path.join(folder, name)


class SourceRuleTests(unittest.TestCase):
    def test_every_file_parses_as_python_3_10(self):
        files = list(source_files())
        self.assertGreater(len(files), 10)
        for path in files:
            with open(path, encoding="utf-8") as handle:
                ast.parse(handle.read(), filename=path,
                          feature_version=(3, 10))

    def test_no_personal_profile_path_in_code_or_config(self):
        profile = os.environ.get("USERPROFILE") or os.path.expanduser("~")
        user = os.path.basename(profile.rstrip("\\/"))
        needles = [profile.lower(), ("\\users\\" + user).lower(),
                   ("/users/" + user).lower()]
        for path in source_files((".py", ".json", ".bat", ".md", ".html"),
                                 CHECKED_DIRS):
            with open(path, encoding="utf-8", errors="replace") as handle:
                text = handle.read().lower()
            for needle in needles:
                self.assertNotIn(needle, text, path)

    def test_lines_fit_pep8_length(self):
        long_lines = []
        for path in source_files():
            with open(path, encoding="utf-8") as handle:
                for number, line in enumerate(handle, 1):
                    if len(line.rstrip("\n")) > 79:
                        long_lines.append("%s:%d" % (path, number))
        self.assertEqual(long_lines, [])

    def test_public_items_have_pep257_docstrings(self):
        missing = []
        for path in source_files(dirs=("drs_companion",)):
            with open(path, encoding="utf-8") as handle:
                tree = ast.parse(handle.read())
            items = [("module", tree)]
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and \
                        not node.name.startswith("_"):
                    items.append((node.name, node))
                if isinstance(node, ast.ClassDef) and \
                        not node.name.startswith("_"):
                    items.extend((node.name + "." + sub.name, sub)
                                 for sub in node.body
                                 if isinstance(sub, ast.FunctionDef) and
                                 (not sub.name.startswith("_") or
                                  sub.name == "__init__"))
            for name, node in items:
                doc = ast.get_docstring(node)
                first = (doc or "").strip().splitlines()[:1]
                if not first or not first[0].endswith("."):
                    missing.append("%s: %s" % (path, name))
        self.assertEqual(missing, [])

    def test_no_folder_named_lib_bin_or_backup_inside(self):
        for top in CHECKED_DIRS:
            for folder, subdirs, _ in os.walk(os.path.join(PROJECT_DIR, top)):
                for name in subdirs:
                    self.assertNotIn(name.lower(), {"lib", "bin", "backup"},
                                     os.path.join(folder, name))


if __name__ == "__main__":
    unittest.main()
