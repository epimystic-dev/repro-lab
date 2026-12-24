"""Every rule: what must trigger it, what must not, the wording, and --disable."""

from __future__ import annotations

import unittest

from tests.cases import CASES, RULES
from tests.support import TempCase, lines, run_cli, with_ref

import blankcheck

COUNT_NAMES = (
    "attempts", "count", "examples", "n", "n examples", "n obs", "n samples", "n total", "n trials",
    "nobs", "num", "num examples", "num samples", "num trials", "samples", "trials",
    "n_samples", "num-examples", "Samples")
RATE_WORDS = (
    "acc", "accuracy", "auc", "average", "avg", "f1", "fpr", "iou", "mean", "median", "pct", "percent",
    "percentage", "precision", "rate", "ratio", "recall", "score", "sensitivity", "share", "tpr",
    "top1_accuracy", "error rate")
UNFINISHED = (
    "awaiting", "coming soon", "in progress", "incomplete", "not finished", "not started", "not yet",
    "ongoing", "pending", "queued", "running", "scheduled", "tba", "tbd", "to be added",
    "to be determined", "to do", "todo", "unfinished", "waiting", "wip", "TBD", "Running")
NOT_RUN = (
    "canceled", "cancelled", "missing", "no data", "not evaluated", "not measured", "not run",
    "not tested", "skip", "skipped")


class CaseTable(TempCase):
    def run_case(self, case, *more):
        _, _, _, body, kind, args, book, _, _ = case
        return self.check(self.table(case), *args, *more, name=kind, book=book)

    def table(self, case):
        return with_ref(case[3]) if case[4] == "t.csv" else case[3]

    def test_every_case_gives_exactly_the_expected_rules(self):
        for case in CASES:
            with self.subTest(case[1] + ": " + case[0]):
                self.expect(self.run_case(case), case[7], *case[8])

    def test_text_and_json_agree_on_the_exit_code_and_the_rules(self):
        for case in CASES:
            with self.subTest(case[1] + ": " + case[0]):
                name, _, _, body, kind, args, book, code, rules = case
                extra = self.book(book) if book is not None else []
                r = run_cli(self.write(lines(self.table(case)), kind), *args, *extra)
                self.assertEqual(r.code, code, r)
                told = {w for w in r.out.split() if w.startswith("BLK-")}
                self.assertEqual(told, set(rules), r.out)

    def test_disabling_the_rule_removes_it_and_nothing_else_goes_wrong(self):
        for case in CASES:
            if case[2] or case[1] in ("BLK-000", "BLK-012"):
                continue
            with self.subTest(case[1] + ": " + case[0]):
                report = self.run_case(case, "--disable", case[1])
                self.assertNotIn(case[1], report.rules)

    def test_every_rule_has_a_case_that_fires_and_a_twin_that_does_not(self):
        ids = {r.id for r in blankcheck.ALL_RULES}
        self.assertEqual({c[1] for c in CASES if not c[2] and c[1] in c[8]}, ids)
        self.assertEqual({c[1] for c in CASES if c[2] and c[1] not in c[8]}, ids)

    def test_every_finding_carries_the_text_of_its_rule(self):
        known = {r[0]: r for r in RULES}
        for case in CASES:
            for f in self.run_case(case).findings:
                with self.subTest(case[0]):
                    _, severity, _, hint, citation = known[f["rule_id"]]
                    self.assertEqual((f["severity"], f["citation"]), (severity, citation))
                    if f["rule_id"] == "BLK-012":           # the option that settles it
                        hint = '--average "mean=a..c" if it covers these rows; --label "mean=data" if '
                        self.assertTrue(f["hint"].startswith(hint), f["hint"])
                    else:
                        self.assertEqual(f["hint"], hint)
                    self.assertTrue(f["path"].endswith(case[4]))
                    self.assertTrue(f["message"].endswith((".", "]", "?")), f["message"])


class RuleTable(unittest.TestCase):
    def test_ids_severities_titles_hints_and_sources(self):
        found = [(r.id, r.severity.value, r.title, r.hint, r.citation) for r in blankcheck.ALL_RULES]
        self.assertEqual(sorted(found), sorted(RULES))

    def test_every_rule_has_a_description(self):
        for r in blankcheck.ALL_RULES:
            self.assertTrue(r.description.strip(), r.id)


