"""The arithmetic: the value of every reading, and which readings fit the printed number."""

from __future__ import annotations

import unittest

from tests.support import TempCase

LEFT, ZERO, SOME = "left out", "counted as 0", "some counted as 0"
NO_ZEROS, COMPLETE = "zeros left out", "complete rows only"
CODES, BOOK = "codes counted as numbers", "as the codebook says"


class Values(TempCase):
    def test_a_gap(self):
        r = self.proven("task,score / a,60.0 / b, / c,75.0 / mean,67.5")
        self.assertEqual(r.readings("score"), {LEFT: ("67.500000", 2), ZERO: ("45.000000", 3)})
        self.assertEqual(r.average("score")["fits"], [LEFT])

    def test_a_zero(self):
        r = self.proven("task,score / a,60.0 / b,0.0 / c,75.0 / mean,45.0")
        self.assertEqual(r.readings("score"), {LEFT: ("45.000000", 3), NO_ZEROS: ("67.500000", 2)})
        self.assertEqual(r.average("score")["fits"], [LEFT])

    def test_neither(self):
        r = self.proven("task,score / a,60.0 / b,75.0 / mean,67.5")
        self.assertEqual(r.readings("score"), {LEFT: ("67.500000", 2)})

    def test_complete_rows(self):
        r = self.check("task,x,y / a,10.0,1.0 / b,20.0, / c,60.0,3.0 / d,50.0,2.0 / mean,40.0,2.0",
                       "--average", "mean=a..d")
        self.assertEqual(r.readings("x"), {LEFT: ("35.000000", 4), COMPLETE: ("40.000000", 3)})
        self.assertEqual(r.average("x")["fits"], [COMPLETE])

    def test_codes(self):
        r = self.proven("site,rain / a,12.4 / b,-999 / c,8.0 / d,10.1 / e,9.9 / mean,10.1")
        self.assertEqual(r.readings("rain"), {LEFT: ("10.100000", 4), CODES: ("-191.720000", 5)})

    def test_every_choice_of_kinds(self):
        r = self.proven("task,score / a,60.0 / b,failed / c,75.0 / d,NA / e,failed / mean,33.8")
        a = r.average("score")
        self.assertEqual(sorted((x["name"], x["value"], x["used"]) for x in a["readings"]), [
            (ZERO, "27.000000", 5), (LEFT, "67.500000", 2),
            (SOME, "33.750000", 4), (SOME, "45.000000", 3)])
        self.assertEqual(a["fits"], [SOME])
        chosen = [x["zeroed"] for x in a["readings"] if x["used"] == 4]
        self.assertEqual(len(chosen), 1)
        self.assertEqual(len(chosen[0]), 1)
        self.assertIn("failed", chosen[0][0])

    def test_codebook(self):
        r = self.proven("task,score / a,60.0 / b,failed / c,75.0 / d,NA / mean,45.0", book={
            "blankcheck": 1, "marks": {"failed": "counts-as-zero", "NA": "does-not-apply"}})
        self.expect(r, 0)
        self.assertEqual(r.readings("score")[BOOK], ("45.000000", 3))
        self.assertIn(BOOK, r.average("score")["fits"])

    def test_total_and_median(self):
        r = self.proven("task,score / a,60.0 / b, / c,75.0 / d,30.0 / total,165.0")
        self.assertEqual(r.average("score")["stat"], "total")
        self.assertEqual(r.readings("score")[LEFT][0], "165.000000")
        r = self.proven("task,score / a,60.0 / b, / c,75.0 / d,30.0 / median,60.0")
        self.assertEqual(r.average("score")["stat"], "median")
        self.assertEqual(r.readings("score"), {LEFT: ("60.000000", 3), ZERO: ("45.000000", 4)})


