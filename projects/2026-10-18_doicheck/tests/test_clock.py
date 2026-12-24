"""The current year comes from the system clock, not from the code.

Version 0.1.0 had the year 2026 written into it, so from 1 January 2027 it
would have reported correct 2027 citations as being in the future. Every
test here puts a fixed day in place of the clock, so no result depends on
the day on which the tests are run.
"""

from __future__ import annotations

import datetime
import io
import shutil
import unittest
from types import SimpleNamespace
from unittest import mock

from doicheck.identifiers import validate_arxiv_id
from doicheck.types import Options

from tests.support import run_cli, write_temp


# Two correct citations from one year: an arXiv number in an eprint field
# (DOI-005 when it is in the future) and a plain year (DOI-011).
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
        self.assertEqual(rc, 1, out)
        self.assertIn("DOI-011", out)
        self.assertIn("DOI-005", out)

    def test_2028_citations_are_still_reported_in_2027(self):
        with _clock_set_to(2027, 6, 1):
            rc, out = self._scan(_CITED_2028)
        self.assertEqual(rc, 1, out)
        self.assertIn("DOI-011", out)
        self.assertIn("DOI-005", out)
        self.assertIn("current year 2027", out)

    def test_current_year_flag_wins_over_the_clock(self):
        with _clock_set_to(2026, 12, 31):
            rc, out = self._scan(_CITED_2027, "--current-year", "2027")
        self.assertEqual(rc, 0, out)
        with _clock_set_to(2027, 1, 1):
            rc, out = self._scan(_CITED_2027, "--current-year", "2026")
        self.assertEqual(rc, 1, out)
        self.assertIn("current year 2026", out)

    def test_arxiv_numbers_are_compared_by_month(self):
        both = ("@misc{a, author={L}, title={T}, eprint={2702.00001},"
                " archiveprefix={arXiv}}\n"
                "arXiv:2702.00001 and arXiv:2701.01234\n")
        with _clock_set_to(2027, 1, 31):
            rc, out = self._scan(both)
        self.assertEqual(rc, 1, out)
        self.assertEqual(out.count("DOI-005"), 2, out)
        self.assertIn("findings=2", out)
        with _clock_set_to(2027, 2, 1):
            rc, out = self._scan(both)
        self.assertEqual(rc, 0, out)

    def test_current_date_flag_wins_over_the_clock(self):
        text = "arXiv:2701.01234\narXiv:2702.00001\n"
        with _clock_set_to(2026, 6, 1):
            rc, out = self._scan(text, "--current-date", "2027-01")
        self.assertEqual(rc, 1, out)
        self.assertIn("[2702.00001]", out)
        self.assertIn("findings=1", out)
        # A year alone means December of that year.
        with _clock_set_to(2027, 1, 1):
            rc, out = self._scan(text, "--current-year", "2027")
        self.assertEqual(rc, 0, out)

    def test_current_date_flag_refuses_other_forms(self):
        for argv in (["--current-date", "2027"],
                     ["--current-date", "2027-13"],
                     ["--current-date", "2027-01-05"],
                     ["--current-date", "2027-01", "--current-year", "2027"]):
            with mock.patch("sys.stderr", io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    run_cli([*argv, "x.bib"])
            self.assertEqual(caught.exception.code, 2, argv)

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