class Wording(TempCase):
    """The messages, word for word."""

    def said(self, body, rule, message, *args, **more):
        report = (self.check if "name" in more else self.proven)(body, *args, **more)
        self.assertIn(message, report.messages(rule), report.findings)

    def test_messages(self):
        for body, rule, message, *args in (
            ("task,score / a,71.2 / b,1 000 / c,70.0 / mean,70.6", "BLK-000",
             'column score was not checked: 1 cell can be read neither as a number nor as a mark '
             '("1 000" in line 3).'),
            ("task,score / a,60.0 / b, / c,75.0 / mean,45.0", "BLK-001",
             "mean of score = 45.0 counts 1 cell without a number as 0 (1 blank). "
             "Left out, it would be 67.5."),
            ("task,score / a,60.0 / b,0.0 / c,75.0 / mean,67.5", "BLK-002",
             "mean of score = 67.5 leaves out 1 zero that the table shows. "
             "Counting it, it would be 45.0."),
            ("task,score / a,60.0 / b, / c,75.0 / mean,67.5", "BLK-003",
             "mean of score = 67.5 uses 2 of 3 rows, and no count says so (1 blank). "
             "With the gaps as 0 it would be 45.0."),
            ("task,x,y / a,10.0,1.0 / b,20.0, / c,60.0,3.0 / d,50.0,2.0 / mean,40.0,2.0", "BLK-003",
             "mean of x = 40.0 uses only the 3 rows without any gap; 1 that do have a number here are "
             "not in it. With all 4 numbers it would be 35.0."),
            ("task,score / a,60.0 / b, / c,75.0 / mean,63.0", "BLK-004",
             "no reading of the gaps and zeros gives mean of score = 63.0: left out 67.5, "
             "counted as 0 45.0."),
            ("region,sales / north,120 / south, / east,95 / west,80 / total,383", "BLK-004",
             "total of sales = 383 is not the sum of the 3 numbers shown (295). "
             "The 1 cell without a number would have to hold 88."),
            ("task,score / a,60.0 / b, / c,75.0 / mean,67.5 / n,3", "BLK-005",
             "the count given for score is 3, the number of rows; only 2 hold a number."),
            ("task,m1,m2 / a,50.0, / b,90.0,88.0 / c,80.0,79.0 / mean,73.3,83.5 / n,3,2", "BLK-006",
             "m2 has the larger mean (83.5 from 2 rows; m1 has 73.3 from 3), but on the 2 they share "
             "m1 is larger: 85.0 to 83.5."),
            ("run,score / a,60.0 / b,running / c,75.0 / mean,67.5", "BLK-007",
             'mean covers 1 cell marked as not finished (b, score: "running").'),
            ("site,rain / a,12.4 / b,-999 / c,8.0 / d,10.1 / e,9.9", "BLK-008",
             "rain holds -999 in 1 cell, while its other numbers run from 8.0 to 12.4. "
             "It looks like a mark for 'no number'."),
            ("label,recall,support / cat,0.80,5 / dog,0.00,0 / fox,0.60,5", "BLK-008",
             "recall is 0 in 1 row where support is 0 (dog): a rate over nothing has no value, "
             "so this 0 is not a result."),
            ("id,score,status / a,0.8,ok / b,0.0,skipped / c,0.6,ok", "BLK-008",
             'score is 0 in 1 row whose status says "skipped": nothing was measured there.'),
            ("task,score / a,60.0 / b, / c,75.0 / d,NA", "BLK-009",
             "'no number' is written in 2 ways and nothing says what each means: "
             'score (1 blank, 1 "NA").'),
        ):
            with self.subTest(message):
                self.said(body, rule, message, *args)

    def test_far_zero(self):
        self.said("seed,score / s1,71.2 / s2,0.0 / s3,69.8 / s4, / s5,70.4", "BLK-008",
                  "score has 1 zero and 1 gap, and every other number lies between 69.8 and 71.2. "
                  "A zero may stand for 'no number' here. Without zeros the mean is 70.5, "
                  "with them 52.8.")

    def test_json_nan(self):
        self.said('{"s": 1.5} / {"s": NaN}', "BLK-000",
                  "line 2: NaN is not a JSON value (RFC 8259, section 6); write null.", name="t.jsonl")

    def test_balance(self):
        self.said("task,change / a,+3.1 / b,-3.1 / c,+2.0 / d,-2.0 / mean,0.0", "BLK-010",
                  "mean of change = 0.0 is a balance: 2 rows add 5.1 and 2 rows take away 5.1. "
                  "It does not mean that nothing changed.", "--include-info")

    def test_codebook_messages(self):
        self.said("task,score / a,60.0 / b,na / c,75.0", "BLK-011",
                  'the mark "na" in score is not in the codebook.',
                  book={"blankcheck": 1, "marks": {"NA": "not-measured"}})
        self.said("task,score / a,60.0 / b,failed / c,75.0 / mean,67.5", "BLK-011",
                  'the codebook counts "failed" as 0, but mean of score = 67.5 leaves it out. '
                  "By the codebook it would be 45.0.",
                  book={"blankcheck": 1, "marks": {"failed": "counts-as-zero"}})
        self.said("step,loss / 1,0.90 / 2,x / 3,0.70", "BLK-011",
                  'loss is marked "x" (ended) in line 3, but a number follows in line 4.',
                  book={"blankcheck": 1, "marks": {"x": "ended"}})