class Rounding(TempCase):
    """Which readings fit. Where the number is wrong, only an option can say what it covers."""

    def fits(self, cells, printed):
        rows = " / ".join("t%d,%s,%d.5" % (i, c, 50 + 10 * i) for i, c in enumerate(cells))
        other = 50.5 + 5 * (len(cells) - 1)
        body = "task,x,y / %s / mean,%s,%.1f" % (rows, printed, other)
        r = self.check(body)
        if not r.file["averages"]:
            r = self.check(body, "--average", "mean=t0..t%d" % (len(cells) - 1))
        self.assertEqual(r.average("y")["fits"], [LEFT])
        return r.average("x")["fits"]

    def test_fewer_digits_than_the_cells(self):
        self.assertEqual(self.fits(["71.0", "69.0"], "70"), [LEFT])

    def test_both_ways_of_rounding_a_half(self):
        for printed in ("83.9", "84.0"):
            self.assertEqual(self.fits(["83.9", "84.0"], printed), [LEFT])
        self.assertEqual(self.fits(["83.9", "84.0"], "84.1"), [])
        self.assertEqual(self.fits(["83.9", "84.0"], "83.8"), [])

    def test_the_bound_is_half_a_unit_of_the_print_and_of_the_cells(self):
        # The mean is 70.00. The bound is 0.05 + 0.005 with one printed decimal.
        cells = ["69.95", "70.05"]
        self.assertEqual(self.fits(cells, "70.0"), [LEFT])
        self.assertEqual(self.fits(cells, "70.1"), [])
        self.assertEqual(self.fits(cells, "70.01"), [LEFT])
        self.assertEqual(self.fits(cells, "70.02"), [])

    def test_small_whole_numbers_are_exact(self):
        self.assertEqual(self.fits(["1", "2", "2"], "1.7"), [LEFT])
        self.assertEqual(self.fits(["1", "2", "2"], "1.5"), [])
        self.assertEqual(self.fits(["10", "9", "9"], "9.5"), [])

    def test_larger_whole_numbers_may_have_been_rounded(self):
        self.assertEqual(self.fits(["11", "12", "12"], "11.2"), [LEFT])
        self.assertEqual(self.fits(["11", "12", "12"], "11.0"), [])

    def test_cells_with_different_numbers_of_decimals(self):
        # The first cell may stand for anything from 69.5 to 70.5.
        self.assertEqual(self.fits(["70", "71.25"], "70.8"), [LEFT])
        self.assertEqual(self.fits(["70.00", "71.25"], "70.8"), [])

    def test_a_short_cell_does_not_make_the_others_vague(self):
        # A 1 for 1.00 is exact, and 0.9 may be off by 0.05: left out 0.917, as 0 0.688.
        for cells in ("a,0.9 / b,1 / c,0.85", "a,0.90 / b,1.00 / c,0.85"):
            r = self.proven("task,acc / %s / d, / mean,0.55" % cells)
            self.expect(r, 1, "BLK-004")

    def test_the_roundings_under_a_total_cancel_in_part(self):
        values = [20 + (i * 37) % 71 for i in range(39)]
        rows = " / ".join("s%d,%d" % x for x in enumerate(values))
        body = "site,cases / " + rows + " / s39, / total,%d"
        self.expect(self.proven(body % sum(values)), 0)
        r = self.expect(self.proven(body % (sum(values) + 5)), 0)
        self.assertTrue([n for n in r.file["notes"] if "is not exactly the sum" in n])
        self.expect(self.proven(body % (sum(values) + 17)), 1, "BLK-004")

    def test_a_gap_that_counts_as_zero_adds_no_error(self):
        # Two numbers of three: 0.05 + 0.05 * 2 / 3 = 0.083, and 45.0 + 0.1 is outside.
        r = self.proven("task,x,y / a,60.0,1.0 / b,,2.0 / c,75.0,3.0 / mean,45.1,2.0")
        self.assertEqual(r.average("x")["fits"], [])


