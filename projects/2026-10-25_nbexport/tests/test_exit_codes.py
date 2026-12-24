"""A check that did not run must never look like a pass."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests import support

from nbexport import _jsonguard, cli, export, names, scanner
from nbexport.export import SCRIPT_MARK
from nbexport.report import _visible


PKG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _run(*args):
    env = os.environ.copy()
    env["PYTHONPATH"] = PKG_DIR + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run([sys.executable, *args], capture_output=True,
                          env=env, timeout=60)


class Unprintable(Exception):
    def __str__(self):
        raise RuntimeError("no text")


class ExitCodes(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="nbexport_")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def _file(self, name, data):
        path = os.path.join(self.dir, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def _notebook(self):
        return self._file("ok.ipynb", support.make_notebook(cells=[
            support.code_cell("print(x)\n", execution_count=1),
            support.code_cell("x = 1\n", execution_count=2),
        ]).encode("ascii"))

    def test_crash_exits_two_with_one_line(self):
        r = _run("-c", "import sys, nbexport.cli as c\n"
                 "def boom(*a, **k): raise RuntimeError('x\\ny')\n"
                 "c._main = boom\nsys.exit(c.main())")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stderr.decode().splitlines(),
                         ["nbexport: internal error: RuntimeError: x\\ny"])

    def test_exit_code_of_a_process_that_cannot_write_to_stderr(self):
        # Python flushes its own stderr again at exit. A failure there would
        # replace the exit code with 120.
        code = ("import sys\nfrom nbexport import cli\n"
                "def broken(*args, **kwargs):\n    raise RuntimeError('x')\n"
                "cli._main = broken\nsys.exit(cli.main([]))\n")
        with open(__file__, "rb") as read_only:
            r = subprocess.run([sys.executable, "-c", code], cwd=PKG_DIR, timeout=60,
                               stdout=subprocess.DEVNULL, stderr=read_only)
        self.assertEqual(r.returncode, 2)

    def test_crash_whose_message_cannot_be_read(self):
        err = io.StringIO()
        with mock.patch.object(cli, "_main", side_effect=Unprintable):
            self.assertEqual(cli.main([], stderr=err), 2)
        self.assertEqual(err.getvalue(), "nbexport: internal error: Unprintable: (no message)\n")

    def test_unreadable_input_exits_two(self):
        good = support.make_notebook(
            cells=[support.code_cell("x = 'caf#'\n")]).encode("ascii")
        for name, data in (
            ("deep.ipynb", b"[" * 20000 + b"]" * 20000),
            ("latin.ipynb", b'{"a": "caf\xe9"}'),
            ("latin_cell.ipynb", good.replace(b"#", b"\xe9")),
        ):
            r = _run("-m", "nbexport", self._file(name, data))
            self.assertEqual(r.returncode, 2, name)
            self.assertIn(b"NBX-000", r.stdout, name)
            self.assertNotIn(b"Traceback", r.stdout + r.stderr, name)

    def test_unknown_rule_id_exits_two(self):
        path = self._notebook()
        for option, rule in (("--only", "NOPE-999"), ("--only", "nbx-006"),
                             ("--disable", "NOPE-999"),
                             ("--disable", "NBX-000")):
            r = _run("-m", "nbexport", option, rule, path)
            self.assertEqual(r.returncode, 2, rule)
            self.assertIn(rule.encode(), r.stderr)
            self.assertEqual(r.stdout, b"")

    def test_valid_rule_id_works(self):
        path = self._notebook()
        r = _run("-m", "nbexport", "--only", "NBX-006", path)
        self.assertEqual(r.returncode, 1, r.stderr)
        r = _run("-m", "nbexport", "--disable", "NBX-006", path)
        self.assertEqual(r.returncode, 0, r.stderr)


def _locked(folder):
    """Patches for a folder that cannot be listed, whoever runs the tests."""
    def refuse(real):
        def listing(path="."):
            if os.path.abspath(path) == os.path.abspath(folder):
                raise PermissionError(13, "Permission denied", path)
            return real(path)
        return listing

    return (mock.patch.object(os, "scandir", refuse(os.scandir)),
            mock.patch.object(os, "listdir", refuse(os.listdir)))


class IncompleteScan(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="nbexport_")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.inner = os.path.join(self.root, "inner")
        os.mkdir(self.inner)
        self.bad = os.path.join(self.root, "a.ipynb")
        self.good = os.path.join(self.inner, "b.ipynb")
        for path in (self.bad, self.good):
            with open(path, "w", encoding="ascii") as f:
                f.write(support.make_notebook(
                    cells=[support.code_cell("x = 1\n")]))

    def scan(self, *argv):
        rc, out, err = support.run_cli(["--json", *argv])
        report = json.loads(out)
        findings = [(f["rule_id"], f["severity"], f["path"], f["message"])
                    for f in report["findings"]]
        return rc, report["files_scanned"], findings, err

    def script(self, notebook, text=None):
        path = os.path.splitext(notebook)[0] + ".py"
        if text is not None:
            with open(path, "w", encoding="ascii", newline="") as f:
                f.write(text)
        with open(path, "r", encoding="ascii", newline="") as f:
            return f.read()

    def broken(self, module, name, error):
        """Let one function fail for the first notebook only."""
        real = getattr(module, name)

        def judge(*args):
            if self.bad in args:
                raise error
            return real(*args)

        return mock.patch.object(module, name, judge)

    def test_a_folder_that_cannot_be_listed_is_reported(self):
        # The folder that was named, and one below it.
        for folder, others in ((self.root, 0), (self.inner, 1)):
            with self.subTest(files_scanned=others):
                scandir, listdir = _locked(folder)
                with scandir, listdir:
                    rc, scanned, findings, _err = self.scan(self.root)
                self.assertEqual((rc, scanned, len(findings)), (2, others, 1))
                self.assertEqual(findings[0][:3], ("NBX-000", "HIGH", folder))
                self.assertIn("cannot read folder: ", findings[0][3])
                self.assertIn("Permission denied", findings[0][3])

    def test_an_unexpected_error_in_one_file_does_not_end_the_run(self):
        for error, reason in (
            (RecursionError("too deep"), "RecursionError: too deep"),
            (ValueError("too long"), "ValueError: too long"),
            (Unprintable(), "Unprintable: (no message)"),
        ):
            with self.subTest(reason):
                with self.broken(scanner, "run_all", error):
                    rc, scanned, findings, _err = self.scan(self.root)
                self.assertEqual((rc, scanned), (2, 1))
                self.assertEqual(findings, [
                    ("NBX-000", "HIGH", self.bad,
                     "cannot check file: " + reason)])

    def test_a_notebook_that_cannot_be_judged_is_not_exported(self):
        earlier = self.script(self.bad, SCRIPT_MARK + "an earlier run\n")
        with self.broken(scanner, "run_all", ValueError("odd")):
            rc, _scanned, findings, err = self.scan(
                "--emit-script", "linear", self.bad, self.good)
        self.assertEqual((rc, len(findings)), (2, 1))
        self.assertIn("cannot check file: ValueError: odd", err)
        self.assertEqual(self.script(self.bad), earlier)
        self.assertIn("\nx = 1\n", self.script(self.good))

    def test_an_export_that_fails_leaves_the_script_and_the_others(self):
        class Unwritable(str):
            def encode(self, *args):
                raise MemoryError("too large")

        real = cli.export_script
        for case in ("render", "encode"):
            def export_script(nb, mode):
                if len(rendered) > 0:
                    return real(nb, mode)
                rendered.append(case)
                if case == "render":
                    raise MemoryError("too large")
                return Unwritable(), []

            rendered = []
            earlier = self.script(self.bad, SCRIPT_MARK + "an earlier run\n")
            with self.subTest(case):
                with mock.patch.object(cli, "export_script", export_script):
                    rc, _scanned, findings, err = self.scan(
                        "--emit-script", "linear", self.bad, self.good)
                self.assertEqual((rc, findings), (2, []))
                self.assertEqual(err, "nbexport: cannot export "
                                 + _visible(self.bad)
                                 + ": MemoryError: too large\n")
                self.assertEqual(self.script(self.bad), earlier)
                self.assertIn("\nx = 1\n", self.script(self.good))
            os.remove(os.path.splitext(self.good)[0] + ".py")

    def test_a_cell_beyond_the_limits_of_the_parser_is_not_skipped(self):
        # How deep a Python can parse differs, so the limit is planted.
        with open(self.bad, "w", encoding="ascii") as f:
            f.write(support.make_notebook(cells=[
                support.code_cell("def f():\n    return z\nf()\n", 1),
                support.code_cell("z = !ls\n", 2)]))
        for module, name, start in (
            (export.ast, "parse", "def f"),      # a whole cell
            (export.ast, "parse", "z = None"),   # the left side of z = !ls
            (names.symtable, "symtable", "def f"),
        ):
            real = getattr(module, name)
            for error in (RecursionError, MemoryError):
                def limited(source, *args, **kwargs):
                    if source.startswith(start):
                        raise error("too deep")
                    return real(source, *args, **kwargs)

                earlier = self.script(self.bad, SCRIPT_MARK + "earlier\n")
                with self.subTest(name + " " + start + " " + error.__name__):
                    with mock.patch.object(module, name, limited):
                        rc, scanned, findings, _err = self.scan(
                            "--emit-script", "linear", self.bad, self.good)
                    self.assertEqual((rc, scanned), (2, 1))
                    self.assertEqual(findings, [
                        ("NBX-000", "HIGH", self.bad, "cannot check file: "
                         + error.__name__ + ": too deep")])
                    self.assertEqual(self.script(self.bad), earlier)
                    self.assertIn("\nx = 1\n", self.script(self.good))

    def test_a_disk_that_fills_up_leaves_the_script_as_it_was(self):
        target = os.path.splitext(self.bad)[0] + ".py"

        class FullDisk:
            """Takes half of the first write and no more."""

            def __init__(self, f):
                self.f = f

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.f.close()

            def __getattr__(self, name):
                return getattr(self.f, name)

            def write(self, data):
                if not full:
                    full.append(True)
                    self.f.write(data[:len(data) // 2])
                    raise OSError(28, "No space left on device")
                return self.f.write(data)

        def limited(path, mode="r", *args, **kwargs):
            f = open(path, mode, *args, **kwargs)
            if path == target and mode != "rb":
                return FullDisk(f)
            return f

        # Shorter and longer than the new script.
        for text in ("an earlier run\n", "an earlier run\n" * 100):
            full = []
            earlier = self.script(self.bad, SCRIPT_MARK + text)
            with self.subTest(len(text)):
                with mock.patch.object(cli, "open", limited, create=True):
                    rc, _scanned, _findings, err = self.scan(
                        "--emit-script", "linear", self.bad, self.good)
                self.assertEqual(rc, 2)
                self.assertIn("cannot write ", err)
                self.assertIn("No space left on device", err)
                self.assertEqual(self.script(self.bad), earlier)
                self.assertIn("\nx = 1\n", self.script(self.good))

    def test_a_shorter_script_replaces_a_longer_one_completely(self):
        self.script(self.bad, SCRIPT_MARK + "an earlier run\n" * 100)
        rc, _scanned, _findings, err = self.scan(
            "--emit-script", "linear", self.bad)
        self.assertEqual((rc, err), (0, ""))
        self.assertTrue(self.script(self.bad).endswith("\nx = 1\n"))

    def test_messages_that_cannot_be_written_do_not_end_the_export(self):
        class Closed(io.StringIO):
            def write(self, text):
                raise OSError(9, "Bad file descriptor")

        with open(self.bad, "w", encoding="ascii") as f:
            f.write(support.make_notebook(cells=[support.code_cell("x = (\n")]))
        for own in (False, True):
            out, err = io.StringIO(), Closed()
            with self.subTest(sys_stderr=own):
                with mock.patch.object(sys, "stderr", err if own else None):
                    rc = cli.main(["--json", "--emit-script", "linear",
                                   self.bad, self.good], out,
                                  None if own else err)
                    self.assertIsNone(sys.stderr)
                self.assertEqual(rc, 2)
                self.assertEqual(
                    [e["path"] for e in json.loads(
                        out.getvalue())["export_errors"]], [self.bad])
                self.assertIn("\nx = 1\n", self.script(self.good))
            os.remove(os.path.splitext(self.good)[0] + ".py")

    def test_an_exit_and_an_interrupt_pass_through(self):
        for module, name in ((scanner, "run_all"), (cli, "_emit")):
            for error in (SystemExit(0), KeyboardInterrupt()):
                with self.subTest(name + " " + type(error).__name__):
                    with self.broken(module, name, error):
                        with self.assertRaises(type(error)):
                            self.scan("--emit-script", "linear", self.bad)


class NestingLimit(unittest.TestCase):
    def test_256_levels_are_read_and_257_refused(self):
        for start, end in (("[", "]"), ('{"a":', "}")):
            for middle in ("", "1"):
                if start != "[" and not middle:
                    continue
                _jsonguard.loads(start * 256 + middle + end * 256)
                with self.assertRaises(json.JSONDecodeError):
                    _jsonguard.loads(start * 257 + middle + end * 257)

    def test_brackets_in_strings_do_not_count(self):
        text = "[" * 300 + '\\"' + "{" * 300
        self.assertEqual(_jsonguard.loads('["' + text + '"]'),
                         ["[" * 300 + '"' + "{" * 300])


if __name__ == "__main__":
    unittest.main()
