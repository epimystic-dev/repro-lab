"""Files: what is read, what is refused, and that nothing unread is ever healthy."""

from __future__ import annotations

import os
import tracemalloc
import unittest
from unittest import mock

from tests.support import EXAMPLES, Report, TempCase, run_cli

from blankcheck import Options, ScanResult, Verdict, scan
from blankcheck.model import Refused
from blankcheck.tables import load

GOOD = "task,score,ref\na,60.0,1.1\nb,,1.2\nc,75.0,1.3\nmean,67.5,1.2\n"


class RefusedFiles(TempCase):
    def test_damaged_tables(self):
        for name, body in (
            ("empty", b""),
            ("only a byte-order mark", b"\xef\xbb\xbf"),
            ("only a UTF-16 byte-order mark", b"\xff\xfe"),
            ("only white space", b" \n\t\n  \r\n"),
            ("names without rows", b"task,score\n"),
            ("names without rows or line end", b"task,score"),
            ("names that are all numbers", b"1,2,3\n4,5,6\n7,8,9\n"),
            ("a row longer than the names", b"task,score\na,60.0\nb,70.0,80.0\n"),
            ("an open quote", b'task,score\na,60.0\n"b,70.0\n'),
            ("text after a closing quote", b'task,score\na,60.0\n"b"x,70.0\n'),
            ("only summary rows", b"task,score\nmean,60.0\nmedian,50.0\n"),
            ("no number column", b"task,note\na,good\nb,bad\n"),
            ("nothing but blanks", b"task,score\na,\nb,\n"),
        ):
            with self.subTest(name):
                self.refuse(self.write(body))

    def test_encodings_that_are_not_read(self):
        for name, body in (
            ("UTF-16 LE without a mark", GOOD.encode("utf-16-le")),
            ("UTF-16 BE without a mark", GOOD.encode("utf-16-be")),
            ("UTF-32 with a mark", b"\xff\xfe\x00\x00" + GOOD.encode("utf-32-le")),
            ("UTF-32 BE with a mark", b"\x00\x00\xfe\xff" + GOOD.encode("utf-32-be")),
            ("UTF-16 with an odd number of bytes", b"\xff\xfe" + GOOD.encode("utf-16-le") + b"\x00"),
            ("UTF-16 with half a pair", b"\xff\xfe" + "task,score\na,60.0\n".encode("utf-16-le") + b"\x00\xd8"),
            ("NUL character", GOOD.replace("b,", "b\x00,").encode()),
        ):
            with self.subTest(name):
                self.refuse(self.write(body))

    def test_invalid_utf8_names_the_place_and_the_option(self):
        path = self.write(b"task,score\ncaf\xe9,60.0\nb,80.0\nmean,70.0\n")
        r = self.refuse(path)
        self.assertIn("--encoding", r.err)
        self.assertRegex(r.err.replace(self.tmp, ""), "[0-9]")
        for encoding in ("latin-1", "cp1252"):
            r = Report(run_cli(path, "--json", "--encoding", encoding))
            self.assertEqual((r.code, r.findings, r.file["rows"]), (0, [], 2))

    def test_json_lines(self):
        for name, body in (
            ("a repeated key", b'{"s": 1.5}\n{"s": 2.5, "s": 3.5}\n'),
            ("a repeated key inside", b'{"s": 1.5}\n{"s": 2.5, "m": {"a": 1, "a": 1}}\n'),
            ("NaN", b'{"s": 1.5}\n{"s": NaN}\n'),
            ("Infinity", b'{"s": 1.5}\n{"s": Infinity}\n'),
            ("-Infinity", b'{"s": 1.5}\n{"s": -Infinity}\n'),
            ("a list", b'{"s": 1.5}\n[1.5]\n'),
            ("a number", b'{"s": 1.5}\n2.5\n'),
            ("null", b'{"s": 1.5}\nnull\n'),
            ("a cut line", b'{"s": 1.5}\n{"s": 2.\n'),
            ("two objects on a line", b'{"s": 1.5} {"s": 2.5}\n'),
            ("one document over several lines", b'{\n"s": 1.5\n}\n'),
            ("two paths with one name", b'{"m": {"s": 1.5}, "m.s": 2.5}\n{"m": {"s": 1.5}}\n'),
            ("30 levels", b'{"s": 1.5}\n' + b'{"a": ' * 30 + b"1" + b"}" * 30 + b"\n"),
            ("100000 levels", b'{"s": 1.5}\n' + b'{"a": ' * 100000 + b"1" + b"}" * 100000 + b"\n"),
            ("100000 nested lists", b'{"s": 1.5}\n{"a": ' + b"[" * 100000 + b"]" * 100000 + b"}\n"),
            ("empty", b""),
            ("blank lines", b"\n\n  \n"),
            ("only text", b'{"a": "x"}\n{"a": "y"}\n'),
            ("empty objects", b"{}\n{}\n"),
            ("invalid UTF-8", b'{"a": "\xff", "s": 1.5}\n{"s": 2.5}\n'),
        ):
            with self.subTest(name):
                self.refuse(self.write(body, "t.jsonl"))

    def test_the_line_of_a_json_error_is_named(self):
        r = self.refuse(self.write(b'{"s": 1.5}\n\n{"s": 2.5, "s": 3.5}\n', "t.jsonl"))
        self.assertIn("line 3", r.err)

    def test_paths(self):
        folder = os.path.join(self.tmp, "folder.csv")
        os.mkdir(folder)
        self.refuse(os.path.join(self.tmp, "absent.csv"))
        self.refuse(folder)
        self.refuse(self.tmp)
        for name in ("t.txt", "t.xlsx", "t.json", "t.md", "table", "t.csv.bak"):
            with self.subTest(name):
                self.refuse(self.write(GOOD, name))
        r = self.refuse(os.path.join(self.tmp, "a\0b.csv"))
        self.assertIn("<U+0000>", r.err)

    def test_the_extension_is_enough(self):
        for name, body in (("t.tsv", GOOD.replace(",", "\t")), ("t.tab", GOOD.replace(",", "\t")),
                           ("t.ndjson", '{"s": 1.5}\n{"s": 2.5}\n')):
            with self.subTest(name):
                code = 0 if name == "t.ndjson" else 1
                self.assertEqual(run_cli(self.write(body, name)).code, code)

    def test_too_large(self):
        path = self.write(GOOD)
        size = len(GOOD.encode())
        self.refuse(path, "--max-bytes", str(size - 1))
        self.assertEqual(run_cli(path, "--max-bytes", str(size)).code, 1)
        for wrong in ("0", "-1", "many"):
            with self.subTest(wrong):
                self.assertEqual(run_cli(path, "--max-bytes", wrong).code, 2)

    def test_a_high_limit_costs_nothing(self):
        path = self.write("task,score\na,60.0\nb,80.0\n")
        tracemalloc.start()
        try:
            self.assertEqual(run_cli(path, "--max-bytes", "999999999999999").code, 0)
            self.assertLess(tracemalloc.get_traced_memory()[1], 20_000_000)
        finally:
            tracemalloc.stop()

    def test_too_many_cells(self):
        bodies = (("t.csv", "task,x,y\na,1.5\nb,2.5\nc,3.5\n"),
                  ("t.jsonl", '{"x": 1.5}\n{"y": 2.5}\n{"z": 3.5}\n'))
        for name, body in bodies:
            with self.subTest(name):
                path = self.write(body, name)
                with mock.patch("blankcheck.tables.MAX_CELLS", 9):
                    self.assertNotIn("BLK-000", run_cli(path).out)
                with mock.patch("blankcheck.tables.MAX_CELLS", 8):
                    self.assertIn("make more than 8 cells", self.refuse(path).err)

    def test_options_that_do_not_fit_the_file(self):
        path = self.write(GOOD)
        for args in (("--header-line", "99"), ("--where", "task=zzz"), ("--where", "nope=a"),
                     ("--claim", "nope=1"), ("--claim", "median:nope=1"), ("--claim", "count:nope=1"),
                     ("--claim", "task=1"), ("--claim", "rate:score=1"),
                     ("--where", "task=a", "--where", "task=b")):
            with self.subTest(args):
                self.refuse(path, *args)
        for wrong in ("0", "-1", "x"):
            with self.subTest(wrong):
                self.assertEqual(run_cli(path, "--header-line", wrong).code, 2)

    def test_a_column_that_only_the_codebook_knows(self):
        for part in ({"columns": {"nope": {"NA": "unknown"}}},
                     {"marks": {"<blank>": "unknown"}, "series": ["nope"]}):
            with self.subTest(part):
                self.refuse(self.write(GOOD), *self.book(dict({"blankcheck": 1}, **part)))


