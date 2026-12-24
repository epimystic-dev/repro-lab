"""A check that did not run must never look like a pass."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests import support

from nbexport import _jsonguard


PKG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _run(*args):
    env = os.environ.copy()
    env["PYTHONPATH"] = PKG_DIR + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run([sys.executable, *args], capture_output=True,
                          env=env, timeout=60)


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
