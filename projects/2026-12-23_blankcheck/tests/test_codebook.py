"""The codebook: each meaning and its effect, the order of the maps, and every error."""

from __future__ import annotations

import json
import os
import unittest

from tests.support import TempCase, run_cli


def marks(**meaning):
    return {"blankcheck": 1, "marks": meaning}


class Meanings(TempCase):
    LEFT = "task,score / a,60.0 / c,75.0 / b,M / mean,67.5"
    ZERO = "task,score / a,60.0 / c,75.0 / b,M / mean,45.0"

    def test_an_average_that_leaves_the_mark_out(self):
        for meaning, code, rules in (
            ("does-not-apply", 0, []), ("counts-as-zero", 2, ["BLK-011"]), ("not-yet", 1, ["BLK-007"]),
            ("not-measured", 1, ["BLK-003"]), ("ended", 1, ["BLK-003"]), ("unknown", 1, ["BLK-003"]),
        ):
            with self.subTest(meaning):
                self.expect(self.proven(self.LEFT, book=marks(M=meaning)), code, *rules)

    def test_an_average_that_counts_the_mark_as_zero(self):
        for meaning in ("does-not-apply", "not-measured", "ended", "unknown"):
            with self.subTest(meaning):
                self.expect(self.proven(self.ZERO, book=marks(M=meaning)), 2, "BLK-001")
        self.expect(self.proven(self.ZERO, book=marks(M="counts-as-zero")), 0)

    def test_a_stated_count_is_enough(self):
        body = self.LEFT.replace("mean", "mean (n=2)")
        for meaning in ("not-measured", "ended", "unknown"):
            with self.subTest(meaning):
                self.expect(self.proven(body, book=marks(M=meaning)), 0)

    def test_without_an_average(self):
        body = "task,score / a,60.0 / c,75.0 / b,M"
        for meaning in ("does-not-apply", "counts-as-zero", "not-yet", "not-measured", "ended", "unknown"):
            with self.subTest(meaning):
                self.expect(self.proven(body, book=marks(M=meaning)), 0)

    def test_a_number_can_be_a_mark(self):
        body = "task,score / a,60.0 / b,-1 / c,75.0 / mean,67.5"
        r = self.expect(self.proven(body, book=marks(**{"-1": "not-measured"})), 1, "BLK-003")
        self.assertEqual(r.series("score")["numbers"], 2)
        # The text has to be the same: -1.0 stays a number, and 134 / 3 = 44.7.
        self.expect(self.proven("task,score / a,60.0 / b,-1.0 / c,75.0 / mean,44.7",
                               book=marks(**{"-1": "not-measured"})), 0)


class Unmet(TempCase):
    def test_a_mark_that_never_occurs_is_named(self):
        r = self.proven("task,score / a,60.0 / b,failed / c,75.0", book=marks(failled="unknown", failed="unknown"))
        self.assertTrue([n for n in self.expect(r, 0).file["notes"] if '"failled"' in n])
        r = self.proven("task,score / a,60.0 / b,failed / c,75.0", book=marks(failed="unknown"))
        self.assertFalse([n for n in self.expect(r, 0).file["notes"] if "codebook" in n])

    def test_a_column_of_the_codebook_is_a_column_of_numbers(self):
        book = {"blankcheck": 1, "columns": {"score": {"zork": "counts-as-zero"}}}
        body = "task,cost,score / a,1.5,60.0 / b,2.5,zork / c,3.5,zork"
        self.expect(self.proven(body, book=book), 0)
        self.expect(self.proven(body + " / mean,2.5,60.0", book=book), 2, "BLK-011")
        r = self.proven("task,cost,score / a,1.5,zork / b,2.5,zork", book=book)
        self.assertTrue([n for n in self.expect(r, 0).file["notes"] if "not read as numbers" in n])


