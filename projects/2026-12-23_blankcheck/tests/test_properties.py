"""Random tables with a fixed seed, judged against a computation that shares no code with the tool."""

from __future__ import annotations

import os
import random
import re
import unittest
from fractions import Fraction as F

from tests.support import EXAMPLES, Report, TempCase, run_cli

LEFT, ZERO, SOME = "left out", "counted as 0", "some counted as 0"
NO_ZEROS, COMPLETE = "zeros left out", "complete rows only"

# A longer search: BLANKCHECK_TEST_ROUNDS=10 python -m unittest tests.test_properties
ROUNDS = max(1, int(os.environ.get("BLANKCHECK_TEST_ROUNDS", "1")))


def written(value, decimals, up):
    """value with so many decimals; a half goes up or down as told."""
    scaled = value * 10 ** decimals
    n = scaled.numerator // scaled.denominator
    rest = scaled - n
    if rest > F(1, 2) or (rest == F(1, 2) and up):
        n += 1
    sign, digits = ("-" if n < 0 else ""), str(abs(n)).rjust(decimals + 1, "0")
    return sign + (digits[:-decimals] + "." + digits[-decimals:] if decimals else digits)


class TrueWayIsNeverRuledOut(TempCase):
    WANTED = {ZERO: "BLK-001", SOME: "BLK-001", NO_ZEROS: "BLK-002", COMPLETE: "BLK-003"}

    def table(self, rng, way):
        """Rows of (x, y), each a Fraction or a mark, so that the wanted way is a way of its own."""
        while True:
            cells = []
            for _ in range(rng.randint(4, 12)):
                u = rng.random()
                x = (rng.choice(("NA", "failed") if way == SOME else ("NA",)) if u < 0.25
                     else F(0) if u < 0.4 else F(rng.randint(50000, 950000), 10000))
                y = "NA" if rng.random() < 0.2 else F(rng.randint(10000, 90000), 10000)
                cells.append((x, y))
            xs = [x for x, _ in cells]
            numbers = [x for x in xs if isinstance(x, F)]
            whole = [x for x, y in cells if isinstance(x, F) and isinstance(y, F)]
            kinds = {x for x in xs if not isinstance(x, F)}
            others = [x for x in numbers if x]
            if len(others) < 3 or sum(isinstance(y, F) for _, y in cells) < 2:
                continue
            if way == LEFT:
                return cells, numbers
            if way == ZERO and kinds:
                return cells, numbers + [F(0)] * (len(xs) - len(numbers))
            if way == SOME and len(kinds) == 2:
                return cells, numbers + [F(0)] * xs.count("failed")
            if way == NO_ZEROS and len(others) < len(numbers):
                return cells, others
            if way == COMPLETE and 2 <= len(whole) < len(numbers):
                return cells, whole

    def test_random_averages(self):
        rng = random.Random(20261)
        alone = 0
        for turn in range(300 * ROUNDS):
            way = rng.choice((LEFT, ZERO, SOME, NO_ZEROS, COMPLETE))
            cells, values = self.table(rng, way)
            places, printed_places = rng.randint(1, 2), rng.randint(0, 2)
            up = rng.random() < 0.5
            body = ["task,x,y,ref"]
            for i, (x, y) in enumerate(cells):
                body.append("t%02d,%s,%s,1.5" % (i, *(v if isinstance(v, str) else written(v, places, up)
                                                  for v in (x, y))))
            body.append("mean,%s,,1.5" % written(sum(values) / len(values), printed_places, up))
            text = " / ".join(body)
            r = self.check(text, "--disable", "BLK-008", "--disable", "BLK-009")
            fits = r.average("x")["fits"]
            told = "turn %d, %s: %s: %r" % (turn, way, text, fits)
            self.assertIn(way, fits, told)
            if len(fits) == 1:
                alone += 1
                gaps = any(isinstance(x, str) for x, _ in cells)
                want = {self.WANTED[way]} if way in self.WANTED else {"BLK-003"} if gaps else set()
                self.assertEqual(r.rules, want, told)
            elif set(fits) <= {ZERO, SOME}:
                self.assertEqual(r.rules, {"BLK-001"}, told)
            elif set(fits) == {NO_ZEROS, COMPLETE}:
                # If both average the same numbers, the printed 0 is left out either way.
                used = {r.readings("x")[name][1] for name in fits}
                self.assertEqual(r.rules, {"BLK-002" if len(used) == 1 else "BLK-004"}, told)
            else:
                self.assertFalse(r.rules & {"BLK-001", "BLK-002"}, told)
        self.assertGreater(alone, 180 * ROUNDS)      # the test is about something


