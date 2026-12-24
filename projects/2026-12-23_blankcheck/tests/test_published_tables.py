"""What cannot be read, labels of many words, and what the report says beside the findings."""

from __future__ import annotations

import unittest

from tests.support import TempCase, lines, run_cli

DAGGER, ARROW, HIDDEN = chr(0x2020), chr(0x2191), chr(0x200B)

SIZES = ("Model,Params (B),MATH,CODE,QA,LOGIC,Average / a,-,71.2,65.4,80.3,55.0,68.0 / "
         "b,-,69.0,60.0,78.9,51.0,64.7 / c,70,70.1,64.0,75.0,54.2,65.8 / d,7,60.0,52.0,70.0,50.0,58.0")


class Unread(TempCase):
    """A printed average that is not read is never passed over."""

    def test_an_average_that_is_not_a_plain_number(self):
        for text in ("~40.7", "40.7 pts", HIDDEN + "40.7", "40.7" + HIDDEN, "[40.7]", "`40.7`", "$40.7",
                     "acc 40.7"):
            with self.subTest(ascii(text)):
                r = self.check("task,a,b / t1,70,60 / t2,71, / t3,72,62 / mean,71," + text)
                self.expect(r, 2, "BLK-000")
                self.assertIn("mean of b was not checked", r.messages("BLK-000")[0])
        r = self.check('{"t":"t1","a":70,"b":60} / {"t":"t2","a":71,"b":null} / {"t":"t3","a":72,"b":62} / '
                       '{"t":"mean","a":71,"b":"40.7"}', name="t.jsonl")
        self.expect(r, 2, "BLK-000")

    def test_a_cell_of_an_average_column(self):
        r = self.check("Method,A,B,C,Avg / base,71.0,60.2,55.5,62.2 / prior,73.1,62.0,-," + ARROW + "45.0 / "
                       "mid,70.0,59.0,54.0,61.0 / ours,75.0,66.0,60.0,67.0")
        self.expect(r, 2, "BLK-000")
        self.assertIn("Avg of prior was not checked", r.messages("BLK-000")[0])
        self.assertFalse([n for n in r.file["notes"] if "is empty" in n])

    def test_a_whole_column_in_another_form(self):
        for form in ("[%s]", "acc %s", "*%s", "$%s", "~%s", "%s ms", "%s " + ARROW, "12/20 (%s%%)"):
            with self.subTest(ascii(form)):
                r = self.check("task,m1,m2 / t1,70.0,%s / t2,60.0, / t3,65.0,%s / mean,65.0,%s"
                               % (form % "80.1", form % "70.0", form % "50.0"))
                self.expect(r, 2, "BLK-000")
                self.assertIn("column m2 was not checked", r.messages("BLK-000")[0])

    def test_emphasis_and_a_dagger_are_read(self):
        for form in ("**%s**", "__%s__", "*%s*", "_%s_", "<b>%s</b>", "<u>**%s**</u>", "\\textbf{%s}",
                     "\\underline{%s}", "%s" + DAGGER, "**%s**" + DAGGER):
            with self.subTest(ascii(form)):
                r = self.check("task,m1,m2 / t1,70.0,%s / t2,60.0, / t3,65.0,%s / mean,65.0,%s"
                               % (form % "80.1", form % "70.0", form % "50.0"))
                self.expect(r, 2, "BLK-001")

    def test_a_task_column_that_cannot_be_read_under_an_average_that_does_not_fit(self):
        r = self.check("model,X,Y,Z,Average / a,70.0,60.0,~20.0,50.0 / b,71.0,59.0,35.0,55.0 / "
                       "c,60.0,50.0,40.0,50.0")
        self.expect(r, 2, "BLK-000")

    def test_an_average_column_that_the_user_names(self):
        body = "Modell,X,Y,Mittel / a,70.0,60.0,~65.0 / b,71.0,59.0,~65.0"
        self.expect(self.check(body), 0)
        self.expect(self.check(body, "--label", "Mittel=average"), 1, "BLK-012")
        self.expect(self.check(body, "--average", "Mittel=X,Y"), 2, "BLK-000")

    def test_a_column_that_no_average_needs_is_a_note(self):
        body = ('{"id":"a","version":"1.0","score":0.7} / {"id":"b","version":"1.1","score":0.8} / '
                '{"id":"c","version":"2.0","score":0.6}')
        r = self.expect(self.check(body, name="t.jsonl"), 0)
        self.assertTrue([n for n in r.file["notes"] if "version was not checked" in n])
        self.expect(self.check(body, "--claim", "version=1.4", name="t.jsonl"), 2, "BLK-000")

    def test_sizes_with_units_and_their_total_are_a_note(self):
        r = self.expect(self.check("layer,size,calls / a,12 MB,3 / b,30 MB,4 / total,42 MB,7"), 0)
        self.assertTrue([n for n in r.file["notes"] if "column size was not checked" in n
                         and "its total was not tested" in n], r.file["notes"])
        r = self.expect(self.check("run,score,Average score / a,70.5,68 pts / b,71.5,69 pts"), 1, "BLK-012")
        self.assertIn("it holds no plain number", r.messages("BLK-012")[0])

    def test_label_other_leaves_a_column_aside(self):
        body = '{"version":"1.0","passed":17} / {"version":"1.1","passed":18}'
        r = self.expect(self.check(body, name="t.jsonl"), 1, "BLK-012")
        self.assertIn('--label "version=other"', r.findings[0]["hint"])
        self.expect(self.check(body, "--label", "version=other", name="t.jsonl"), 0)


