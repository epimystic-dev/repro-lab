"""Which rows and columns are summaries, which are data, and what an average covers."""

from __future__ import annotations

import random
import unittest

from tests.support import TempCase, lines

from blankcheck.words import like_number, stat_of


class Words(TempCase):
    def test_labels(self):
        for label, stat in (
            ("mean", "mean"), ("Mean", "mean"), (" AVG. ", "mean"), ("Average", "mean"),
            ("macro avg", "mean"), ("Overall mean", "mean"), ("arithmetic mean", "mean"),
            ("mean (n=7)", "mean"), ("unweighted average", "mean"), ("median", "median"),
            ("Total", "total"), ("Grand total", "total"), ("sum", "total"), ("sub-total", "total"),
            ("subtotal", "total"), ("totals", "total"), ("n", "count"), ("N", "count"),
            ("count", "count"), ("nobs", "count"), ("obs", "count"), ("std", "other"),
            ("SD", "other"), ("weighted avg", "mean"), ("Weighted mean", "mean"), ("p95", "other"),
            ("micro avg", "mean"), ("95% CI", "other"), ("rank", "other"), ("overall", "mean"),
            ("All", "mean"), ("", ""), ("t01", ""), ("meaning", ""), ("Average over tasks", "mean"),
            ("mean_score", "mean"), ("Avg. Rank", "mean"), ("Total time (s)", "total"), ("all_data_v2", ""),
            ("geomean", "mean"), ("50%", "other"), ("# tasks", "count"),
        ):
            with self.subTest(label):
                self.assertEqual(stat_of(label), stat)

    def test_in_a_column_of_sentences_only_a_whole_label_counts(self):
        text = "What is the average speed of the two trains when they meet?"
        r = self.check(" / ".join("""{"q": "%s", "s": %d.5}""" % (text, i) for i in range(4)), name="t.jsonl")
        self.expect(r, 0)
        body = "task,x,y / %s one,1.0,60.0 / %s two,3.0, / %s three,2.0,80.0 / Average score,2.0,46.7"
        self.expect(self.check(body % ((text[:-1],) * 3)), 2, "BLK-001")

    def test_text_that_starts_like_a_number(self):
        for text in ("1 000", "12 ms", "3/5", "$5", "-4x", "~12", "14b", chr(0x0663), chr(0x20AC) + "7"):
            with self.subTest(ascii(text)):
                self.assertTrue(like_number(text))
        for text in ("", "-", "abc", "x1", "n/a", "..", "#div/0!", "v2"):
            with self.subTest(text):
                self.assertFalse(like_number(text))


class Roles(TempCase):
    def shape(self, report, rows, summaries):
        self.assertEqual((report.file["rows"], report.file["summary_rows"]), (rows, summaries),
                         report.file["notes"])

    def noted(self, report, *words):
        for note in report.file["notes"]:
            if all(w in note for w in words):
                return
        self.fail("no note with %r in %r" % (words, report.file["notes"]))