class OrderOfTwoAverages(TempCase):
    """BLK-006 against a direct computation, with averages in a row and in a column."""

    def board(self, rng):
        lines, places = rng.randint(3, 5), rng.randint(4, 8)
        level = [rng.randint(400, 600) for _ in range(places)]
        out = []
        for _ in range(lines):
            while True:
                row = [None if rng.random() < 0.3 else F(level[k] + rng.randint(-40, 40), 10)
                       for k in range(places)]
                if sum(v is not None for v in row) >= 2:
                    break
            out.append(row)
        return out

    def pairs(self, board, printed):
        n = 0
        for i, a in enumerate(board):
            for j, b in enumerate(board):
                if not F(printed[i]) > F(printed[j]):
                    continue
                both = [k for k in range(len(a)) if a[k] is not None and b[k] is not None]
                if len(both) < 2 or [v is None for v in a] == [v is None for v in b]:
                    continue
                gain = sum(b[k] - a[k] for k in both) / len(both)
                n += gain > F(1, 10)
        return n

    def told(self, report):
        messages = report.messages("BLK-006")
        self.assertLessEqual(len(messages), 1)
        if not messages:
            return 0
        more = re.search(r"and ([0-9]+) more pair", messages[0])
        return messages[0].count(" has the larger mean ") + (int(more.group(1)) if more else 0)

    def test_random_boards(self):
        rng = random.Random(20262)
        hits = 0
        for turn in range(80 * ROUNDS):
            board = self.board(rng)
            printed = [written(sum(v for v in row if v is not None) / sum(v is not None for v in row), 1, True)
                       for row in board]
            text = [["-" if v is None else written(v, 1, True) for v in row] for row in board]
            want = self.pairs(board, printed)
            hits += want > 0
            wide = ["model," + ",".join("T%d" % k for k in range(len(board[0]))) + ",Average"]
            wide += ["m%d,%s,%s" % (i, ",".join(row), printed[i]) for i, row in enumerate(text)]
            wide += ["ref" + ",1.0" * (len(board[0]) + 1)]
            tall = ["task," + ",".join("m%d" % i for i in range(len(board))) + ",ref"]
            tall += ["t%d,%s,1.0" % (k, ",".join(row[k] for row in text)) for k in range(len(board[0]))]
            tall += ["mean," + ",".join(printed) + ",1.0"]
            for name, body in (("column", wide), ("row", tall)):
                r = self.check(" / ".join(body))
                self.assertEqual(self.told(r), want, "turn %d, %s: %s" % (turn, name, " / ".join(body)))
        self.assertGreater(hits, 10 * ROUNDS)
        self.assertLess(hits, 76 * ROUNDS)


class PlacedOrAsked(TempCase):
    """Averages of two groups of columns: a wrong way is found or asked about, never healthy, and a
    way that was not used is never blamed."""

    def test_random_groups(self):
        rng = random.Random(20265)
        found = 0
        for turn in range(150 * ROUNDS):
            way, rows, wrong = rng.choice((LEFT, ZERO, NO_ZEROS)), [], False
            sizes = rng.randint(2, 4), rng.randint(2, 4)
            for i in range(rng.randint(3, 7)):
                line = ["m%d" % i]
                for size in sizes:
                    cells = [None if rng.random() < 0.15 else F(rng.randint(200, 800), 10) for _ in range(size)]
                    shown = [v for v in cells if v is not None]
                    used = shown + [F(0)] * (size - len(shown)) if way == ZERO else shown
                    mark = "0.0" if way == NO_ZEROS else "-"
                    line += [mark if v is None else written(v, 1, True) for v in cells]
                    line.append(written(sum(used) / len(used), 1, True) if used else "")
                    wrong |= way != LEFT and 0 < len(shown) < size
                rows.append(",".join(line))
            names = ["%s%d" % (g, k) for g, size in zip("EH", sizes) for k in [*range(size), 99]]
            body = " / ".join([",".join(["model"] + names).replace("99", " avg")] + rows)
            r = self.check(body, "--disable", "BLK-008")
            told = "turn %d, %s: %s: %r" % (turn, way, body, r.messages("BLK-001") + r.messages("BLK-002"))
            self.assertFalse(wrong and r.code == 0, told)
            self.assertLessEqual(r.rules & {"BLK-000", "BLK-001", "BLK-002"},
                                 {{ZERO: "BLK-001", NO_ZEROS: "BLK-002"}.get(way)}, told)
            found += r.code == 2
        self.assertGreater(found, 40 * ROUNDS)


class NothingDependsOnTheOrder(TempCase):
    def readings(self, rows, printed):
        r = self.proven(" / ".join(["task,x,y"] + rows + ["mean,%s," % printed]))
        a = r.average("x")
        return sorted((x["name"], x["value"], x["used"]) for x in a["readings"]), sorted(a["fits"]), r.rules

    def test_shuffled_rows_and_renamed_marks(self):
        rng = random.Random(20263)
        for _ in range(12 * ROUNDS):
            rows = ["a,61.5,1.0", "b,NA,2.0", "c,0.0,NA", "d,75.0,3.0", "e,failed,2.0", "f,70.5,2.0",
                    "g,NA,2.0"]
            printed = rng.choice(("69.0", "51.8", "41.4", "34.5", "29.6", "55.5"))
            first = self.readings(rows, printed)
            rng.shuffle(rows)
            self.assertEqual(self.readings(rows, printed), first)
            other = [r.replace("NA", "n/a").replace("failed", "crashed") for r in rows]
            self.assertEqual(self.readings(other, printed), first)


class DamagedFiles(TempCase):
    """Random damage must end in a verdict, never in an exception."""

    def test_random_damage(self):
        rng = random.Random(20264)
        bits = [b"", b",", b'"', b"\n", b"\r", b"\x00", b"\xff", b"NA", b"0", b"-", b"{", b"}", b"mean", b";",
                b"\xef\xbb\xbf", b"%", b"1e999", b"=", b" ", b"null", b"true", b"\xe2\x88\x92"]
        for name in ("results.csv", "leaderboard.csv", "report.csv", "healthy.csv", "runs.jsonl"):
            with open(os.path.join(EXAMPLES, name), "rb") as f:
                good = f.read()
            for turn in range(20 * ROUNDS):
                data = bytearray(good)
                for _ in range(rng.randint(1, 6)):
                    at = rng.randrange(len(data) + 1)
                    data[at:at + rng.randint(0, 5)] = rng.choice(bits)
                with self.subTest((name, turn)):
                    r = run_cli(self.write(bytes(data), name), "--json")
                    self.assertNotIn("Traceback", r.err, bytes(data))
                    self.consistent(Report(r))


if __name__ == "__main__":
    unittest.main()
