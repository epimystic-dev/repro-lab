"""A run that did not finish must never look like a pass or a warning."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests import support  # noqa: F401  (sets the scratch folder)

from seedaudit import cli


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
