"""Input that used to end the run with a traceback."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from unittest import mock

from doicheck import rules
from doicheck.scanner import scan_paths
from doicheck.types import Options, Severity, Verdict

from tests.support import run_cli, write_temp


PKG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _run(*args: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PYTHONPATH"] = PKG_DIR + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, "-m", "doicheck", *args],
        capture_output=True, text=True, env=env, timeout=60,
    )


class HostileInputTests(unittest.TestCase):
    def test_superscript_in_an_isbn(self):
        _d, p = write_temp(
            "@book{b, author={A}, title={T}, publisher={P}, year={2020},"
            " isbn={978030640615\u00b2}}\n")
        r = _run(p)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("DOI-015", r.stdout)
        self.assertNotIn("Traceback", r.stderr)

    def test_deep_nesting_and_undecodable_bytes(self):
        d, deep = write_temp("@misc{a, title = " + "{" * 20000, "deep.bib")
        latin = os.path.join(d, "latin.bib")
        with open(latin, "wb") as f:
            f.write(b"@misc{a, title = {caf\xe9}}\n")
        r = _run(deep, latin)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_byte_order_mark(self):
        _d, p = write_temp("\ufeffdoi:11.1234/x\n", "bom.txt")
        rc, out, _err = run_cli([p])
        self.assertEqual(rc, 2, out)
        self.assertIn("bom.txt:1 [11.1234/x]", out)


class InternalErrorTests(unittest.TestCase):
    def setUp(self):
        self.folder, self.first = write_temp("breaks the rule\n", "a.md")
        self.second = os.path.join(self.folder, "b.md")
        with open(self.second, "w", encoding="utf-8") as f:
            f.write("doi:11.1234/x\n")

    def _check(self, target, broken):
        with mock.patch(target, broken):
            result = scan_paths([self.first, self.second],
                                Options(only=("DOI-001",)))
        self.assertIs(result.verdict, Verdict.UNHEALTHY)
        first, second = result.findings
        self.assertEqual(first.rule_id, "DOI-000")
        self.assertIs(first.severity, Severity.HIGH)
        self.assertEqual(first.path, self.first)
        self.assertEqual(first.message,
                         "internal error: RuntimeError: planted")
        # The next file is still checked.
        self.assertEqual((second.rule_id, second.path),
                         ("DOI-001", self.second))
        self.assertEqual(result.files_scanned, 1)

    def test_rule_that_raises(self):
        def broken(ctx, options):
            if ctx["path"] == self.first:
                raise RuntimeError("planted")
            return []

        rule = rules.Rule("DOI-999", Severity.HIGH, "", "", "", broken)
        self._check("doicheck.rules.REGISTRY", [*rules.REGISTRY, rule])

    def test_parser_that_raises(self):
        def broken(text, bibliography):
            if "breaks" in text:
                raise RuntimeError("planted")
            return []

        self._check("doicheck.scanner.parse_bibtex", broken)


if __name__ == "__main__":
    unittest.main()