class Percent(TempCase):
    def test_shares_and_a_claim_in_percent(self):
        body = "run,s / a,0.50 / b,0.75 / c,1.00"
        for claim in ("s=75%", "s=75", "s=0.75", "s=75.0%"):
            with self.subTest(claim):
                r = self.expect(self.proven(body, "--claim", claim), 0)
                self.assertEqual(r.average("s")["fits"], [LEFT])
        for claim in ("s=80%", "s=80", "s=0.80", "s=0.75%"):
            with self.subTest(claim):
                self.assertEqual(self.proven(body, "--claim", claim).average("s")["fits"], [])

    def test_percent_cells_and_a_share(self):
        body = "run,s / a,50.0% / b,75.0% / c,100.0%"
        for claim in ("s=0.75", "s=75%", "s=75.0"):
            with self.subTest(claim):
                self.assertEqual(self.proven(body, "--claim", claim).average("s")["fits"], [LEFT])

    def test_a_share_with_a_gap(self):
        body = "run,s / a,0.50 / b, / c,1.00"
        self.expect(self.proven(body, "--claim", "s=75%"), 1, "BLK-003")
        self.expect(self.proven(body, "--claim", "s=50%"), 2, "BLK-001")

    def test_not_for_totals(self):
        r = self.proven("run,s / a,0.50 / b,0.25 / c,1.00", "--claim", "total:s=175")
        self.assertEqual(r.average("s")["fits"], [])


class Claims(TempCase):
    BODY = "task,score / a,60.0 / b, / c,75.0 / d,30.0"

    def test_each_statistic(self):
        for claim, code, rules in (
            ("score=55.0", 1, ["BLK-003"]), ("mean:score=55.0", 1, ["BLK-003"]),
            ("score=41.2", 2, ["BLK-001"]), ("median:score=60.0", 1, ["BLK-003"]),
            ("median:score=45.0", 2, ["BLK-001"]), ("total:score=165.0", 0, []),
            ("total:score=200.0", 1, ["BLK-004"]), ("score=50.0", 1, ["BLK-004"]),
        ):
            with self.subTest(claim):
                self.expect(self.proven(self.BODY, "--claim", claim), code, *rules)

    def test_a_wrong_number_without_any_gap(self):
        body = "model,score / a,70.1 / b,75.2 / c,68.0"
        self.expect(self.proven(body, "--claim", "score=71.1"), 0)
        r = self.expect(self.proven(body, "--claim", "score=99"), 1, "BLK-004")
        self.assertEqual(r.messages("BLK-004"),
                         ["the claimed mean of score = 99 is not the mean of the cells shown (71.1)."])
        self.expect(self.proven(body, "--claim", "total:score=75"), 1, "BLK-004")

    def test_a_count_is_judged_without_an_average(self):
        for count, code, rules in (("3", 0, []), ("4", 1, ["BLK-005"]), ("12", 1, ["BLK-004"])):
            with self.subTest(count):
                self.expect(self.proven(self.BODY, "--claim", "count:score=" + count), code, *rules)
        r = self.proven(self.BODY, "--claim", "score=55.0", "--claim", "count:score=12")
        self.expect(r, 1, "BLK-003")
        self.assertIn("and the count given with it is 12", r.messages("BLK-003")[0])

    def test_a_rate_over_true_and_false(self):
        body = '{"ok": true} / {"ok": true} / {"ok": false} / {"ok": null}'
        self.expect(self.check(body, "--claim", "rate:ok=66.7%", name="t.jsonl"), 1, "BLK-003")
        self.expect(self.check(body, "--claim", "rate:ok=50%", name="t.jsonl"), 2, "BLK-001")
        self.expect(self.check(body, "--claim", "rate:ok=66.7%", "--claim", "count:ok=3", name="t.jsonl"), 0)
        self.expect(self.check(body, "--claim", "ok=66.7%", name="t.jsonl"), 2, "BLK-000")

    def test_names_with_colons_and_equal_signs(self):
        for name in ("a:b", "x=y", "rate score", "rates:x", "Rate:z"):
            with self.subTest(name):
                r = self.proven("task,%s / a,60.0 / b, / c,75.0" % name, "--claim", name + "=67.5")
                self.expect(r, 1, "BLK-003")

    def test_a_filter_and_a_claim(self):
        body = "model,task,score / x,a,60.0 / x,b, / x,c,75.0 / y,a,10.0 / y,b,20.0"
        self.expect(self.proven(body, "--where", "model=x", "--claim", "score=67.5"), 1, "BLK-003")
        self.expect(self.proven(body, "--where", "model=y", "--claim", "score=15.0"), 0)
        self.expect(self.proven(body, "--where", "model=x", "--where", "task=a", "--claim", "score=60.0"), 0)
        self.refuse(self.write("model,score\nx,60.0\ny,70.0\n"), "--where", "model=X")


if __name__ == "__main__":
    unittest.main()
