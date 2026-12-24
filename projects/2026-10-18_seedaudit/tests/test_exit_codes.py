"""A run that did not finish must never look like a pass or a warning."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests import support  # noqa: F401  (sets the scratch folder)

from seedaudit import cli, scanner


PKG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Starts the tool as ``python -m seedaudit`` does, with a scan that crashes.
_CRASH = """\
import runpy
import sys
from unittest import mock

import seedaudit.cli

sys.argv = ["seedaudit", "x.py"]
with mock.patch.object(
        seedaudit.cli, "scan_paths", side_effect=RuntimeError("x\\ny")):
    runpy.run_module("seedaudit", run_name="__main__")
"""


def _python(*args: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PYTHONPATH"] = PKG_DIR + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, *args],
        capture_output=True, text=True, env=env, timeout=60,
    )


class CrashTests(unittest.TestCase):
    def test_a_crash_exits_two_with_one_line_on_stderr(self):
        r = _python("-c", _CRASH)
        self.assertEqual(
            (r.returncode, r.stdout, r.stderr),
            (2, "", "seedaudit: internal error: RuntimeError: x\\ny\n"))

    def test_the_message_is_printable_ascii(self):
        err = io.StringIO()
        with mock.patch.object(
                cli, "_main", side_effect=ValueError(chr(0xE9) + "\t")):
            self.assertEqual(cli.main(["x.py"], stderr=err), 2)
        self.assertEqual(
            err.getvalue(),
            "seedaudit: internal error: ValueError: \\xe9\\t\n")

    def test_an_exit_and_an_interrupt_pass_through(self):
        for error in (SystemExit(0), KeyboardInterrupt()):
            with self.subTest(type(error).__name__):
                with mock.patch.object(cli, "_main", side_effect=error):
                    with self.assertRaises(type(error)):
                        cli.main(["x.py"])

    def test_exit_code_of_a_process_that_cannot_write_to_stderr(self):
        # Python flushes its own stderr again at exit. A failure there would
        # replace the exit code with 120.
        project = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        code = ("import sys\nfrom seedaudit import cli\n"
                "def broken(*args, **kwargs):\n    raise RuntimeError('x')\n"
                "cli._main = broken\nsys.exit(cli.main([]))\n")
        with open(__file__, "rb") as read_only:
            r = subprocess.run([sys.executable, "-c", code], cwd=project, timeout=60,
                               stdout=subprocess.DEVNULL, stderr=read_only)
        self.assertEqual(r.returncode, 2)

    def test_crash_whose_message_cannot_be_read(self):
        class Unprintable(Exception):
            def __str__(self):
                raise RuntimeError("no text")

        err = io.StringIO()
        with mock.patch.object(cli, "_main", side_effect=Unprintable):
            self.assertEqual(cli.main([], stderr=err), 2)
        self.assertEqual(err.getvalue(), "seedaudit: internal error: Unprintable: (no message)\n")


class HostileFileTests(unittest.TestCase):
    def test_a_file_that_cannot_be_parsed_exits_two(self):
        for name, content in (
            ("deep.py", b"x = " + b"[" * 20000 + b"]" * 20000 + b"\n"),
            ("byte.py", b"x = \xe9\n"),
        ):
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                path = os.path.join(folder, name)
                with open(path, "wb") as f:
                    f.write(content)
                r = _python("-m", "seedaudit", path)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("HIGH SEED-000", r.stdout)
                self.assertNotIn("Traceback", r.stdout + r.stderr)


def _locked(folder: str):
    """Patches for a folder that cannot be listed, whoever runs the tests."""
    def refuse(real):
        def listing(path="."):
            if os.path.abspath(path) == os.path.abspath(folder):
                raise PermissionError(13, "Permission denied", path)
            return real(path)
        return listing

    return (mock.patch.object(os, "scandir", refuse(os.scandir)),
            mock.patch.object(os, "listdir", refuse(os.listdir)))


class IncompleteScanTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name
        self.inner = os.path.join(self.root, "inner")
        os.mkdir(self.inner)
        for path in (self.root, self.inner):
            for name in ("a.py", "b.py"):
                with open(os.path.join(path, name), "w") as f:
                    f.write("import random\nrandom.random()\n")

    def scan(self, *paths):
        rc, out, _ = support.run_cli(["--json", *paths])
        report = json.loads(out)
        unread = [(f["path"], f["severity"], f["message"])
                  for f in report["findings"] if f["rule_id"] == "SEED-000"]
        return rc, report["files_scanned"], unread

    def test_a_folder_that_cannot_be_listed_is_reported(self):
        # The folder that was named, and one below it.
        for folder, others in ((self.root, 0), (self.inner, 2)):
            with self.subTest(files_scanned=others):
                scandir, listdir = _locked(folder)
                with scandir, listdir:
                    rc, scanned, unread = self.scan(self.root)
                self.assertEqual((rc, scanned, len(unread)), (2, others, 1))
                path, severity, message = unread[0]
                self.assertEqual((path, severity), (folder, "HIGH"))
                self.assertIn("cannot read folder: ", message)
                self.assertIn("Permission denied", message)

    def test_an_unexpected_error_in_one_file_does_not_end_the_run(self):
        class Unprintable(Exception):
            def __str__(self):
                raise RuntimeError("no text")

        bad = os.path.join(self.root, "a.py")
        for error, reason in (
            (RecursionError("too deep"), "RecursionError: too deep"),
            (ValueError("too long"), "ValueError: too long"),
            (Unprintable(), "Unprintable: (no message)"),
        ):
            with self.subTest(reason), self.broken_rules(bad, error):
                rc, scanned, unread = self.scan(self.root)
                self.assertEqual((rc, scanned), (2, 3))
                self.assertEqual(
                    unread, [(bad, "HIGH", "cannot check file: " + reason)])

    def test_an_exit_and_an_interrupt_in_a_file_pass_through(self):
        bad = os.path.join(self.root, "a.py")
        for error in (SystemExit(0), KeyboardInterrupt()):
            with self.subTest(type(error).__name__):
                with self.broken_rules(bad, error):
                    with self.assertRaises(type(error)):
                        self.scan(self.root)

    def broken_rules(self, bad, error):
        real = scanner.run_all

        def run_all(result, path, options):
            if path == bad:
                raise error
            return real(result, path, options)

        return mock.patch.object(scanner, "run_all", run_all)


class RuleIdTests(unittest.TestCase):
    def test_an_unknown_rule_id_exits_two_and_is_named(self):
        for option, rule_id in (
            ("--only", "NOPE-999"),
            ("--only", "seed-001"),
            ("--disable", "NOPE-999"),
        ):
            with self.subTest(option + " " + rule_id):
                r = _python("-m", "seedaudit", option, rule_id, "x.py")
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn(rule_id, r.stderr)

    def test_a_valid_rule_id_works(self):
        path = os.path.join(PKG_DIR, "examples", "dirty_script.py")
        r = _python("-m", "seedaudit", "--only", "SEED-001", path)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("SEED-001", r.stdout)
        self.assertNotIn("SEED-005", r.stdout)


if __name__ == "__main__":
    unittest.main()
