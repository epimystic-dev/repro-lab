"""Input that used to end the run with a traceback."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from unittest import mock

from doicheck import rules, scanner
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


class Unprintable(Exception):
    def __str__(self):
        raise RuntimeError("no text")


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

    def test_steps_after_the_rules_that_fail(self):
        for name in ("_count_identifiers", "compute_verdict"):
            real = getattr(scanner, name)
            calls = []

            def broken(*args):
                calls.append(args)
                if len(calls) == 1:
                    raise RuntimeError("planted")
                return real(*args)

            with self.subTest(name):
                self._check("doicheck.scanner." + name, broken)

    def test_file_that_fails_in_an_unexpected_way(self):
        for error, reason in (
            (MemoryError("too large"), "MemoryError: too large"),
            (ValueError("odd"), "ValueError: odd"),
            (Unprintable(), "Unprintable: (no message)"),
        ):
            def broken(path, *args, **kwargs):
                if path == self.first:
                    raise error
                return open(path, *args, **kwargs)

            with self.subTest(reason):
                with mock.patch("doicheck.scanner.open", broken, create=True):
                    rc, out, _err = run_cli(["--json", self.folder])
                report = json.loads(out)
                self.assertEqual((rc, report["files_scanned"]), (2, 1))
                self.assertEqual(
                    [(f["rule_id"], f["path"]) for f in report["findings"]],
                    [("DOI-000", self.first), ("DOI-001", self.second)])
                self.assertEqual(report["findings"][0]["message"],
                                 "internal error: " + reason)

    def test_an_exit_and_an_interrupt_pass_through(self):
        for error in (SystemExit(0), KeyboardInterrupt()):
            with self.subTest(type(error).__name__):
                with mock.patch("doicheck.scanner.run_all", side_effect=error):
                    with self.assertRaises(type(error)):
                        run_cli([self.folder])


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


class LockedFolderTests(unittest.TestCase):
    def test_a_folder_that_cannot_be_listed_is_reported(self):
        root, _p = write_temp("nothing to report\n", "a.md")
        inner = os.path.join(root, "inner")
        os.mkdir(inner)
        with open(os.path.join(inner, "b.md"), "w", encoding="utf-8") as f:
            f.write("nothing to report\n")
        # The folder that was named, and one below it.
        for folder, others in ((root, 0), (inner, 1)):
            with self.subTest(files_scanned=others):
                scandir, listdir = _locked(folder)
                with scandir, listdir:
                    rc, out, _err = run_cli(["--json", root])
                report = json.loads(out)
                self.assertEqual((rc, report["files_scanned"]), (2, others))
                finding, = report["findings"]
                self.assertEqual(
                    (finding["rule_id"], finding["severity"], finding["path"]),
                    ("DOI-000", "HIGH", folder))
                self.assertIn("cannot read folder: ", finding["message"])
                self.assertIn("Permission denied", finding["message"])


if __name__ == "__main__":
    unittest.main()
