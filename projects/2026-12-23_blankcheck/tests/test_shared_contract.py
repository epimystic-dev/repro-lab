"""Shared contract tests for blankcheck.

Two contracts are locked here:

1. The package surface: ``__version__``, ``Severity``, ``Verdict``, ``Finding``,
   ``ScanResult``, ``Options``, ``Rule``, ``ALL_RULES``, ``scan``, and the BLK- rule ids.

2. The command line contract of docs/CONVENTIONS.md, checked against ``python -m blankcheck``:
   --version and --help return 0, an unknown option returns 2, the healthy example returns 0,
   and the example with a wrong average returns 2 with BLK-001 on standard output.
"""

from __future__ import annotations

import json
import unittest

from tests.support import plain, run_process

import blankcheck
from blankcheck.cli import main


class PackageSurfaceTests(unittest.TestCase):
    def test_version_str(self):
        self.assertIsInstance(blankcheck.__version__, str)
        self.assertRegex(blankcheck.__version__, r"\A[0-9]+\.[0-9]+\.[0-9]+\Z")

    def test_all_exports_present(self):
        for name in ("__version__", "Severity", "Verdict", "Finding", "ScanResult", "Options", "Rule",
                     "ALL_RULES", "scan"):
            self.assertTrue(hasattr(blankcheck, name), name)

    def test_cli_main_callable(self):
        self.assertTrue(callable(main))

    def test_rule_ids_are_numbered_from_zero(self):
        self.assertEqual([r.id for r in blankcheck.ALL_RULES], ["BLK-%03d" % i for i in range(13)])

    def test_every_rule_is_complete(self):
        for r in blankcheck.ALL_RULES:
            self.assertIsInstance(r, blankcheck.Rule)
            self.assertIn(r.severity, list(blankcheck.Severity))
            for text in (r.title, r.description, r.citation, r.hint):
                self.assertTrue(text.strip(), r.id)

    def test_severities_and_verdicts(self):
        self.assertEqual({s.value for s in blankcheck.Severity}, {"HIGH", "MEDIUM", "INFO"})
        self.assertEqual({v.value for v in blankcheck.Verdict},
                         {"healthy", "needs-attention", "unhealthy", "unknown"})


class SharedContractInvariants(unittest.TestCase):
    def test_version_returns_zero_without_a_path(self):
        r = run_process("--version")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(plain(r.stdout), "blankcheck %s\n" % blankcheck.__version__)

    def test_help_returns_zero(self):
        r = run_process("--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("blankcheck", plain(r.stdout))

    def test_unknown_flag_returns_two(self):
        r = run_process("--definitely-not-a-flag", "nonexistent.csv")
        self.assertEqual((r.returncode, r.stdout), (2, b""))

    def test_known_clean_input_returns_zero(self):
        r = run_process("examples/healthy.csv")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_known_dirty_input_returns_two(self):
        r = run_process("examples/results.csv")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("BLK-001", plain(r.stdout))

    def test_json_can_be_piped_unread(self):
        r = run_process("--json", "examples/results.csv", "nonexistent.csv")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(json.loads(plain(r.stdout))["tool"], "blankcheck")
        self.assertIn("nonexistent.csv", plain(r.stderr))

    def test_strict_include_info_and_disable_are_accepted(self):
        r = run_process("--strict", "--include-info", "--disable", "BLK-001", "examples/healthy.csv")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
