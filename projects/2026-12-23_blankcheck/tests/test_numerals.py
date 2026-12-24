"""Numbers as they are written in tables, and numbers as the report writes them."""

from __future__ import annotations

import unittest
from fractions import Fraction as F

from tests import support  # noqa: F401

from blankcheck.numerals import parse, show

MINUS = chr(0x2212)
PLUS_MINUS = chr(0xB1)


class Parse(unittest.TestCase):
    def test_numbers(self):
        for text, value, decimals, percent in (
            ("71.3", F(713, 10), 1, False),
            ("0", F(0), 0, False),
            ("-0.0", F(0), 1, False),
            ("+3.10", F(31, 10), 2, False),
            ("  71.3  ", F(713, 10), 1, False),
            ("71.3%", F(713, 10), 1, True),
            ("71.3 %", F(713, 10), 1, True),
            ("1,234.5", F(12345, 10), 1, False),
            ("1,234,567", F(1234567), 0, False),
            ("-999", F(-999), 0, False),
            (MINUS + "5", F(-5), 0, False),
            ("71.3 +- 0.5", F(713, 10), 1, False),
            ("71.3 +/- 0.5", F(713, 10), 1, False),
            ("71.3" + PLUS_MINUS + "0.5", F(713, 10), 1, False),
            ("54.2 (10.1)", F(542, 10), 1, False),
            ("54.2(10.1)", F(542, 10), 1, False),
            ("60 (50.0%)", F(60), 0, False),
            ("50.0% (60)", F(50), 1, True),
            ("0.71** (0.02)", F(71, 100), 2, False),
            ("0.71 (.02)*", F(71, 100), 2, False),
            ("71.2 (" + PLUS_MINUS + "0.3)", F(712, 10), 1, False),
            ("0.71 (0.65, 0.77)", F(71, 100), 2, False),
            ("-0.2 [-0.5 to 0.1]", F(-2, 10), 1, False),
            ("54 [45-63]", F(54), 0, False),
            ("71.3*", F(713, 10), 1, False),
            ("71.3**", F(713, 10), 1, False),
            ("71.3***", F(713, 10), 1, False),
            (".5", F(1, 2), 1, False),
            ("5.", F(5), 0, False),
            ("1e3", F(1000), 0, False),
            ("1.5E-3", F(3, 2000), 4, False),
            ("1e308", F(10) ** 308, 0, False),
            ("1" * 60, F(int("1" * 60)), 0, False),
            ("5 (n=3)", F(5), 0, False),
            ("**71.3**", F(713, 10), 1, False),
            ("**71.3 (0.5)**", F(713, 10), 1, False),
            ("**71.3** (0.5)", F(713, 10), 1, False),
            ("**71.3***", F(713, 10), 1, False),
            ("<u>**71.3%**</u>", F(713, 10), 1, True),
            ("\\textbf{71.3}", F(713, 10), 1, False),
            ("71.3" + chr(0x2020), F(713, 10), 1, False),
        ):
            with self.subTest(ascii(text)):
                n = parse(text)
                self.assertIsNotNone(n)
                self.assertEqual((n.value, n.decimals, bool(n.percent)), (value, decimals, percent))
                self.assertIsInstance(n.value, F)

    def test_text_that_is_no_number(self):
        for text in ("", " ", "+", "-", ".", "%", "*", "1,23", "12,34", "1,2345", ",123", "1e999", "1e309",
                     "1e-309", "1e1000", "1e", "1 000", "12 ms", "0x10", "1_000", "1.2.3", "--5", "5-",
                     "71.3****", "71.3%%", "+- 0.5", "71.3 +- x", "nan", "NaN", "inf", "-Infinity",
                     "true", "14b", "3/5", "$5", "(5)", "[5]", "5 (a)", "5 (3]", "**71.3", "*71.3", "****", "\\textbf{}", "<b>71.3", "0,713", "5 ()", "5 (3) (4)",
                     "60/120 (50.0%)", "1 000 (3)", chr(0x0663), "1" + chr(0x0663), chr(0xFF15),
                     chr(0xB2), "5" + chr(0x200B), "1" * 61, "0." + "1" * 59, "71,2"):
            with self.subTest(ascii(text)):
                self.assertIsNone(parse(text))

    def test_decimal_comma(self):
        for text, value, decimals in (("71,2", F(712, 10), 1), ("-0,125", F(-1, 8), 3), ("71", F(71), 0),
                                      ("1.234,5", F(12345, 10), 1), ("1.234", F(1234), 0), ("0,713", F(713, 1000), 3),
                                      ("1.234.567", F(1234567), 0)):
            with self.subTest(text):
                n = parse(text, True)
                self.assertEqual((n.value, n.decimals), (value, decimals))
        self.assertEqual(parse("71,2 (0,3)", True).value, F(712, 10))
        for text in ("71.2", "1,234.5", "1,2,3", "1.23,4", "0.713"):
            with self.subTest(text):
                self.assertIsNone(parse(text, True))

    def test_very_long_text_is_refused_quickly(self):
        for text in ("1" * 200000, "*" * 200000, "+-" * 100000, " " * 200000 + "x", "1," * 100000):
            self.assertIsNone(parse(text))


class Show(unittest.TestCase):
    def test_half_goes_to_the_even_neighbour(self):
        for value, decimals, text in (
            (F(5, 2), 0, "2"), (F(7, 2), 0, "4"), (F(1, 8), 2, "0.12"), (F(3, 8), 2, "0.38"),
            (F(-5, 2), 0, "-2"), (F(-5, 2), 1, "-2.5"), (F(2, 3), 1, "0.7"), (F(1, 20), 1, "0.0"),
            (F(1234), 2, "1234.00"), (F(0), 3, "0.000"),
        ):
            with self.subTest(text):
                self.assertEqual(show(value, decimals), text)

    def test_never_a_negative_zero(self):
        self.assertEqual(show(F(-1, 1000), 1), "0.0")
        self.assertEqual(show(F(-1, 1000), 0), "0")

    def test_at_most_six_decimals_and_no_float(self):
        self.assertEqual(show(F(1, 3), 9), "0.333333")
        self.assertEqual(show(F(10 ** 30 + 1), 0), str(10 ** 30 + 1))


if __name__ == "__main__":
    unittest.main()