class UnreadColumns(TempCase):
    """A column that is not understood is a finding if an average or a claim needs it, else a
    question. It is never silence.
    """

    def test_columns(self):
        for name, body in (
            ("number and unit", "task,score / a,60.5 / b,70 ms / c,75.5"),
            ("space as group sign", "task,score / a,60.0 / b,1 000 / c,75.0"),
            ("a fraction", "task,score / a,60.0 / b,3/5 / c,75.0"),
            ("a word of true or false", "task,score / a,60.0 / b,TRUE / c,75.0"),
            ("a currency", "task,score / a,60.0 / b,$70 / c,75.0"),
            ("a decimal comma", 'task,score / a,60.0 / b,"70,5" / c,75.0'),
            ("too many digits", "task,score / a,60.0 / b,%s / c,75.0" % ("1" * 61)),
            ("too large an exponent", "task,score / a,60.0 / b,1e999 / c,75.0"),
            ("digits of another script", "task,score / a,60.0 / b,%s / c,75.0" % (chr(0x0667) * 2)),
        ):
            with self.subTest(name):
                for r, code, rule in ((self.check(body), 1, "BLK-012"),
                                      (self.check(body, "--claim", "score=67.5"), 2, "BLK-000"),
                                      (self.proven(body + " / mean,67.5"), 2, "BLK-000")):
                    self.expect(r, code, rule)
                    self.assertIn("column score was not checked", r.messages(rule)[0])
                    self.assertIn("line 3", r.messages(rule)[0])

    def test_json_columns(self):
        for name, body in (
            ("true among numbers", '{"s": 1.5} / {"s": true} / {"s": 2.5}'),
            ("a number in quotes", '{"s": 1.5} / {"s": "2.0"} / {"s": 2.5}'),
            ("all numbers in quotes", '{"n": 1, "s": "71.3"} / {"n": 2, "s": "70.1"}'),
            ("5000 digits", '{"s": 1.5} / {"s": %s} / {"s": 2.5}' % ("7" * 5000)),
            ("1e999", '{"s": 1.5} / {"s": 1e999} / {"s": 2.5}'),
        ):
            with self.subTest(name):
                refused = "too long or out of range" in self.check(body, name="t.jsonl").text
                self.expect(self.check(body, name="t.jsonl"), 1 + refused, "BLK-000" if refused else "BLK-012")
                self.expect(self.check(body, "--claim", "s=2.0", name="t.jsonl"), 2, "BLK-000")

    def test_the_other_columns_are_still_checked(self):
        r = self.proven("task,x,y / a,60.0,1.5 / b,1 000, / c,75.0,2.5 / mean,67.5,1.3")
        self.expect(r, 2, "BLK-000", "BLK-001")

    def test_nothing_is_computed_from_an_unread_column(self):
        r = self.check("task,x,y / a,60.0,1.5 / b,1 000,2.0 / c,75.0,2.5 / mean,67.5,2.0")
        self.assertEqual([a["of"] for a in r.file["averages"]], ["y"])

    def test_decimal_commas_that_would_hide_as_text(self):
        r = self.check('task,n,score / a,1,"71,2" / b,2,"70,5" / c,3,"69,1"')
        self.expect(r, 1, "BLK-012")
        self.assertIn("--decimal comma", r.messages("BLK-012")[0])


