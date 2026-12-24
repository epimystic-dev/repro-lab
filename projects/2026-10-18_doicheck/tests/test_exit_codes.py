"""A check that did not run must never look like a pass."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest

from tests.support import write_temp


PKG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _python(*args: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PYTHONPATH"] = PKG_DIR + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, *args],
        capture_output=True, text=True, env=env, timeout=60,
    )


class CrashTests(unittest.TestCase):
    def test_a_crash_exits_with_two_and_one_line(self):
        r = _python("-c", (
            "import sys\n"
            "from doicheck import cli\n"
            "def broken(*args, **kwargs):\n"
            "    raise RuntimeError('x\\ny')\n"
            "cli._main = broken\n"
            "sys.exit(cli.main(['x.bib']))\n"))
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertEqual(
            r.stderr.splitlines(),
            ["doicheck: internal error: RuntimeError: x\\ny"])


class RuleIdTests(unittest.TestCase):
    def setUp(self):
        _d, self.path = write_temp("doi:11.1234/x\n", "a.txt")

    def test_unknown_rule_ids_are_refused(self):
        for flag in ("--only", "--disable"):
            for rule_id in ("NOPE-999", "doi-001", "DOI-000"):
                r = _python("-m", "doicheck", flag, rule_id, self.path)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertEqual(r.stdout, "")
                self.assertIn(rule_id, r.stderr)
                self.assertNotIn("Traceback", r.stderr)

    def test_known_rule_ids_work(self):
        for args, code in ((("--only", "DOI-001"), 2),
                           (("--only", "DOI-002"), 0),
                           (("--disable", "DOI-001"), 0),
                           (("--disable", "DOI-018"), 2)):
            r = _python("-m", "doicheck", *args, self.path)
            self.assertEqual(r.returncode, code, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