class SummaryRows(Roles):
    def asks(self, body, *args, **more):
        """An open table: the option must be one that the question offers."""
        r = self.expect(self.check(body, **more), 1, "BLK-012")
        for name, text in zip(args[::2], args[1::2]):
            self.assertIn('%s "%s"' % (name, text), " ".join(f["hint"] for f in r.findings))
        return self.check(body, *args, **more)

    def test_methods_that_are_named_mean_max_and_sum(self):
        # (60.1 + 71.2 + 69.0 + 65.5) / 4 = 66.45: the average shows that they are data.
        body = "pooling,score / first,60.1 / mean,71.2 / max,69.0 / sum,65.5 / average,66.45"
        r = self.expect(self.check(body), 0)
        self.shape(r, 4, 1)
        self.assertEqual(r.average("score")["fits"], ["left out"])
        self.noted(r, "read as data", "line 3 (mean)", "line 5 (sum)")

    def ratings(self):
        rng = random.Random(7)
        body, values = [], []
        for i in range(300):
            v = rng.randrange(1001, 9999)
            values.append(v)
            body.append("m%d,%s,%d.%02d" % (i, ("good", "average", "poor")[i % 3], v // 100, v % 100))
        mean = round(sum(values) / 300)
        return " / ".join(["id,rating,score"] + body), "%d.%02d" % (mean // 100, mean % 100)

    def test_a_rating_that_is_called_average(self):
        body, mean = self.ratings()
        self.shape(self.expect(self.asks(body, "--label", "average=data"), 0), 300, 0)
        self.shape(self.expect(self.check(body + " / ,mean," + mean), 0), 300, 1)

    def test_n_can_mean_no(self):
        body = "patient,smoker,score / p1,Y,1.5 / p2,N,2.5 / p3,N,3.5 / p4,%s,4.5%s"
        self.shape(self.expect(self.check(body % ("Y", "")), 0), 4, 0)
        self.shape(self.expect(self.check(body % ("N", " / mean,,3.0")), 0), 4, 1)

    def test_a_name_beside_the_average_that_is_also_a_statistic(self):
        # Nitrogen: (1.008 + 12.011 + 14.007 + 15.999) / 4 = 10.75625. South Dakota: 8.0 / 3 = 2.67.
        for body, rows in (("element,weight / H,1.008 / C,12.011 / N,14.007 / O,15.999 / mean,10.756", 4),
                           ("state,rate / NC,1.5 / SD,4.0 / TX,2.5 / mean,2.67", 3),
                           ("state,rate / NC,1.5 / TX,2.5 / SD,4.0 / mean,2.67", 3)):
            with self.subTest(body):
                self.shape(self.expect(self.check(body), 0), rows, 1)

    def test_mean_sd_and_n(self):
        r = self.check("task,score / a,60.0 / b,70.0 / c,80.0 / mean,70.0 / SD,10.0 / n,3")
        self.shape(self.expect(r, 0), 3, 3)
        r = self.check("task,x,score / a,1.0,60.0 / b,3.0, / c,2.0,80.0 / mean,2.0,70.0 / SD,1.0,14.1 / n,3,2")
        self.shape(self.expect(r, 0), 3, 3)

    def test_one_wrong_mean_among_good_ones_is_asked_about(self):
        body = ("task,seed,score / qa,1,71.0 / qa,2,69.0 / qa,mean,70.0 / nli,1,61.0 / nli,2,63.0 / "
                "nli,mean,62.0 / code,1,51.0 / code,2,53.0 / code,mean,58.0")
        r = self.expect(self.check(body), 1, "BLK-012")
        self.shape(r, 6, 3)
        self.assertEqual([f["line"] for f in r.findings], [10])
        # "mean=other" would silence the two that are known as well.
        self.assertIn('--label "line 10=other"', r.findings[0]["hint"])

    def test_a_group_mean_covers_its_group(self):
        body = ("task,seed,x,score / qa,1,1.0,71.0 / qa,2,3.0, / qa,3,2.0,69.0 / qa,mean,2.0,70.0 / "
                "nli,1,4.0,61.0 / nli,2,6.0,63.0 / nli,mean,5.0,62.0")
        r = self.expect(self.check(body), 1, "BLK-003")
        self.assertEqual(r.findings[0]["line"], 5)
        self.assertIn("uses 2 of 3 rows", r.messages("BLK-003")[0])

    def test_groups_that_lie_apart(self):
        body = ("task,seed,x,score / qa,1,1.0,71.0 / nli,1,4.0,61.0 / qa,2,3.0, / nli,2,6.0,63.0 / "
                "qa,mean,2.0,71.0 / nli,mean,5.0,62.0")
        r = self.expect(self.check(body), 1, "BLK-003")
        self.assertEqual({a["scope"] for a in r.file["averages"]}, {"the rows with the same task"})

    def test_a_metric_that_is_called_mean(self):
        body = ("model,metric,value / m1,accuracy,81.5 / m1,recall,70.5 / m1,mean,12.5 / "
                "m2,accuracy,83.5 / m2,recall,72.5 / m2,mean,13.5")
        self.shape(self.expect(self.asks(body, "--label", "mean=data"), 0), 6, 0)

    def test_a_mean_of_means(self):
        # (70 + 63) / 2 = 66.5, while the mean of the five seeds is 65.8.
        body = ("task,seed,score / qa,1,71.0 / qa,2,69.0 / qa,mean,70.0 / nli,1,61.0 / nli,2,63.0 / "
                "nli,3,65.0 / nli,mean,63.0 / all,mean,66.5")
        self.shape(self.expect(self.asks(body, "--average", "line 9=line 4,line 8"), 0), 5, 3)

    def test_a_mean_on_top(self):
        self.shape(self.expect(self.check("task,score / mean,70.0 / a,60.0 / b,80.0"), 0), 2, 1)
        r = self.check("task,x,score / mean,2.0,70.0 / a,1.0,60.0 / b,3.0, / c,2.0,80.0")
        self.assertEqual(self.expect(r, 1, "BLK-003").findings[0]["line"], 2)

    def test_blocks_between_blank_lines(self):
        r = self.check("task,x,score / a,1.0,60.0 / b,3.0,80.0 / mean,2.0,70.0\n / c,4.0,10.0 / d,6.0, / "
                       "e,5.0,20.0 / mean,5.0,15.0")
        self.shape(self.expect(r, 1, "BLK-003"), 5, 2)
        self.assertEqual(r.findings[0]["line"], 9)
        self.assertIn("uses 2 of 3 rows", r.messages("BLK-003")[0])

    def test_two_sets_that_give_the_same_numbers(self):
        # Both blocks have the mean 70.0 in x; only one of them has a gap in y.
        body = ("task,x,y / a,60.0,1.0 / b,80.0, / mean,70.0,1.0 / c,65.0,4.0 / d,75.0,6.0 / mean,70.0,5.0")
        r = self.expect(self.check(body), 1, "BLK-012")
        self.assertIn("2 sets of rows give its numbers", r.messages("BLK-012")[0])
        self.expect(self.check(body, "--average", "line 4=a,b", "--average", "line 7=c,d"), 1, "BLK-003")
        # Without any gap nothing depends on the choice.
        self.expect(self.check(body.replace("80.0,", "80.0,1.0")), 0)

    def test_overall_and_all_can_be_a_mean_or_a_total(self):
        for label in ("Overall", "All", "All tasks"):
            with self.subTest(label):
                self.expect(self.check("task,x,score / a,1.0,60.0 / b,3.0, / c,2.0,80.0 / " + label
                                       + ",2.0,46.7"), 2, "BLK-001")
                self.expect(self.check("task,x,rate / a,10,60.0% / b,30,- / c,20,80.0% / " + label
                                       + ",60,75.0%"), 0)
                self.expect(self.check("task,x,score / a,1.0,60.0 / b,3.0,70.0 / c,2.0,80.0 / " + label
                                       + ",9.0,73.3"), 1, "BLK-012")

    def test_a_task_that_is_called_overall(self):
        body = ("suite,task,A,B / x,vocab,70.0,60.0 / x,grammar,75.0,64.0 / x,overall,80.0,62.0 / "
                "x,mean,75.0,62.0 / y,vocab,50.0,40.0 / y,grammar,40.0,48.0 / y,overall,60.0,- / "
                "y,mean,50.0,29.3")
        r = self.expect(self.check(body), 2, "BLK-001")
        self.assertEqual((r.findings[0]["line"], r.findings[0]["subject"]), (9, "mean / B"))
        self.shape(r, 6, 2)

    def test_an_average_without_a_summary_word(self):
        body = "task,x,y,score / a,1.1,60.0,7.5 / b,4.5,75.0, / c,3.3,82.5,9.5 / d,5.1,70.5,8.0 / %s,3.5,72.0,6.25"
        r = self.expect(self.check(body % "Mittelwert"), 2, "BLK-001")
        self.shape(r, 4, 1)
        self.noted(r, "line 6 (Mittelwert)", "read as an average")
        # Ratings from 1 to 5: many a row lies in the middle by chance.
        rows = " / ".join("p%d,%d,%d,%d" % (i, 1 + i % 5, 1 + (i * 2) % 5, 1 + (i * 3) % 5) for i in range(40))
        self.shape(self.expect(self.check("id,q1,q2,q3 / " + rows), 0), 40, 0)

    def test_labels_given_by_the_user(self):
        body = "task,x,score / a,1.0,60.0 / b,3.0, / c,2.0,75.0 / Mittelwert,2.0,45.0"
        self.shape(self.expect(self.check(body), 0), 4, 0)
        self.expect(self.check(body, "--label", "Mittelwert=average"), 2, "BLK-001")
        self.expect(self.check(body, "--label", "mittelwert=average"), 2, "BLK-001")
        self.expect(self.check(body, "--average", "Mittelwert=a..c"), 2, "BLK-001")
        body = "task,score / a,60.0 / b, / c,75.0 / mean,45.0"
        self.shape(self.expect(self.asks(body, "--label", "mean=data"), 0), 4, 0)
        self.expect(self.asks(body, "--label", "mean=other"), 0)
        self.expect(self.asks(body, "--average", "mean=a..c"), 2, "BLK-001")

    def test_a_column_of_labels_that_are_numbers(self):
        rows = " / ".join("%d,0.%d0,0.%d0,%d" % (i, 1 + i % 8, 2 + i % 7, i + 11) for i in range(10))
        # precision 3.90 / 10, recall 4.40 / 10, support 155 in all.
        r = self.expect(self.check(",precision,recall,support / " + rows + " / accuracy,,0.45,155 / "
                                   "macro avg,0.39,0.44,155"), 0)
        self.shape(r, 10, 2)
        self.assertEqual(r.file["number_columns"], ["precision", "recall", "support"])
        self.assertEqual(r.file["notes"], ["macro avg of support = 155 is the total of its cells, not their mean"])

    def test_percentiles_beside_a_mean_are_not_data(self):
        r = self.check("stat,score / a,60.0 / b,70.0 / c,80.0 / mean,70.0 / 50%,70.0 / max,80.0")
        self.shape(self.expect(r, 0), 3, 3)

    def test_accuracy_belongs_to_a_classification_report_only(self):
        r = self.check("metric,value / accuracy,0.81 / recall,0.72 / precision,0.93")
        self.shape(self.expect(r, 0), 3, 0)

    def test_where_drops_summary_rows_too(self):
        r = self.check("task,kind,score / a,x,60.0 / b,x, / c,y,75.0 / mean,,67.5", "--where", "kind=x")
        self.shape(self.expect(r, 0), 2, 0)


class SummaryColumns(Roles):
    def test_a_mean_over_runs_that_are_not_shown(self):
        for body in ("run,lr,mean / a,0.1,71.2 / b,0.2,69.3 / c,0.3,70.4",
                     "run,avg_score,max_score / a,71.2,75.0 / b,,80.0 / c,69.3,72.1"):
            with self.subTest(body):
                r = self.expect(self.check(body), 1, "BLK-012")
                self.expect(self.check(body, "--label", r.findings[0]["subject"] + "=data"), 0)

    def test_a_score_that_is_an_average(self):
        r = self.check("run,s1,s2,avg_score / a,70.0,72.0,71.0 / b,60.0,,60.0 / c,50.0,54.0,52.0")
        self.expect(r, 1, "BLK-003")
        self.assertIn("uses 1 of 2 columns", r.messages("BLK-003")[0])

    def test_columns_whose_names_are_numbers(self):
        r = self.expect(self.check("task,0,25,50 / a,1.5,2.5,3.5 / b,1.2,2.2,3.2", "--header-line", "1"), 0)
        self.assertEqual(r.file["averages"], [])

    def test_countries_whose_codes_are_words(self):
        # 7.0 / 3 = 2.33 and 12.0 / 3 = 4.00 only with the column SE.
        r = self.check("item,NO,SE,DK,Average / a,1.0,2.5,3.5,2.33 / b,2.0,6.0,4.0,4.00 / c,3.0,,5.0,4.00")
        self.expect(r, 1, "BLK-003")
        self.assertIn("uses 2 of 3 columns", r.messages("BLK-003")[0])
        self.expect(self.check("item,NO,SE,DK / a,1.0,2.5,3.5 / b,2.0,6.0,4.0"), 0)

    def test_rank_and_size_before_the_scores(self):
        body = ("rank,model,size,A,B,Average / 1,x,7.0,60.0,80.0,70.0 / 2,y,13.0,50.0,70.0,60.0 / "
                "3,z,70.0,40.0,,40.0")
        self.assertIn('--average "Average=A,B"', self.expect(self.check(body), 1, "BLK-012").findings[0]["hint"])
        r = self.expect(self.check(body, "--average", "Average=A,B"), 1, "BLK-003")
        self.assertIn("Average of z = 40.0 uses 1 of 2 columns", r.messages("BLK-003")[0])

    def test_an_average_before_the_scores(self):
        body = "model,Average,A,B / x,70.0,60.0,80.0 / y,60.0,50.0,70.0 / z,20.0,40.0,"
        self.assertIn('--average "Average=A,B"', self.expect(self.check(body), 1, "BLK-012").findings[0]["hint"])
        self.expect(self.check(body, "--average", "Average=A,B"), 2, "BLK-001")

    def test_a_total_column(self):
        r = self.check("region,q1x,q2x,Total / north,10,20,30 / south,30,40,70 / east,5,,25")
        self.expect(r, 1, "BLK-004")
        self.assertIn("Total of east = 25", r.messages("BLK-004")[0])


class Options(Roles):
    """--average and --label: what the user states wins, and an option without effect is an error."""

    BODY = "task,x,score,note / a,1.0,60.0,p / b,3.0,,q / c,2.0,75.0,p / mean,2.0,45.0,"

    def test_the_forms(self):
        body = "model,size,A,B,C,Average / x,7.0,60.0,80.0,70.0,70.0 / y,9.0,50.0,-,70.0,40.0"
        for cells in ("A..C", "A,B,C", "column 3..column 5", " a .. c ", "C,A,B"):
            for name in ("Average", "average", "column 6"):
                with self.subTest((name, cells)):
                    self.expect(self.check(body, "--average", "%s=%s" % (name, cells)), 2, "BLK-001")
        body = "task,score / a,60.0 / b, / c,75.0 / mean (n=2),45.0"
        self.expect(self.check(body, "--average", "mean (n=2)=a..c"), 2, "BLK-001")
        self.expect(self.check(body, "--average", "line 5=line 2..line 4"), 2, "BLK-001")

    def test_what_is_stated_wins(self):
        self.expect(self.check(self.BODY, "--average", "mean=a,b"), 1, "BLK-004")
        r = self.check("task,x / a,1.0 / b,3.0 / c,4.0 / mean,5.0", "--average", "mean=a..c")
        self.expect(r, 1, "BLK-004")
        self.assertIn("mean of x = 5.0 is not the mean of the cells shown (2.7)", r.messages("BLK-004")[0])

    def test_a_name_that_stands_in_every_group(self):
        body = "g,task,score / u,a,60.0 / u,b, / u,mean,30.0 / v,a,50.0 / v,b, / v,mean,25.0"
        r = self.expect(self.check(body, "--average", "mean=a,b"), 2, "BLK-001")
        self.assertEqual([f["line"] for f in r.findings], [4, 7])

    def test_an_option_without_effect_is_an_error(self):
        path = self.write(lines(self.BODY))
        for option, text in (("--average", "meen=a..c"), ("--average", "mean=a..c"), ("--label", "meen=data"),
                             ("--label", "mean=average"), ("--label", "a=data"), ("--label", "note=other"),
                             ("--label", "x=data")):
            with self.subTest((option, text)):
                r = self.usage_error(path, option, text)
                self.assertIn(text.split("=")[0], r.err)
                self.assertRegex(r.err, "has this name|changes nothing")

    def test_a_line_that_is_not_there_is_an_error(self):
        path = self.write(lines(self.BODY))
        for text in ("mean=a..z", "mean=a,z", "mean=c..a", "mean=line 77,a"):
            with self.subTest(text):
                self.refuse(path, "--average", text)
        self.refuse(path, "--average", "mean=a,b", "--average", "line 5=a,c")

    def test_a_line_without_plain_numbers_can_be_set_aside(self):
        body = "dataset,A,B,Ours / d1,71.2,70.1,75.0 / d2,65.4,66.0,70.0 / Average,68.3,68.1,72.5 / %s"
        for row in ("W-T-L,2-0-0,2-0-0,-", "W/T/L,2 - 0 - 0,ref,-", "Size,7B,13B,-", "Time,12h,3h,4h"):
            with self.subTest(row):
                r = self.expect(self.check(body % row), 0)
                self.noted(r, row.split(",")[0])
                r = self.expect(self.check(body % row, "--label", row.split(",")[0] + "=other"), 0)
                self.assertEqual(r.file["notes"], [])

    def test_a_row_that_was_set_aside_can_be_data(self):
        body = "task,A,B / t1,71.2,70.1 / t2,65.4,66.0 / t3,odd,strange / mean,68.3,68.1"
        self.noted(self.expect(self.check(body), 0), "line 4 (t3)", "left aside")
        self.expect(self.check(body, "--label", "t3=data"), 1, "BLK-012")
        self.expect(self.check(body, "--label", "t3=data", "--average", "mean=t1..t3"), 1, "BLK-003")


class OrdinaryColumns(Roles):
    def test_sizes_such_as_14b_are_labels(self):
        body = "model,size,score / a,7,71.2 / b,14b,70.0 / c,30,69.0"
        r = self.expect(self.check(body), 0)
        self.noted(r, "size")
        self.expect(self.check(body, "--claim", "size=17"), 2, "BLK-000")

    def test_units_in_every_cell_stay_text(self):
        r = self.expect(self.check("run,time,score / a,12 ms,71.2 / b,14 ms,70.0 / c,9 ms,69.0"), 0)
        self.noted(r, "time")

    def test_a_spread_or_share_in_brackets_is_ignored(self):
        r = self.check("model,A,B,C,Average / x,71.2 (0.3),65.4 (0.5),80.3 (0.2),72.3 / "
                       "y,69.0 (0.4),-,79.0 (0.1),74.0 / z,70.0 (0.2),-,80.0 (0.3),50.0")
        self.expect(r, 2, "BLK-001", "BLK-003", "BLK-006")
        self.assertIn("Average of y = 74.0 uses 2 of 3 columns", r.messages("BLK-003")[0])
        self.assertIn("Average of z = 50.0", r.messages("BLK-001")[0])

    def test_a_baseline_table_of_a_study_is_read(self):
        r = self.check("characteristic,placebo,drug / Age,54.2 (10.1),55.0 (9.8) / Female,60 (50.0%),58 (48.3%) / "
                       "Weight,71.0 [64.0-80.5],70.5 [63.0-79.0]")
        self.expect(r, 0)
        self.assertEqual(r.file["number_columns"], ["placebo", "drug"])

    def test_text_that_starts_like_numbers_is_not_passed_over_in_silence(self):
        r = self.expect(self.check("run,solved,score / a,12/20,71.2 / b,-,70.0 / c,9/20,69.0"), 0)
        self.noted(r, "solved", "12/20")
        r = self.expect(self.check("run,day,score / a,2026-01-02,71.2 / b,2026-01-03,70.0"), 0)
        self.assertFalse([n for n in r.file["notes"] if "day" in n])

    def test_whole_numbers_in_quotes_are_labels(self):
        r = self.expect(self.check('{"id": "1", "s": 71.3} / {"id": "2", "s": 70.1}', name="t.jsonl"), 0)
        self.noted(r, "id")

    def test_a_status_that_explains_the_gaps(self):
        r = self.check("id,x,score,status / a,1,0.8,ok / b,3,,timeout / c,2,0.6,ok / mean,2,0.7,")
        self.expect(r, 1, "BLK-003")
        self.assertIn('1 "timeout" (blank)', r.messages("BLK-003")[0])

    def test_a_status_that_does_not(self):
        r = self.check("id,x,score,status / a,1,0.8,ok / b,3,,ok / c,2,0.6,failed / mean,2,0.7,")
        self.expect(r, 1, "BLK-003")
        self.assertIn("(1 blank)", r.messages("BLK-003")[0])

    def test_every_usual_mark_is_known(self):
        # Three marks beside two numbers: an unknown word would make this a text column.
        marks = ("#div/0!", "#n/a", "#name?", "#null!", "#num!", "#ref!", "#value!", "-", "--", "---",
                 "-inf", "-infinity", ".", "..", "...", "?", "crashed", "diverged", "dnf", "error", "fail",
                 "failed", "inf", "infinity", "missing", "n.a.", "n.d.", "n/a", "na", "nan", "nd", "nil",
                 "none", "null", "oom", "timed out", "timeout", "x", chr(0x2013), chr(0x2014), chr(0x2026),
                 "NA", "N/A", "NaN", "None", "skipped", "TBD", "not run", "no data")
        for mark in marks:
            with self.subTest(ascii(mark)):
                r = self.expect(self.check("task,score / a,60.0 / b,%s / c,%s / d,75.0 / e,%s"
                                           % (mark, mark, mark)), 0)
                self.assertEqual((r.series("score")["numbers"], r.series("score")["cells"]), (2, 5))

    def test_an_unknown_word_is_a_gap_among_numbers_and_never_a_pass(self):
        r = self.proven("task,score / a,60.0 / b,zork / c,75.0 / mean,67.5")
        self.expect(r, 1, "BLK-003")
        self.assertIn('1 "zork"', r.messages("BLK-003")[0])
        self.expect(self.check("task,score / a,60.0 / b,zork / c,zork"), 1, "BLK-012")

    def test_marks_are_kept_apart_exactly(self):
        r = self.check("task,score / a,60.0 / b,NA / c,75.0 / d,na / e,70.0")
        self.expect(r, 1, "BLK-009")
        r = self.check("task,score / a,60.0 / b,NA / c,75.0 / d,N%s / e,70.0" % chr(0x0410))
        self.expect(r, 1, "BLK-009")


if __name__ == "__main__":
    unittest.main()
