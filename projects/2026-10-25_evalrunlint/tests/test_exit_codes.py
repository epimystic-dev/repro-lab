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

from tests import support  # noqa: F401  (sets the scratch folder)

from evalrunlint import _jsonguard, cli


PKG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_HEALTHY = os.path.join(PKG_DIR, "examples", "healthy.json")
_DIRTY = os.path.join(PKG_DIR, "examples", "dirty.json")


def _python(*args: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PYTHONPATH"] = PKG_DIR + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, *args], capture_output=True, text=True, env=env,
        timeout=60)


def _run(*args: str) -> subprocess.CompletedProcess:
    return _python("-m", "evalrunlint", *args)


class InternalError(unittest.TestCase):
    def test_crash(self):
        r = _python("-c", (
            "import sys\n"
            "from evalrunlint import cli\n"
            "def boom(*args, **kwargs):\n"
            "    raise RuntimeError('x\\ny')\n"
            "cli._main = boom\n"
            "sys.exit(cli.main(['x.json']))\n"))
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout, "")
        self.assertEqual(
            r.stderr.splitlines(),
            ["evalrunlint: internal error: RuntimeError: x\\ny"])

    def test_exit_code_of_a_process_that_cannot_write_to_stderr(self):
        # Python flushes its own stderr again at exit. A failure there would
        # replace the exit code with 120.
        project = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        code = ("import sys\nfrom evalrunlint import cli\n"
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
        self.assertEqual(err.getvalue(), "evalrunlint: internal error: Unprintable: (no message)\n")



class ExitCodes(unittest.TestCase):
    def test_hostile_files(self):
        d = tempfile.mkdtemp(prefix="evalrunlint_")
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        for name, body in (
            ("deep.json", b"[" * 20000 + b"]" * 20000),
            ("deep.jsonl", b'{"a":' * 20000 + b"1" + b"}" * 20000 + b"\n{}"),
            ("latin.json", b'{"a": "caf\xe9"}'),
        ):
            with self.subTest(name=name):
                path = os.path.join(d, name)
                with open(path, "wb") as f:
                    f.write(body)
                r = _run(path)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("EVAL-000", r.stdout)
                self.assertNotIn("Traceback", r.stdout + r.stderr)
                self.assertNotIn("internal error", r.stderr)

    def test_unknown_rule_id(self):
        for flag, rule_id in (("--only", "NOPE-999"), ("--only", "eval-002"),
                              ("--disable", "NOPE-999"),
                              ("--disable", "EVAL-000")):
            with self.subTest(flag=flag, rule_id=rule_id):
                r = _run(flag, rule_id, _DIRTY)
                self.assertEqual(r.returncode, 2)
                self.assertEqual(r.stdout, "")
                self.assertIn(rule_id, r.stderr)

    def test_known_rule_id(self):
        r = _run("--json", "--only", "EVAL-002", _DIRTY)
        self.assertEqual(r.returncode, 2)
        self.assertEqual({f["rule_id"] for f in
                          json.loads(r.stdout)["findings"]}, {"EVAL-002"})
        self.assertEqual(_run("--disable", "EVAL-002", _HEALTHY).returncode,
                         0)


class NestingLimit(unittest.TestCase):
    def test_256_levels_are_read_and_257_refused(self):
        for left, middle, right in (("[", "", "]"), ('{"a":', "1", "}")):
            with self.subTest(left=left):
                _jsonguard.loads(left * 256 + middle + right * 256)
                with self.assertRaises(json.JSONDecodeError):
                    _jsonguard.loads(left * 257 + middle + right * 257)

    def test_brackets_in_strings_do_not_count(self):
        text = json.dumps(["[" * 1000, "\\\"{" * 1000])
        self.assertEqual(_jsonguard.loads(text), json.loads(text))

    def test_deepest_record_is_judged(self):
        # 256 levels, one of which is the record itself.
        text = ('{"model": "org/m", "revision": "abc", "seed": 1, "x": '
                + "[" * 255 + "]" * 255 + "}")
        self.assertEqual(support.rule_ids(support.scan_string(
            text, support.Options())), ())


if __name__ == "__main__":
    unittest.main()