class ZeroForGaps(TempCase):  # BLK-001
    def test_subject_and_line_point_at_the_summary_cell(self):
        r = self.proven("task,score / a,60.0 / b, / c,75.0 / mean,45.0")
        f = r.findings[0]
        self.assertEqual((f["line"], f["subject"]), (5, "mean / score"))

    def test_some_kinds_as_zero_names_them(self):
        r = self.proven("task,score / a,60.0 / b,failed / c,75.0 / d,NA / e,failed / mean,33.8")
        said = " ".join(r.messages("BLK-001"))
        self.assertIn('counts the cells marked "failed" as 0 and leaves the other gaps out', said)
        self.assertIn("With every gap left out it would be 67.5, with every gap as 0 27.0", said)

    def test_readings_that_all_count_gaps_as_zero_agree(self):
        rows = " / ".join("a%d,1,%s" % (i, "" if i < 30 else "NA" if i == 30 else "43.0") for i in range(100))
        r = self.proven("task,k,score / " + rows + " / mean,1,30")
        self.expect(r, 2, "BLK-001", "BLK-009")
        self.assertIn("The digits fit as well if only some of them count as 0", r.messages("BLK-001")[0])

    def test_a_second_column_changes_nothing(self):
        one = "t,score / a,60.0 / b, / c, / d,failed / e,80.0 / mean,35.0"
        two = "t,k,score / a,1,60.0 / b,1, / c,1, / d,1,failed / e,1,80.0 / mean,1,35.0"
        said = [self.expect(self.proven(body), 2, "BLK-001", "BLK-009").messages("BLK-001")
                for body in (one, two)]
        self.assertEqual(said[0], said[1])
        self.assertIn("counts the cells marked blank as 0", said[0][0])

    def test_the_median_is_checked_too(self):
        self.expect(self.proven("task,score / a,60.0 / b, / c,75.0 / median,60.0"), 2, "BLK-001")
        self.expect(self.proven("task,score / a,60.0 / b, / c,75.0 / median,67.5"), 1, "BLK-003")

    def test_a_total_is_the_same_with_and_without_zeros(self):
        self.expect(self.proven("region,sales / north,120 / south, / east,95 / total,215"), 0)

    def test_a_question_when_the_digits_do_not_separate_the_readings(self):
        # 0.02 / 7 and 0.02 / 8 both print as 0.0.
        rows = " / ".join("r%d,0.01" % i for i in range(7))
        body = "task,score / " + rows + " / gap, / %s,0.0"
        r = self.expect(self.proven(body % "mean"), 1, "BLK-012")
        self.assertIn("mean of score: the printed digits do not show", r.messages("BLK-012")[0])
        self.expect(self.proven(body % "mean (n=7)"), 0)
        self.expect(self.proven(body % "mean", "--claim", "count:score=7"), 0)
        self.expect(self.proven(body % "mean (n=8)"), 1, "BLK-005")


class SkippedZeros(TempCase):  # BLK-002
    def test_two_zeros(self):
        r = self.proven("task,score / a,60.0 / b,0.0 / c,75.0 / d,0 / mean,67.5")
        self.expect(r, 2, "BLK-002")
        self.assertIn("leaves out 2 zeros that the table shows", r.messages("BLK-002")[0])
        self.assertIn("33.8", r.messages("BLK-002")[0])