class Labels(TempCase):
    def test_a_label_that_sounds_like_an_average_is_one_if_the_numbers_say_so(self):
        for label in ("Average score", "Mean accuracy (%)", "Avg. score", "mean_score", "Average over tasks",
                      "Overall score", "All tasks", "mean of 2", "Mean " + chr(0xB1) + " SD"):
            with self.subTest(ascii(label)):
                body = "Task,A,B / t1,71.0,69.0 / t2,65.0, / t3,80.0,78.0 / t4,56.0,54.0 / " + label
                self.expect(self.check(body + ",68.0,50.25"), 2, "BLK-001")
                r = self.expect(self.check(body + ",61.0,99.5"), 1, "BLK-012")
                self.assertIn(ascii(label)[1:5], ascii(r.findings[0]["subject"]))
                r = self.expect(self.check(body + ",61.0,99.5", "--label", "line 6=data"), 0)
                self.assertEqual((r.file["rows"], r.file["summary_rows"]), (5, 0))

    def test_the_same_in_a_column(self):
        for label in ("Average score", "Overall score", "All tasks", "mAP"):
            with self.subTest(label):
                r = self.check("Model,T1,T2,T3,T4,%s / x,71.0,65.0,80.0,56.0,68.0 / y,69.0,,78.0,54.0,50.25 / "
                               "z,66.0,60.0,71.0,52.0,62.25" % label)
                self.expect(r, 2, "BLK-001")

    def test_a_column_that_only_sounds_like_an_average_is_a_question(self):
        body = "set,docs,Avg. Tokens / a,7674,65.7 / b,10662,20.4 / c,7400,135.8"
        r = self.expect(self.check(body), 1, "BLK-012")
        self.assertEqual(r.findings[0]["subject"], "Avg. Tokens")
        self.expect(self.check(body, "--label", "Avg. Tokens=data"), 0)

    def test_a_geometric_mean_is_no_row_of_data(self):
        body = "bench,v1 / sort,2.00 / join,8.00 / scan, / geomean,4.00"
        self.expect(self.check(body), 1, "BLK-012")
        r = self.expect(self.check(body, "--label", "geomean=other"), 0)
        self.assertEqual((r.file["rows"], r.file["summary_rows"]), (3, 1))
        self.assertEqual(r.series("v1")["mean_left_out"], "5.000000")

    def test_a_label_with_a_bracket(self):
        body = "model,score,ref / a,70.0,1.1 / b,,1.2 / c,68.0,1.3 / Mittelwert (n=2),46.0,1.2"
        self.expect(self.check(body, "--label", "Mittelwert=average"), 2, "BLK-001")
        body = "model,score / a,70.0 / b, / c,68.0 / mean (pooled),46.0"
        self.expect(self.check(body, "--label", "mean=data"), 0)


class Report(TempCase):
    def noted(self, report, *words):
        self.assertTrue([n for n in report.file["notes"] if all(w in n for w in words)],
                        (words, report.file["notes"]))

    def test_gaps_in_a_row_without_an_average_are_told(self):
        path = self.write("Model,A,B,Avg\nx,90.0,80.0,85.0\ny,88.0,,\nz,86.0,76.0,81.0\n")
        out = run_cli(path).out
        self.assertIn("gaps in 1 row", out)
        self.assertNotIn("no gaps", out)
        self.assertIn("Avg is empty for y", out)

    def test_gaps_outside_the_average_are_not_denied(self):
        out = run_cli(self.write(lines(SIZES)), "--average", "Average=MATH..LOGIC").out
        self.assertIn("no gaps in the averaged ones", out)
        self.assertIn("Average is taken over MATH, CODE, QA, LOGIC; not over Params (B)", out)

    def test_digits_that_do_not_tell(self):
        rows = "0.52 0.49 - 0.50 0.51 0.48 0.50 0.49 0.52 0.51 0.50 0.50".split()
        r = self.proven("task,x / " + " / ".join("t%d,%s" % x for x in enumerate(rows)) + " / mean,0.5")
        self.expect(r, 1, "BLK-012")
        self.assertIn("mean of x: the printed digits do not show whether", r.messages("BLK-012")[0])

    def test_a_total_without_a_failure(self):
        r = self.check("instance,s1,s2 / a,12.0,30.1 / b,timeout,55.0 / total,12.0,85.1")
        self.noted(self.expect(r, 0), "total of s1 = 12.0 leaves out", "timeout")

    def test_no_mean_over_groups_that_are_averaged_apart(self):
        r = self.check("seed,method,acc,f1 / 0,A,71.2,1.0 / 1,A,70.8,3.0 / 2,A,71.9,2.0 / mean,A,71.3,2.0 / "
                       "0,B,73.1,4.0 / 1,B,,5.0 / 2,B,72.5,9.0 / mean,B,72.8,6.0")
        self.expect(r, 1, "BLK-003")
        self.assertIsNone(r.series("acc")["mean_left_out"])

    def test_the_hint_stands_once_for_findings_of_a_kind(self):
        out = run_cli(self.write("task,a,b,c\nt1,60.0,50.0,1.1\nt2,,,1.2\nt3,75.0,70.0,1.3\nmean,67.5,60.0,1.2\n")).out
        self.assertEqual((out.count("MEDIUM BLK-003"), out.count("hint:"), out.count("cite:")), (2, 1, 1))


if __name__ == "__main__":
    unittest.main()
