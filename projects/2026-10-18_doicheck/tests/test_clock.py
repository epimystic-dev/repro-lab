"""The current year comes from the system clock, not from the code.

Version 0.1.0 had the year 2026 written into it, so from 1 January 2027 it
would have reported correct 2027 citations as being in the future. Every
test here puts a fixed day in place of the clock, so no result depends on
the day on which the tests are run.
"""

from __future__ import annotations

import datetime
import shutil
import unittest
from types import SimpleNamespace
from unittest import mock

from doicheck.identifiers import validate_arxiv_id
from doicheck.types import Options

from tests.support import run_cli, write_temp


# Two correct citations from one year: an arXiv number in an eprint field
# (DOI-015, HIGH, when it is in the future) and a plain year (DOI-011,
# MEDIUM).
_CITED_2027 = (
    "@misc{a, author={L}, title={T}, eprint={2701.01234},"
    " archiveprefix={arXiv}}\n"
    "@article{b, author={L}, title={T}, journal={J}, year={2027}}\n"
)
_CITED_2028 = (
    "@misc{a, author={L}, title={T}, eprint={2801.01234},"
    " archiveprefix={arXiv}}\n"
    "@article{b, author={L}, title={T}, journal={J}, year={2028}}\n"
)


def _clock_set_to(year: int, month: int, day: int):
    """Make ``doicheck.types`` read the given day from the clock."""
    today = datetime.date(year, month, day)
    stand_in = SimpleNamespace(date=SimpleNamespace(today=lambda: today))
    return mock.patch("doicheck.types.datetime", stand_in)


class ClockTests(unittest.TestCase):
    def _scan(self, content: str, *flags: str):
        d, p = write_temp(content)
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        rc, out, _err = run_cli([*flags, p])
        return rc, out

    def test_2027_citations_are_clean_on_the_first_day_of_2027(self):
        with _clock_set_to(2027, 1, 1):
            rc, out = self._scan(_CITED_2027)
        self.assertEqual(rc, 0, out)
        self.assertIn("findings=0", out)

    def test_2027_citations_are_reported_on_the_last_day_of_2026(self):
        with _clock_set_to(2026, 12, 31):
            rc, out = self._scan(_CITED_2027)
        self.assertEqual(rc, 2, out)
        self.assertIn("DOI-011", out)
        self.assertIn("DOI-015", out)

    def test_2028_citations_are_still_reported_in_2027(self):
        with _clock_set_to(2027, 6, 1):
            rc, out = self._scan(_CITED_2028)
        self.assertEqual(rc, 2, out)
        self.assertIn("DOI-011", out)
        self.assertIn("DOI-015", out)
        self.assertIn("current year 2027", out)

    def test_current_year_flag_wins_over_the_clock(self):
        with _clock_set_to(2026, 12, 31):
            rc, out = self._scan(_CITED_2027, "--current-year", "2027")
        self.assertEqual(rc, 0, out)
        with _clock_set_to(2027, 1, 1):
            rc, out = self._scan(_CITED_2027, "--current-year", "2026")
        self.assertEqual(rc, 2, out)
        self.assertIn("current year 2026", out)

    def test_library_defaults_follow_the_clock(self):
        with _clock_set_to(2031, 1, 1):
            self.assertEqual(Options().current_year, 2031)
            self.assertTrue(validate_arxiv_id("3101.01234").ok)
        with _clock_set_to(2030, 12, 31):
            self.assertEqual(Options().current_year, 2030)
            self.assertEqual(
                validate_arxiv_id("3101.01234").reason, "future-year")


if __name__ == "__main__":
    unittest.main()