class FewerCells(TempCase):  # BLK-003
    GAPS = "task,score / a,60.0 / b, / c,75.0 / "

    def test_a_count_stated_on_the_command_line(self):
        self.expect(self.proven(self.GAPS[:-3], "--claim", "score=67.5", "--claim", "count:score=2"), 0)
        self.expect(self.proven(self.GAPS[:-3], "--claim", "score=67.5", "--claim", "count:score=3"),
                    1, "BLK-005")

    def test_a_count_on_the_command_line_for_a_printed_average(self):
        # It is a stated count like any other and must not be dropped in silence.
        self.expect(self.proven(self.GAPS + "mean,67.5", "--claim", "count:score=2"), 0)
        self.expect(self.proven(self.GAPS + "mean,67.5", "--claim", "count:score=3"), 1, "BLK-005")

    def test_a_count_column_beside_an_average_column(self):
        body = "model,A,B,C,Average,n / x,60.0,80.0,,70.0,%s / y,50.0,60.0,70.0,60.0,3 / z,40.0,45.0,50.0,45.0,3"
        self.expect(self.proven(body % "2"), 0)
        self.expect(self.proven(body % "3"), 1, "BLK-005")

    def test_a_wrong_count_in_the_label_does_not_silence_the_rule(self):
        r = self.proven(self.GAPS + "mean (n=4),67.5")
        self.expect(r, 1, "BLK-003")

    def test_two_readings_that_both_leave_the_gap_out(self):
        r = self.check("t,x,y / a,70.1,1.0 / b,69.8, / c,70.2,2.0 / d,70.0,3.0 / e,69.9,1.0 / f,70.0,3.0 / "
                       "g,,2.0 / mean,70,2.0", "--average", "mean=a..g")
        self.assertEqual(sorted(r.average("x")["fits"]), ["complete rows only", "left out"])
        self.expect(r, 1, "BLK-003")
        self.assertEqual([f["subject"] for f in r.findings], ["mean / x", "mean / y"])

    def test_a_count_of_rows_in_the_label(self):
        self.expect(self.proven(self.GAPS + "mean (n=3),67.5"), 1, "BLK-005")

    def test_an_average_column_speaks_of_columns(self):
        r = self.check("model,A,B,C,Average / x,60.0,80.0,,70.0 / y,50.0,60.0,70.0,60.0 / "
                       "z,40.0,45.0,50.0,45.0")
        self.expect(r, 1, "BLK-003")
        self.assertEqual(r.messages("BLK-003"), [
            "Average of x = 70.0 uses 2 of 3 columns, and no count says so (1 blank). "
            "With the gaps as 0 it would be 46.7."])

    def test_a_claim_speaks_of_a_missing_count(self):
        r = self.proven("task,score / a,60.0 / b, / c,75.0", "--claim", "score=67.5")
        self.expect(r, 1, "BLK-003")
        self.assertIn("the claimed mean of score = 67.5 uses 2 of 3 rows, and no count was given with it",
                      r.messages("BLK-003")[0])

    def test_gaps_that_follow_a_category_are_named(self):
        r = self.proven("task,kind,score / a,closed,60.0 / b,open, / c,closed,75.0 / d,open, / mean,,67.5")
        self.expect(r, 1, "BLK-003")
        self.assertIn('The gaps are exactly the rows with kind = "open".', r.messages("BLK-003")[0])

    def test_gaps_that_nearly_follow_a_category_are_not(self):
        r = self.proven("task,kind,score / a,closed,60.0 / b,open, / c,closed,75.0 / d,open, / "
                       "e,open,60.0 / mean,,65.0")
        self.expect(r, 1, "BLK-003")
        self.assertNotIn("exactly", r.messages("BLK-003")[0])


