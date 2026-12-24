"""The work grows with the size of the table and not with its square. Steps are counted, not seconds."""

from __future__ import annotations

import unittest
from unittest import mock

from tests.support import TempCase

from blankcheck import readings, rules, words


class Effort(TempCase):
    def counted(self, target, name, size, body):
        """The verdict on a table, and the sum of size(arguments) over all calls of a function."""
        steps, real = [], getattr(target, name)

        def spy(*args, **more):
            steps.append(size(*args))
            return real(*args, **more)
        with mock.patch.object(target, name, spy):
            return self.check(body), sum(steps)

    def test_many_columns(self):
        n = 1500
        body = " / ".join([",".join("h%d" % i for i in range(n)), ",".join(["50.1"] * n),
                           ",".join(["0.0"] * n)])
        r, steps = self.counted(words, "norm", lambda text: 1, body)
        self.expect(r, 0)
        self.assertLess(steps, 20 * n)

    def test_many_group_averages_that_do_not_fit(self):
        def table(groups):
            out = ["g,x,a,b"]
            for i in range(groups):
                for j in range(3):
                    out.append("g%d,s%d,%d.5,%s" % (i, j, 20 + (i * 7 + j * 13) % 60, "" if (i + j) % 9 == 0
                                                    else 30 + (i * 5 + j) % 50))
                out.append("g%d,mean,%d.1,%d.3" % (i, 25 + i * 11 % 50, 30 + i * 17 % 50))
            return " / ".join(out)
        for word in ("mean", "median"):
            _, steps = self.counted(readings, "study", lambda cells, *rest: len(cells),
                                    table(400).replace("mean", word))
            self.assertLess(steps, 60 * 1200)           # not 400 averages times 1200 rows

    def test_many_long_averages_with_gaps(self):
        rows, columns = 60, 12
        values = [["" if (i * 7 + k) % 10 == 0 else "%d.0" % (20 + (i * 31 + k * 17) % 70) for k in range(columns)]
                  for i in range(rows)]
        means = []
        for k in range(columns):
            shown = [float(row[k]) for row in values if row[k]]
            means.append("%.2f" % (sum(shown) / len(shown)))
        body = " / ".join(["id," + ",".join("c%d" % k for k in range(columns)) + ",ref"]
                          + ["r%d,%s,1.5" % (i, ",".join(row)) for i, row in enumerate(values)]
                          + ["mean," + ",".join(means) + ",1.5"])

        def missing(_, some):
            return len(some)
        r, steps = self.counted(rules._Sum, "without", missing, body)
        self.assertIn("BLK-003", r.rules)
        self.assertLess(steps, columns * columns * rows // 5)      # only the gaps are looked at
        with mock.patch("blankcheck.rules.MAX_PAIR_CELLS", 1000):
            notes = self.check(body).file["notes"]
        self.assertTrue([n for n in notes if "only neighbours in the order" in n], notes)

    def test_many_columns_that_are_called_averages(self):
        n = 60
        rows = [[20 + (i * 7 + j * 11) % 50 for i in range(n)] for j in range(4)]
        body = " / ".join(["run," + ",".join("mean_%d" % i for i in range(n))]
                          + ["r%d,%s" % (j, ",".join("%d.0" % v for v in row)) for j, row in enumerate(rows)])
        r, steps = self.counted(readings, "study", lambda cells, *rest: len(cells), body)
        self.expect(r, 1, "BLK-012")
        self.assertLess(steps, 20 * n * 4)
        self.assertEqual(len(r.findings), 6)                # five questions, and one for the rest
        self.assertIn("mean_59", r.findings[-1]["message"])
        self.assertEqual((r.file["rows"], r.file["summary_rows"]), (4, 0))


if __name__ == "__main__":
    unittest.main()
