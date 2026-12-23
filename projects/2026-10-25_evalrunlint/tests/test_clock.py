"""The current year comes from the system clock, not from the code.

Version 0.1.0 had the year 2026 written into it, so from 1 January 2027 it
would have reported correct 2027 timestamps as being in the future. Every
test here puts a fixed day in place of the clock, so no result depends on
the day on which the tests are run.
"""

from __future__ import annotations

import datetime
import json
import shutil
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.support import run_cli, write_temp

from evalrunlint.types import Options


# A correct record of a run made in January 2027.
_RUN_IN_2027 = json.dumps({
    "model": "org/m",
    "revision": "abc123",
    "seed": 1,
    "timestamp": "2027-01-05T10:00:00Z",
    "results": {"boolq": {"acc": 0.7}},
})


def _clock_set_to(year: int, month: int, day: int):
    """Make ``evalrunlint.types`` read the given day from the clock."""
    today = datetime.date(year, month, day)
    stand_in = SimpleNamespace(date=SimpleNamespace(today=lambda: today))
    return mock.patch("evalrunlint.types.datetime", stand_in)


class ClockTests(unittest.TestCase):
    def _scan(self, content: str, *flags: str):
        d, p = write_temp(content)
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        rc, out, _err = run_cli([*flags, p])
        return rc, out

    def test_2027_timestamp_is_silent_in_2027(self):
        with _clock_set_to(2027, 1, 5):
            rc, out = self._scan(_RUN_IN_2027)
        self.assertEqual(rc, 0, out)
        self.assertIn("findings=0", out)

    def test_2027_timestamp_is_reported_on_the_last_day_of_2026(self):
        with _clock_set_to(2026, 12, 31):
            rc, out = self._scan(_RUN_IN_2027)
        self.assertEqual(rc, 1, out)
        self.assertIn("EVAL-009", out)

    def test_current_year_flag_wins_over_the_clock(self):
        with _clock_set_to(2026, 12, 31):
            rc, out = self._scan(_RUN_IN_2027, "--current-year", "2027")
        self.assertEqual(rc, 0, out)
        with _clock_set_to(2027, 1, 5):
            rc, out = self._scan(_RUN_IN_2027, "--current-year", "2026")
        self.assertEqual(rc, 1, out)
        self.assertIn("EVAL-009", out)

    def test_library_default_follows_the_clock(self):
        with _clock_set_to(2031, 1, 1):
            self.assertEqual(Options().current_year, 2031)


if __name__ == "__main__":
    unittest.main()