class NoReading(TempCase):  # BLK-004
    def test_a_gap_in_another_column_is_enough(self):
        r = self.check("task,x,y / a,60.0,1.0 / b,70.0, / c,75.0,3.0 / mean,63.0,2.0", "--average",
                       "mean=a..c")
        self.expect(r, 1, "BLK-003", "BLK-004")
        self.assertIn("mean of x = 63.0", r.messages("BLK-004")[0])

    def test_a_zero_is_enough(self):
        self.expect(self.proven("task,x,y / a,60.0,1.0 / b,0.0,2.0 / c,75.0,3.0 / mean,63.0,2.0"),
                    1, "BLK-004")

    def test_the_needed_value_is_given_when_it_is_possible(self):
        # 3 * 66 - 135 = 63, which lies between the smallest and the largest number.
        r = self.proven("task,score / a,60.0 / b, / c,75.0 / mean,66.0")
        self.expect(r, 1, "BLK-004")
        self.assertIn("It would fit if the 1 cell without a number held 63.0 on average",
                      r.messages("BLK-004")[0])

    def test_more_than_four_kinds_of_gap(self):
        r = self.proven("task,score / a,60.0 / b,NA / c,failed / d,timeout / e,- / f,crashed / g,75.0 / "
                       "mean,50.0")
        self.expect(r, 1, "BLK-004", "BLK-009")
        self.assertIn("The gaps are of 5 kinds; which of them might count as 0 was not tried.",
                      r.messages("BLK-004")[0])

    def test_a_mean_that_is_the_total_of_its_cells_is_a_note(self):
        r = self.proven("task,x,support / a,60.0,2 / b,70.0,0 / c,80.0,3 / mean,70.0,5")
        self.expect(r, 0)
        self.assertIn("mean of support = 5 is the total of its cells, not their mean", r.file["notes"])


class SharedOrder(TempCase):  # BLK-006
    def test_one_unit_of_the_last_decimal_is_not_enough(self):
        body = "task,m1,m2 / a,50.0, / b,90.0,%s / c,80.0,%s / mean,73.3,%s / n,3,2"
        self.expect(self.proven(body % ("89.9", "79.9", "84.9")), 0)
        self.expect(self.proven(body % ("89.8", "79.8", "84.8")), 1, "BLK-006")

    def test_one_shared_cell_is_not_enough(self):
        self.expect(self.proven("task,m1,m2 / a,50.0, / b,90.0,88.0 / c,,80.0 / mean,70.0,84.0 / n,2,2"), 0)

    def test_gaps_that_are_a_whole_category_are_left_alone(self):
        body = ("task,kind,m1,m2 / a,x,50.0, / b,%s,40.0, / c,%s,90.0,88.0 / d,y,80.0,79.0 / "
                "mean,,65.0,83.5 / n,,4,2")
        self.expect(self.proven(body % ("x", "y")), 0)
        self.expect(self.proven(body % ("y", "x")), 1, "BLK-006")

    def test_an_average_column(self):
        r = self.check("model,A,B,C,Average / x,90.0,80.0,50.0,73.3 / y,88.0,79.0,-,83.5 / "
                       "z,40.0,50.0,60.0,50.0")
        self.expect(r, 1, "BLK-003", "BLK-006")
        self.assertEqual(r.messages("BLK-006"), [
            "y has the larger mean (83.5 from 2 columns; x has 73.3 from 3), but on the 2 they share "
            "x is larger: 85.0 to 83.5."])


class Unfinished(TempCase):  # BLK-007
    def test_every_word_of_the_list(self):
        for word in UNFINISHED:
            with self.subTest(word):
                self.expect(self.proven("run,score / a,60.0 / b,%s / c,75.0 / mean,67.5" % word),
                            1, "BLK-007")

    def test_a_reason_counts_like_a_mark(self):
        r = self.proven("run,score,status / a,60.0,ok / b,,running / c,75.0,ok / mean,67.5,")
        self.expect(r, 1, "BLK-007")

    def test_without_an_average_there_is_nothing_to_say(self):
        for word in UNFINISHED:
            with self.subTest(word):
                self.expect(self.proven("run,score / a,60.0 / b,%s / c,75.0" % word), 0)


