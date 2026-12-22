import ast
import os
import re
import runpy
import sys
import tempfile
import types
import unittest
from unittest import mock

PICO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def read(*path):
    with open(os.path.join(PICO, *path), encoding="utf-8") as f:
        return f.read()


def shipped_modules():
    return re.search(r"^MODULES=\((.*?)\)", read("deploy.sh"), re.M).group(1).split()


class FirmwareFilesTest(unittest.TestCase):
    def test_every_module_the_app_imports_is_shipped(self):
        imported = {a.name for node in ast.walk(ast.parse(read("app.py")))
                    if isinstance(node, ast.Import) for a in node.names}
        ours = {n[:-3] for n in os.listdir(PICO) if n.endswith(".py")} - {"main", "app"}
        self.assertEqual(imported & ours, set(shipped_modules()) - {"app"})

    def test_setup_page_lists_every_file_of_an_update(self):
        page = read("..", "..", "frontend", "src", "pages", "SetupPage.jsx")
        listed = re.search(r"Upload a zip.*?</div>", page, re.S).group(0)
        for name in [m + ".mpy" for m in shipped_modules()] + [
                "main.py", "index.html", "favicon.svg", "setup.html",
                "assets/index.js", "assets/index.css", "manifest.json"]:
            self.assertRegex(listed, r"(?<![\w.])" + re.escape(name))


class BootStubTest(unittest.TestCase):
    def boot(self, *files):
        """Run main.py on a flash holding `files`. Returns what the app finds."""
        here = os.getcwd()
        with tempfile.TemporaryDirectory() as flash:
            for name in files:
                open(os.path.join(flash, name), "w").close()
            os.chdir(flash)
            try:
                with mock.patch.dict(sys.modules, {"app": types.ModuleType("app")}):
                    runpy.run_path(os.path.join(PICO, "main.py"))
                return sorted(os.listdir())
            finally:
                os.chdir(here)

    def test_sources_that_would_hide_compiled_modules_are_removed(self):
        self.assertEqual(self.boot("main.py", "app.mpy", "app.py", "layout.mpy", "layout.py"),
                         ["app.mpy", "layout.mpy", "main.py"])

    def test_other_files_stay(self):
        files = ["app.mpy", "extra.py", "layout.py", "main.py", "wifi_config.json"]
        self.assertEqual(self.boot(*files), files)


if __name__ == "__main__":
    unittest.main()