class Ended(TempCase):
    def test_a_number_must_come_before(self):
        self.expect(self.proven("step,loss / 1,x / 2,0.70", book=marks(x="ended")), 2, "BLK-011")
        # Nothing before and nothing behind: r1 never ran.
        r = self.proven("run,step,loss / r1,1,x / r2,1,0.80 / r2,2,0.70",
                       book=dict(marks(x="ended"), series=["run"]))
        self.expect(r, 2, "BLK-011")
        self.assertIn("no number comes before it", r.messages("BLK-011")[0])

    def test_each_series_by_itself(self):
        body = "run,step,loss / r1,1,0.90 / r1,2,x / r2,1,0.80 / r2,2,0.70"
        self.expect(self.proven(body, book=marks(x="ended")), 2, "BLK-011")
        self.expect(self.proven(body, book=dict(marks(x="ended"), series=["run"])), 0)
        body = "run,step,loss / r1,1,0.90 / r2,1,x / r2,2,0.70"
        self.expect(self.proven(body, book=dict(marks(x="ended"), series=["run"])), 2, "BLK-011")

    def test_a_gap_at_the_end_is_never_taken_for_an_end(self):
        r = self.proven("step,loss / 1,0.90 / 2,0.70 / 3,")
        self.expect(r, 0)
        self.assertNotIn("ended", r.text)


class Order(TempCase):
    def test_the_map_of_a_column_comes_first(self):
        # The mean of x counts NA as 0, the mean of y leaves it out.
        body = "task,x,y / a,60.0,10.0 / b,NA,NA / c,75.0,20.0 / mean,45.0,15.0"
        general = marks(NA="counts-as-zero")
        self.expect(self.proven(body, book=general), 2, "BLK-011")
        own = dict(general, columns={"y": {"NA": "does-not-apply"}})
        self.expect(self.proven(body, book=own), 0)

    def test_the_reason_comes_before_the_mark(self):
        body = "id,score,status / a,60.0,ok / b,,timeout / c,75.0,ok / mean,45.0,"
        self.expect(self.proven(body, book={"blankcheck": 1, "marks": {"<blank>": "does-not-apply"},
                                           "reasons": {"timeout": "counts-as-zero"}}), 0)
        self.expect(self.proven(body, book={"blankcheck": 1, "marks": {"<blank>": "counts-as-zero"},
                                           "reasons": {"timeout": "does-not-apply"}}), 2, "BLK-001")

    def test_a_mark_is_matched_exactly(self):
        self.expect(self.proven("task,score / a,60.0 / b,na / c,75.0", book=marks(NA="unknown")), 2, "BLK-011")
        self.expect(self.proven("task,score / a,60.0 / b, / c,75.0", book=marks(NA="unknown")), 2, "BLK-011")

    def test_the_special_marks(self):
        for name, mark, body in (
            ("t.csv", "<blank>", "task,score / a,60.0 / b, / c,75.0"),
            ("t.csv", "<no cell>", "task,score / a,60.0 / b / c,75.0"),
            ("t.csv", "<limit>", "task,score / a,60.0 / b,<0.5 / c,75.0"),
            ("t.jsonl", "<null>", '{"s": 1.5} / {"s": null} / {"s": 2.5}'),
            ("t.jsonl", "<no key>", '{"i": "a", "s": 1.5} / {"i": "b"} / {"i": "c", "s": 2.5}'),
            ("t.jsonl", "<blank>", '{"s": 1.5} / {"s": ""} / {"s": 2.5}'),
        ):
            with self.subTest((name, mark)):
                self.expect(self.check(body, name=name, book=marks(**{mark: "unknown"})), 0)
                self.expect(self.check(body, name=name, book=marks(other="unknown")), 2, "BLK-011")


