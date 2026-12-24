"""Where --emit-script writes, what it refuses, and what it returns."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests.support import code_cell, make_notebook, run_cli

from nbexport import cli


PKG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MINE = 'print("mine")\n'


class OutputCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="nbexport_")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def path(self, name):
        return os.path.join(self.dir, name)

    def write(self, name, text):
        with open(self.path(name), "w", encoding="utf-8", newline="") as f:
            f.write(text)
        return self.path(name)

    def read(self, name):
        with open(self.path(name), "r", encoding="utf-8", newline="") as f:
            return f.read()

    def notebook(self, name="a.ipynb", source="x = 1\n"):
        return self.write(name, make_notebook(cells=[code_cell(source)]))

    def usage_error(self, *argv):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as caught:
                run_cli(argv)
        self.assertEqual(caught.exception.code, 2)
        return err.getvalue()


class ExistingFiles(OutputCase):
    def test_hand_written_file_survives(self):
        nb = self.notebook()
        self.write("a.py", MINE)
        rc, _out, err = run_cli(["--emit-script", "linear", nb])
        self.assertEqual(rc, 2)
        self.assertIn("--force", err)
        self.assertEqual(self.read("a.py"), MINE)

    def test_empty_file_survives(self):
        nb = self.notebook()
        self.write("a.py", "")
        self.assertEqual(run_cli(["--emit-script", "linear", nb])[0], 2)
        self.assertEqual(self.read("a.py"), "")

    def test_force_overwrites(self):
        nb = self.notebook()
        self.write("a.py", MINE)
        rc, _out, err = run_cli(["--emit-script", "linear", "--force", nb])
        self.assertEqual((rc, err), (0, ""))
        self.assertIn("\nx = 1\n", self.read("a.py"))

    def test_a_notebook_is_never_overwritten(self):
        nb = self.notebook()
        before = self.read(os.path.basename(nb))
        for args in (["--force", "-o", nb, nb], ["-o", nb, nb]):
            rc, _out, err = run_cli(["--emit-script", "linear"] + args)
            self.assertEqual(rc, 2, args)
            self.assertIn("one of the notebooks to read", err)
            self.assertEqual(self.read(os.path.basename(nb)), before)

    def test_earlier_script_is_replaced(self):
        nb = self.notebook()
        for mode in ("linear", "executed", "linear"):
            self.assertEqual(run_cli(["--emit-script", mode, nb])[0], 0)
            self.assertIn(mode.upper(), self.read("a.py"))

    def test_link_to_a_hand_written_file(self):
        nb = self.notebook()
        self.write("mine.py", MINE)
        try:
            os.symlink(self.path("mine.py"), self.path("a.py"))
        except (OSError, NotImplementedError):
            self.skipTest("this system lets no one create the link")
        self.assertEqual(run_cli(["--emit-script", "linear", nb])[0], 2)
        self.assertEqual(self.read("mine.py"), MINE)

    def test_device_holds_nothing_to_protect(self):
        rc, _out, err = run_cli(["--emit-script", "linear", self.notebook(),
                                 "-o", os.devnull])
        self.assertEqual((rc, err), (0, ""))

    def test_target_that_cannot_be_read_is_left_alone(self):
        nb = self.notebook()
        self.write("a.py", MINE)
        with mock.patch.object(cli, "_is_foreign",
                               side_effect=PermissionError("no")):
            rc, _out, err = run_cli(["--emit-script", "linear", nb])
        self.assertEqual(rc, 2)
        self.assertIn("cannot write", err)
        self.assertEqual(self.read("a.py"), MINE)


class NoScriptWritten(OutputCase):
    def test_missing_target_folder(self):
        rc, _out, err = run_cli([
            "--emit-script", "linear", self.notebook(),
            "-o", os.path.join(self.dir, "none", "w.py")])
        self.assertEqual(rc, 2)
        self.assertIn("cannot write", err)

    def test_target_is_a_folder(self):
        rc, _out, err = run_cli(["--emit-script", "linear", self.notebook(),
                                 "-o", self.dir])
        self.assertEqual(rc, 2)
        self.assertIn("cannot write", err)

    def test_folder_as_input(self):
        self.notebook()
        rc, out, err = run_cli(["--emit-script", "linear", self.dir])
        self.assertEqual(rc, 2)
        self.assertIn("directory", err)
        self.assertIn("healthy", out)

    def test_missing_input(self):
        rc, _out, err = run_cli(["--emit-script", "linear",
                                 self.path("none.ipynb")])
        self.assertEqual(rc, 2)
        self.assertIn("cannot read", err)

    def test_refused_notebook(self):
        nb = self.write("a.ipynb", '{"nbformat": 3, "worksheets": []}')
        rc, _out, err = run_cli(["--emit-script", "linear", nb])
        self.assertEqual(rc, 2)
        self.assertIn("nbformat is 3", err)
        self.assertFalse(os.path.exists(self.path("a.py")))

    def test_two_notebooks_with_the_same_default_target(self):
        for force in ([], ["--force"]):
            first = self.notebook("a.ipynb", "x = 1\n")
            second = self.notebook("a.json", "x = 2\n")
            rc, _out, err = run_cli(["--emit-script", "linear", first,
                                     second] + force)
            self.assertEqual(rc, 2)
            self.assertIn("already holds the script of", err)
            self.assertIn("\nx = 1\n", self.read("a.py"))

    def test_the_same_notebook_twice(self):
        nb = self.notebook()
        rc, _out, err = run_cli(["--emit-script", "linear", nb, nb])
        self.assertEqual((rc, err), (0, ""))

    def test_the_other_notebooks_are_still_exported(self):
        good, other = self.notebook("a.ipynb"), self.notebook("b.ipynb")
        self.write("a.py", MINE)
        self.assertEqual(
            run_cli(["--emit-script", "linear", good, other])[0], 2)
        self.assertIn("x = 1", self.read("b.py"))


class UsageErrors(OutputCase):
    def test_one_target_for_two_notebooks(self):
        self.usage_error("--emit-script", "linear", self.notebook("a.ipynb"),
                         self.notebook("b.ipynb"), "-o", self.path("out.py"))
        self.assertFalse(os.path.exists(self.path("out.py")))

    def test_stdout_for_script_and_json(self):
        message = self.usage_error("--emit-script", "linear", "--json",
                                   self.notebook(), "-o", "-")
        self.assertIn("stdout", message)


class ScriptOnStdout(OutputCase):
    def test_replaces_the_report(self):
        rc, out, _err = run_cli(["--emit-script", "linear",
                                 self.notebook(source="!ls\n"), "-o", "-"])
        self.assertEqual(rc, 1)  # NBX-005
        self.assertTrue(out.startswith("# Generated by nbexport in "))
        self.assertIn("# nbexport: !ls", out)
        self.assertNotIn("NBX-005", out)
        self.assertEqual(os.listdir(self.dir), ["a.ipynb"])

    def test_is_utf8_on_every_console(self):
        text = "x = '" + chr(0x4E2D) + "'\n"
        env = os.environ.copy()
        env["PYTHONPATH"] = PKG_DIR + os.pathsep + env.get("PYTHONPATH", "")
        env["PYTHONIOENCODING"] = "cp1252"
        r = subprocess.run(
            [sys.executable, "-m", "nbexport", "--emit-script", "linear",
             self.notebook(source=text), "-o", "-"],
            capture_output=True, env=env, timeout=60)
        self.assertEqual((r.returncode, r.stderr), (0, b""))
        self.assertIn(text.encode("utf-8"), r.stdout)
        self.assertNotIn(b"\r", r.stdout)


class CellsThatDoNotParse(OutputCase):
    def test_message_report_entry_and_exit_code(self):
        nb = self.notebook(source="x = 1\ndef f(:\n")
        rc, out, err = run_cli(["--emit-script", "linear", "--json", nb])
        self.assertEqual(rc, 1)
        self.assertIn("cell[0] does not parse: ", err)
        self.assertIn("(line 2)", err)
        entry, = json.loads(out)["export_errors"]
        self.assertEqual((entry["path"], entry["cell"]), (nb, 0))
        self.assertTrue(entry["message"])
        self.assertIn("\nx = 1\ndef f(:\n", self.read("a.py"))

    def test_text_without_a_utf8_form(self):
        nb = self.notebook(source="x = '" + chr(0xD800) + "'\n")
        rc, _out, err = run_cli(["--emit-script", "linear", nb])
        self.assertEqual(rc, 1)
        self.assertIn("does not parse", err)
        self.assertIn("x = '\\ud800'", self.read("a.py"))

    def test_report_without_export_has_an_empty_list(self):
        rc, out, _err = run_cli(["--json", self.notebook(source="def f(:\n")])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["export_errors"], [])


if __name__ == "__main__":
    unittest.main()