class NumbersThatStandForNone(TempCase):  # BLK-008
    def test_codes_of_nines(self):
        for code in ("-99", "-999", "-9999", "-999.0", "999", "9999", "999.0"):
            with self.subTest(code):
                self.expect(self.proven("site,rain / a,12.4 / b,%s / c,8.0 / d,10.1" % code), 1, "BLK-008")

    def test_numbers_that_only_look_like_codes(self):
        for body in ("a,12.4 / b,99 / c,8.0 / d,10.1",        # two nines, positive
                     "a,12.4 / b,-999 / c,8.0",               # only two other numbers
                     "a,12.4 / b,999 / c,150.0 / d,10.1",     # not ten times as large
                     "a,-12.4 / b,-99 / c,8.0 / d,10.1",      # another number is negative
                     "a,12.4 / b,-998 / c,8.0 / d,10.1",
                     "a,12.4 / b,-1 / c,8.0 / d,10.1",        # never suspected
                     "a,12.4 / b,-9 / c,8.0 / d,10.1"):
            with self.subTest(body):
                self.expect(self.proven("site,rain / " + body), 0)

    def test_an_average_that_counts_the_code(self):
        # 12.4 - 999 + 8.0 + 10.1 + 9.9 = -958.6; over 5 it is -191.72. Without the code 10.1.
        r = self.proven("site,rain / a,12.4 / b,-999 / c,8.0 / d,10.1 / e,9.9 / mean,-191.7")
        self.expect(r, 1, "BLK-008")
        self.assertIn("mean of rain = -191.7 counts it as a number; without it the mean is 10.1.",
                      r.messages("BLK-008")[0])

    def test_an_average_that_leaves_the_code_out(self):
        r = self.proven("site,rain / a,12.4 / b,-999 / c,8.0 / d,10.1 / e,9.9 / mean,10.1")
        self.expect(r, 1, "BLK-008")
        self.assertNotIn("counts it", r.messages("BLK-008")[0])

    def test_every_name_of_a_count_column(self):
        for name in COUNT_NAMES:
            label = ("--label", name + "=count") if "total" in name else ()
            with self.subTest(name):
                body = "label,accuracy,%s / cat,0.80,5 / dog,0.00,%d / fox,0.60,5"
                self.expect(self.check(body % (name, 0), *label), 1, "BLK-008")
                self.expect(self.check(body % (name, 4), *label), 0)

    def test_every_word_for_a_rate(self):
        for name in RATE_WORDS:
            label = ("--label", name + "=data") if name in ("average", "avg", "mean", "median") else ()
            with self.subTest(name):
                body = "label,%s,samples / cat,0.80,5 / dog,0.00,%d / fox,0.60,5"
                self.expect(self.check(body % (name, 0), *label), 1, "BLK-008")
                self.expect(self.check(body % (name, 4), *label), 0)

    def test_a_column_that_is_no_rate(self):
        self.expect(self.proven("label,errors,samples / cat,3,5 / dog,0,0 / fox,2,5"), 0)

    def test_support_only_concerns_rates_taken_over_it(self):
        for name, rules in (("recall", 1), ("sensitivity", 1), ("tpr", 1),
                            ("precision", 0), ("f1", 0), ("accuracy", 0)):
            with self.subTest(name):
                r = self.proven("label,%s,support / cat,0.80,5 / dog,0.00,0 / fox,0.60,5" % name)
                self.expect(r, rules, *(["BLK-008"] if rules else []))

    def test_every_reason_that_says_not_run(self):
        for word in NOT_RUN + UNFINISHED:
            with self.subTest(word):
                self.expect(self.proven("id,score,status / a,0.8,ok / b,0.0,%s / c,0.6,ok" % word),
                            1, "BLK-008")

    def test_a_failure_may_well_score_zero(self):
        for word in ("failed", "error", "timeout"):
            with self.subTest(word):
                self.expect(self.proven("id,score,status / a,0.8,ok / b,0.0,%s / c,0.6,ok" % word), 0)

    def test_a_far_zero_needs_a_gap(self):
        self.expect(self.proven("seed,score / s1,71.2 / s2,0.0 / s3,69.8 / s4,70.4"), 0)

    def test_a_far_zero_needs_three_different_numbers(self):
        self.expect(self.proven("seed,score / s1,71.2 / s2,0.0 / s3,69.8 / s4, / s5,71.2"), 0)

    def test_a_far_zero_needs_positive_numbers(self):
        self.expect(self.proven("seed,score / s1,-71.2 / s2,0.0 / s3,-69.8 / s4, / s5,-70.4"), 0)

    def test_declared_as_measured(self):
        far = "seed,score / s1,71.2 / s2,0.0 / s3,69.8 / s4, / s5,70.4"
        self.expect(self.proven(far, book={"blankcheck": 1, "marks": {
            "0.0": "measured", "<blank>": "unknown"}}), 0)
        code = "site,rain / a,12.4 / b,-999 / c,8.0 / d,10.1 / e,9.9"
        self.expect(self.proven(code, book={"blankcheck": 1, "marks": {"-999": "measured"}}), 0)


