"""Checks the app's own table of Resolve calls.

The table is checked in because Blackmagic's ``.pyi`` must never be copied
into the project. When the ``.pyi`` is installed (on a laptop with Resolve),
the table is compared with it; elsewhere (for example on GitHub) that part is
skipped.
"""

import ast
import os
import unittest

from drs_companion.adapter import api_table as api


def find_pyi():
    """Return the installed DaVinciResolveScript.pyi path, or None."""
    base = os.environ.get("PROGRAMDATA")
    if not base:
        return None
    path = os.path.join(base, "Blackmagic Design", "DaVinci Resolve",
                        "Support", "Developer", "Scripting",
                        "DaVinciResolveScript.pyi")
    return path if os.path.isfile(path) else None


class TableShapeTests(unittest.TestCase):
    def test_parameters_are_name_and_required_flag(self):
        for cls, methods in api.CALLS.items():
            for name, params in methods.items():
                self.assertTrue(name[:1].isupper(), (cls, name))
                for param in params:
                    self.assertEqual(len(param), 2, (cls, name, param))
                    self.assertIsInstance(param[0], str)
                    self.assertIsInstance(param[1], bool)
                required = [p[1] for p in params]
                # Required parameters never follow optional ones.
                self.assertEqual(required, sorted(required, reverse=True),
                                 (cls, name))

    def test_dict_arguments_point_at_known_calls_and_keys(self):
        for (cls, method, param), (typed, _is_list) in api.DICT_ARGS.items():
            names = [p[0] for p in api.CALLS[cls][method]]
            self.assertIn(param, names, (cls, method))
            self.assertIn(typed, api.KEYS)

    def test_no_destructive_project_calls(self):
        # The app never deletes timelines, clips, render jobs or projects,
        # except where listed in ``allowed``.
        banned = {"DeleteTimelines", "DeleteClips", "DeleteRenderJob",
                  "DeleteAllRenderJobs", "DeleteProject", "DeleteFolders",
                  "DeleteMarkersByColor", "DeleteMarkerAtFrame",
                  "ClearTranscription", "SetClipProperty", "SetMarkInOut",
                  "ClearMarkInOut", "AddMarker", "Quit", "SetSettings",
                  "CloseProject"}
        # DeleteRenderJob: only for the app's own jobs (see
        # test_adapter_fixes). DeleteProject and CloseProject: changed on
        # purpose in 0.4.5 for the Projects list's Delete only, which the
        # person confirms (see test_045_projects and test_adapter_safety).
        allowed = {("Timeline", "DeleteClips"), ("Timeline", "SetSettings"),
                   ("Project", "DeleteRenderJob"), ("Resolve", "Quit"),
                   ("ProjectManager", "DeleteProject"),
                   ("ProjectManager", "CloseProject")}
        for table in (api.CALLS, api.DEPRECATED_CALLS):
            for cls, methods in table.items():
                for name in methods:
                    if name in banned:
                        self.assertIn((cls, name), allowed)

    def test_deprecated_calls_are_only_the_project_rate_pair(self):
        self.assertEqual(api.DEPRECATED_CALLS,
                         {"Project": {
                             "GetSetting": (("settingName", api.OPT),),
                             "SetSetting": (("settingName", api.REQ),
                                            ("settingValue", api.REQ))}})
        for cls, methods in api.DEPRECATED_CALLS.items():
            for name in methods:
                self.assertNotIn(name, api.CALLS.get(cls, {}))

    def test_import_media_takes_plain_paths(self):
        # Resolve 21.2.0.6: the dict form returned nothing.
        self.assertNotIn(("MediaPool", "ImportMedia", "clipInfos"),
                         api.DICT_ARGS)


class ParsedStub:
    """Classes, methods and TypedDict keys read from the ``.pyi``."""

    def __init__(self, text):
        tree = ast.parse(text)
        self.methods = {}
        self.attributes = {}
        self.typed = {}
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                methods = {}
                attrs = set()
                for item in node.body:
                    if isinstance(item, ast.FunctionDef):
                        methods[item.name] = item
                    elif isinstance(item, ast.AnnAssign) and isinstance(
                            item.target, ast.Name):
                        attrs.add(item.target.id)
                self.methods[node.name] = methods
                self.attributes[node.name] = attrs
                if any(ast.unparse(b) == "TypedDict" for b in node.bases):
                    self.typed[node.name] = attrs
            elif isinstance(node, ast.Assign) and \
                    isinstance(node.value, ast.Call):
                call = node.value
                if ast.unparse(call.func) == "TypedDict" and \
                        len(call.args) > 1 and \
                        isinstance(call.args[1], ast.Dict):
                    keys = {k.value for k in call.args[1].keys
                            if isinstance(k, ast.Constant)}
                    self.typed[node.targets[0].id] = keys

    def params(self, cls, method):
        func = self.methods[cls][method]
        args = func.args.args[1:]
        first_default = len(args) - len(func.args.defaults)
        return [(a.arg, i < first_default) for i, a in enumerate(args)], func


@unittest.skipUnless(find_pyi(), "DaVinciResolveScript.pyi is not installed")
class CompareWithInstalledStubTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(find_pyi(), encoding="utf-8") as handle:
            cls.stub = ParsedStub(handle.read())

    def test_every_call_exists_with_the_same_parameters(self):
        for cls, methods in api.CALLS.items():
            self.assertIn(cls, self.stub.methods, cls)
            for name, params in methods.items():
                self.assertIn(name, self.stub.methods[cls], (cls, name))
                expected, _ = self.stub.params(cls, name)
                self.assertEqual(list(params), expected, (cls, name))

    def test_live_script_calls_exist_with_the_same_parameters(self):
        for cls, methods in api.LIVE_SCRIPT_CALLS.items():
            for name, params in methods.items():
                self.assertIn(name, self.stub.methods[cls], (cls, name))
                expected, _ = self.stub.params(cls, name)
                self.assertEqual(list(params), expected, (cls, name))

    def test_dict_argument_types_match(self):
        for (cls, method, param), (typed, is_list) in api.DICT_ARGS.items():
            _, func = self.stub.params(cls, method)
            arg = [a for a in func.args.args if a.arg == param][0]
            text = ast.unparse(arg.annotation)
            self.assertIn(typed, text, (cls, method, param))
            self.assertEqual(text.startswith("list["), is_list,
                             (cls, method, param))

    def test_every_key_exists(self):
        for typed, keys in api.KEYS.items():
            self.assertIn(typed, self.stub.typed, typed)
            missing = set(keys) - self.stub.typed[typed]
            self.assertEqual(missing, set(), typed)

    def test_constants_exist(self):
        missing = set(api.CONSTANTS) - self.stub.attributes["Resolve"]
        self.assertEqual(missing, set())


if __name__ == "__main__":
    unittest.main()