class Errors(TempCase):
    """A bad codebook ends the run before any table is read: exit 2 and no report."""

    def stops(self, content):
        table = self.write("task,score\na,60.0\nb,NA\nc,75.0\n")
        r = self.usage_error(table, *self.book(content))
        self.assertEqual(self.usage_error(table, "--json", *self.book(content)).out, "")
        return r

    def test_contents(self):
        good = {"NA": "unknown"}
        for name, content in (
            ("a list", []), ("a number", 1), ("null", None), ("an empty object", {}),
            ("no version", {"marks": good}), ("version 2", {"blankcheck": 2, "marks": good}),
            ("version true", {"blankcheck": True, "marks": good}),
            ("version as text", {"blankcheck": "1", "marks": good}),
            ("an unknown field", {"blankcheck": 1, "marks": good, "mark": good}),
            ("nothing declared", {"blankcheck": 1}),
            ("nothing in the maps", {"blankcheck": 1, "marks": {}, "reasons": {}, "columns": {}}),
            ("only a series", {"blankcheck": 1, "series": ["task"]}),
            ("an empty column map", {"blankcheck": 1, "columns": {"score": {}}}),
            ("a capital letter", marks(NA="Unknown")), ("Ended", marks(NA="Ended")),
            ("a space behind", marks(NA="ended ")), ("an unknown meaning", marks(NA="closed")),
            ("an empty meaning", marks(NA="")), ("a meaning that is null", marks(NA=None)),
            ("a meaning that is a number", marks(NA=0)), ("a meaning that is a list", marks(NA=["unknown"])),
            ("a meaning that is an object", marks(NA={})),
            ("a word that is measured", marks(NA="measured")),
            ("a blank that is measured", marks(**{"<blank>": "measured"})),
            ("marks as a list", {"blankcheck": 1, "marks": ["NA"]}),
            ("marks as null", {"blankcheck": 1, "marks": None}),
            ("reasons as text", {"blankcheck": 1, "marks": good, "reasons": "timeout"}),
            ("a wrong reason", {"blankcheck": 1, "marks": good, "reasons": {"timeout": "zero"}}),
            ("columns without maps", {"blankcheck": 1, "columns": {"score": "unknown"}}),
            ("a wrong meaning in a column", {"blankcheck": 1, "columns": {"score": {"NA": "zero"}}}),
            ("series as text", {"blankcheck": 1, "marks": good, "series": "task"}),
            ("series of numbers", {"blankcheck": 1, "marks": good, "series": [1]}),
        ):
            with self.subTest(name):
                self.stops(content)

    def test_an_empty_key_is_told_how_to_name_an_empty_cell(self):
        for book in ({"blankcheck": 1, "marks": {"": "unknown"}},
                     {"blankcheck": 1, "columns": {"score": {" ": "unknown"}}}):
            r = run_cli(self.write("task,score\na,1.5\nb,\n"), *self.book(book))
            self.assertEqual((r.code, r.out), (2, ""))
            self.assertIn('"<blank>"', r.err)
        r = self.proven("task,score / a,1.5 / b, / c,2.5", book=marks(NA="unknown"))
        self.assertIn('There it is written "<blank>".', r.messages("BLK-011")[0])

    def test_text_that_is_no_codebook(self):
        good = json.dumps(marks(NA="unknown"))
        for name, content in (
            ("empty", ""), ("white space", " \n"), ("not JSON", "NA: unknown"), ("cut", good[:-1]),
            ("more behind", good + "{}"),
            ("a repeated key", '{"blankcheck": 1, "marks": {"NA": "unknown", "NA": "ended"}}'),
            ("a repeated field", '{"blankcheck": 1, "blankcheck": 1, "marks": {"NA": "unknown"}}'),
            ("NaN", '{"blankcheck": NaN, "marks": {"NA": "unknown"}}'),
            ("Infinity", '{"blankcheck": 1, "marks": {"NA": Infinity}}'),
            ("invalid UTF-8", b'{"blankcheck": 1, "marks": {"N\xff": "unknown"}}'),
            ("UTF-16 without a mark", good.encode("utf-16-le")),
            ("very deep", '{"blankcheck": 1, "marks": ' + "[" * 100000 + "]" * 100000 + "}"),
        ):
            with self.subTest(name):
                self.stops(content)

    def test_a_missing_codebook(self):
        table = self.write("task,score\na,60.0\nb,75.0\n")
        self.usage_error(table, "--codebook", os.path.join(self.tmp, "absent.json"))
        self.usage_error(table, "--codebook", self.tmp)
        self.usage_error(table, "--codebook", os.path.join(self.tmp, "a\0b.json"))

    def test_a_byte_order_mark_is_read_or_refused(self):
        for data in (b"\xef\xbb\xbf" + json.dumps(marks(NA="unknown")).encode(),
                     b"\xff\xfe" + json.dumps(marks(NA="unknown")).encode("utf-16-le")):
            table = self.write("task,score\na,60.0\nb,NA\nc,75.0\n")
            path = self.write(data, "codebook.json")
            with self.subTest(data[:3]):
                r = run_cli(table, "--codebook", path)
                self.assertNotIn("Traceback", r.err)
                self.assertIn(r.code, (0, 2))
                self.assertNotIn("BLK-011", r.out)      # never half understood


if __name__ == "__main__":
    unittest.main()