class SeveralMarks(TempCase):  # BLK-009
    def test_one_mark_in_each_of_two_columns(self):
        self.expect(self.proven("task,x,y / a,60.0,1.5 / b,,2.5 / c,75.0,NA"), 0)

    def test_columns_with_the_same_marks_share_a_finding(self):
        r = self.proven("task,x,y / a,60.0,1.5 / b,,NA / c,75.0,2.5 / d,NA, / e,70.0,3.5")
        self.expect(r, 1, "BLK-009")
        said = r.messages("BLK-009")
        self.assertEqual(len(said), 1)
        self.assertIn("x (", said[0])
        self.assertIn("y (", said[0])

    def test_a_word_in_a_column_that_is_not_averaged_may_be_a_setting(self):
        body = "id,gamma / a, / b,0.1 / c,0.2 / d,scale / e,0.3"
        self.expect(self.proven(body), 0)
        self.expect(self.proven(body + " / mean (n=3),0.2"), 1, "BLK-009")

    def test_rows_outside_the_average_do_not_count(self):
        table = "set,x,y / d1,71.2,70.1 / d2,65.4,60.0 / d3,55.1,68.0 / Average,63.9,66.0"
        self.expect(self.proven(table + " / Wilcoxon p,0.04,- / Improvement,1.2,"), 0)
        self.expect(self.proven(table + " / p-value,ref,0.04 / Improvement,,+3.3%"), 0)
        inside = "set,x,y / d1,60.0,50.0 / d2,70.0, / d3,75.0,70.0 / d4,65.0,NA / mean,67.5,60.0"
        self.expect(self.proven(inside), 1, "BLK-003", "BLK-009")

    def test_words_that_say_what_happened(self):
        table = "id,start,end / s1,12.1,10.0 / s2,14.0,%s / s3,11.3,10.8 / s4,13.2,%s / mean,12.65,10.40 / n,4,2"
        for one, other in (("died", "withdrawn"), ("lost to follow-up", "withdrawn"),
                           ("dropout", "died"), ("not done", "refused"), ("memory out", "timeout")):
            with self.subTest(one=one, other=other):
                self.expect(self.proven(table % (one, other)), 0)
        self.expect(self.proven((table % ("xq", "zz")).replace(" / n,4,2", "")), 1, "BLK-003", "BLK-009")

    def test_gaps_with_a_reason_do_not_count(self):
        self.expect(self.proven("id,score,status / a,0.8,ok / b,,timeout / c,0.6,ok / d,NA,failed"), 0)

    def test_gaps_with_a_meaning_do_not_count(self):
        self.expect(self.proven("task,score / a,60.0 / b, / c,75.0 / d,NA", book={
            "blankcheck": 1, "marks": {"NA": "not-measured", "<blank>": "does-not-apply"}}), 0)

    def test_limits_are_one_mark(self):
        self.expect(self.proven("task,score / a,60.0 / b,<0.05 / c,75.0 / d,>= 3 / e,70.0"), 0)
        r = self.proven("task,score / a,60.0 / b,<0.05 / c,75.0 / d,<0.1 / e,70.0 / mean,68.3")
        self.expect(r, 1, "BLK-003")
        self.assertIn("2 given only as a limit", r.messages("BLK-003")[0])


class Balance(TempCase):  # BLK-010
    BODY = "task,change / a,+3.1 / b,-3.1 / c,+2.0 / d,-2.0 / %s,0.0"

    def test_hidden_by_default_and_counted(self):
        r = self.proven(self.BODY % "mean")
        self.expect(r, 0)
        self.assertEqual(r.summary["hidden_info"], 1)

    def test_strict_makes_it_count(self):
        self.expect(self.proven(self.BODY % "mean", "--strict"), 1, "BLK-010")

    def test_a_total(self):
        self.expect(self.proven(self.BODY % "total", "--include-info"), 0, "BLK-010")

    def test_a_small_net_change_is_no_balance(self):
        self.expect(self.proven("task,change / a,+3.1 / b,-3.1 / c,+2.0 / d,-1.0 / total,1.0",
                               "--include-info"), 0)


if __name__ == "__main__":
    unittest.main()