class SameTableManyForms(TempCase):
    def forms(self):
        crlf = GOOD.replace("\n", "\r\n")
        return (("UTF-8", GOOD.encode()), ("byte-order mark", b"\xef\xbb\xbf" + GOOD.encode()),
                ("UTF-16 LE", b"\xff\xfe" + GOOD.encode("utf-16-le")),
                ("UTF-16 BE", b"\xfe\xff" + GOOD.encode("utf-16-be")),
                ("UTF-16 CRLF", b"\xff\xfe" + crlf.encode("utf-16-le")),
                ("CRLF", crlf.encode()), ("CR", GOOD.replace("\n", "\r").encode()),
                ("no last line end", GOOD.rstrip("\n").encode()))

    def test_encodings_and_line_ends(self):
        path = self.write(GOOD)
        first = run_cli(path, "--json").out
        self.assertIn("BLK-003", first)
        for name, body in self.forms():
            with self.subTest(name):
                self.write(body)
                self.assertEqual(run_cli(path, "--json").out, first)

    def test_separators(self):
        for name, body, args in (
            ("t.csv", GOOD.replace(",", ";"), ()),
            ("t.csv", GOOD.replace(",", "\t"), ()),
            ("t.tsv", GOOD.replace(",", "\t"), ()),
            ("t.csv", GOOD.replace(",", ";"), ("--delimiter", "semicolon")),
            ("t.csv", GOOD.replace(",", "\t"), ("--delimiter", "tab")),
            ("t.tsv", GOOD, ("--delimiter", "comma")),
        ):
            with self.subTest((name, args)):
                r = Report(run_cli(self.write(body, name), "--json", *args))
                self.assertEqual((r.rules, r.code, r.findings[0]["line"]), ({"BLK-003"}, 1, 5))

    def test_a_separator_line(self):
        r = self.check("sep=; / task;score;ref / a;60.0;1.1 / b;;1.2 / c;75.0;1.3 / mean;67.5;1.2")
        self.expect(r, 1, "BLK-003")
        self.assertEqual((r.findings[0]["line"], r.file["rows"]), (6, 3))

    def test_a_json_file_with_a_mark_and_blank_lines(self):
        body = b'\xef\xbb\xbf{"s": 1.5}\r\n\r\n{"s": 2.5}\r\n'
        r = Report(run_cli(self.write(body, "t.jsonl"), "--json"))
        self.assertEqual((r.code, r.file["rows"], r.findings), (0, 2, []))


class ReadingRows(TempCase):
    def test_decimal_comma_is_noticed_and_said(self):
        r = self.check("task;score / a;60,5 / b;80,5 / mean;70,5")
        self.expect(r, 0)
        self.assertIn("comma", " ".join(r.file["notes"]))
        self.assertEqual(r.average("score")["fits"], ["left out"])
        self.expect(self.check("task;score;ref / a;60,5;1,1 / b;;1,2 / c;80,5;1,3 / mean;47,0;1,2"), 2, "BLK-001")

    def test_decimal_comma_is_not_assumed_when_points_are_used(self):
        self.expect(self.check("task;score / a;71,2 / b;70.5 / c;69.5"), 1, "BLK-012")

    def test_three_digits_after_the_comma_are_a_group(self):
        # (1234 + 2346) / 2 = 1790
        r = self.check("task;score / a;1,234 / b;2,346 / mean;1,790")
        self.expect(r, 0)
        self.assertEqual(r.readings("score")["left out"], ("1790.000000", 2))

    def test_a_leading_zero_proves_a_decimal_comma(self):
        # (0.713 + 0.699) / 3 = 0.4707
        r = self.check("model;acc;ref / a;0,713;1,1 / b;;1,2 / c;0,699;1,3 / mean;0,471;1,2")
        self.expect(r, 2, "BLK-001")
        self.assertIn("Left out, it would be 0.706", r.messages("BLK-001")[0])

    def test_a_comma_that_can_be_either_is_named(self):
        for body, told in (("model;cases / a;1,713 / b;2,699", True), ("model;cases / a;1,71 / b;2,69", False),
                           ('model,cases / a,"1,713" / b,"2,699"', False)):
            with self.subTest(body):
                notes = self.expect(self.check(body), 0).file["notes"]
                self.assertEqual(bool([n for n in notes if "--decimal comma" in n]), told)

    def test_decimal_option_wins(self):
        r = self.check("task;score / a;1,234 / b;2,346 / mean;1,790", "--decimal", "comma")
        self.expect(r, 0)
        self.assertEqual(r.readings("score")["left out"], ("1.790000", 2))
        self.expect(self.check("task;score / a;60,5 / b;80,5 / c;1.0 / d;2.0 / e;3.0", "--decimal", "point"),
                    1, "BLK-012")

    def test_a_short_row(self):
        r = self.check("task,x,y / a,60.0,1.5 / b,61.0 / c,75.0,2.5 / mean,65.3,2.0")
        self.expect(r, 1, "BLK-003")
        self.assertIn("1 cut short", r.messages("BLK-003")[0])

    def test_empty_cells_beyond_the_names_are_harmless(self):
        self.expect(self.check("task,score / a,60.0,, / b,80.0, / mean,70.0,,"), 0)

    def test_line_numbers_after_a_quoted_line_break(self):
        r = self.proven('task,score / "a\nb",60.0 / c, / d,75.0 / mean,67.5')
        self.expect(r, 1, "BLK-003")
        self.assertEqual(r.findings[0]["line"], 6)

    def test_titles_above_and_units_below_the_names(self):
        body = "Results of the first round / task,score,ref / ,points,points / a,60.0,1.1 / b,,1.2 / c,75.0,1.3 / mean,67.5,1.2"
        r = self.check(body, "--header-line", "2", "--units")
        self.expect(r, 1, "BLK-003")
        self.assertEqual((r.file["rows"], r.findings[0]["line"]), (3, 7))

    def test_true_and_false(self):
        self.expect(self.check("run,ok / a,true / b,False / c,TRUE"), 0)

    def test_nested_objects(self):
        r = self.check('{"m": {"a": {"s": 60.0}}} / {"m": {"a": {"s": null}}} / {"m": {"a": {"s": 75.0}}}',
                       "--claim", "m.a.s=67.5", name="t.jsonl")
        self.expect(r, 1, "BLK-003")
        self.assertIn("the claimed mean of m.a.s = 67.5", r.messages("BLK-003")[0])

    def test_three_marks_in_json(self):
        r = self.check('{"i": "a", "s": 1.5} / {"i": "b", "s": null} / {"i": "c"} / {"i": "d", "s": ""} / '
                       '{"i": "e", "s": 2.5}', name="t.jsonl")
        self.expect(r, 1, "BLK-009")
        said = r.messages("BLK-009")[0]
        self.assertIn("in 3 ways", said)
        for part in ("1 null", "1 without the key", "1 blank"):
            self.assertIn(part, said)

    def test_digits_are_kept_as_written(self):
        # 1.10 has two decimals. Read as 1.1 it would allow a wider error, and 1.23 would fit.
        body = '{"s": 1.10} / {"s": 1.30}'
        self.assertEqual(self.check(body, "--claim", "s=1.20", name="t.jsonl").average("s")["fits"],
                         ["left out"])
        self.assertEqual(self.check(body, "--claim", "s=1.23", name="t.jsonl").average("s")["fits"], [])

    def test_a_lone_surrogate_is_reported(self):
        r = self.check('{"i": "a", "s": 1.5} / {"i": "b", "s": "\\ud800"} / {"i": "c", "s": 2.5} / '
                       '{"i": "d", "s": null}', name="t.jsonl")
        self.expect(r, 1, "BLK-009")
        text = run_cli(os.path.join(self.tmp, "t.jsonl"))
        self.assertEqual(text.code, 1)
        self.assertIn("<U+D800>", text.out)

    def test_a_very_long_cell(self):
        for cell in ("x" * 200000, "(" * 200000, "1" * 200000, "*" * 200000, "9" * 60 + "*" * 100000):
            with self.subTest(cell[:3]):
                r = run_cli(self.write("task,score\na,60.0\n%s,70.0\nc,%s\nd,75.0\n" % (cell, cell)))
                self.assertIn(r.code, (0, 1, 2))
                self.assertNotIn("Traceback", r.err)
                if r.code == 2:
                    self.assertIn("BLK-000", r.out)


class Api(TempCase):
    def test_load_returns_a_table_or_raises_refused(self):
        self.assertIsNotNone(load(self.write(GOOD), Options()))
        for path in (os.path.join(self.tmp, "absent.csv"), self.write(b"", "empty.csv"),
                     self.write(GOOD, "t.txt"), self.write(b"task,score\n\xff,1\n", "bad.csv")):
            with self.subTest(os.path.basename(path)):
                with self.assertRaises(Refused) as caught:
                    load(path, Options())
                self.assertTrue(str(caught.exception).strip())

    def test_scan(self):
        r = scan([os.path.join(EXAMPLES, "healthy.csv")], Options())
        self.assertIsInstance(r, ScanResult)
        self.assertEqual((list(r.findings), r.verdict), ([], Verdict.HEALTHY))
        r = scan([os.path.join(EXAMPLES, "results.csv")], Options())
        self.assertEqual(r.verdict, Verdict.UNHEALTHY)
        self.assertEqual([f.rule_id for f in r.findings], ["BLK-001", "BLK-003", "BLK-006"])
        r = scan([os.path.join(self.tmp, "absent.csv")], Options())
        self.assertEqual(r.verdict, Verdict.UNKNOWN)
        self.assertEqual([f.rule_id for f in r.findings], ["BLK-000"])

    def test_scan_of_nothing_is_not_healthy(self):
        try:
            r = scan([], Options())
        except (ValueError, Refused):
            return
        self.assertNotEqual(r.verdict, Verdict.HEALTHY)


if __name__ == "__main__":
    unittest.main()
