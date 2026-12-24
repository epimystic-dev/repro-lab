"""The report must never crash on a console that cannot write a character.

A console on code page 1252 cannot encode a zero-width space or a Cyrillic letter. Every
character outside printable ASCII is written as <U+XXXX> instead. Checked with the real
command and PYTHONIOENCODING=cp1252.
"""

from __future__ import annotations

import os
import unittest

from tests.support import TempCase, plain, run_process

ZERO_WIDTH, CYRILLIC_A, EM_DASH = chr(0x200B), chr(0x0430), chr(0x2014)


class ConsoleEncodingSafety(TempCase):
    def test_marks_names_and_path(self):
        body = "task,sc%sre,ref\n%sa,60.0,1.1\nb,%s,1.2\nc,75.0,1.3\nmean,67.5,1.2\n" % (CYRILLIC_A, ZERO_WIDTH, EM_DASH)
        path = self.write(body, "r%s%s.csv" % (CYRILLIC_A, ZERO_WIDTH))
        r = run_process(path, PYTHONIOENCODING="cp1252")
        out = plain(r.stdout)
        self.assertEqual((r.returncode, r.stderr), (1, b""))
        self.assertIn("BLK-003", out)
        self.assertIn("mean of sc<U+0430>re = 67.5 uses 2 of 3 rows", out)
        self.assertIn('1 "<U+2014>"', out)
        self.assertIn("r<U+0430><U+200B>.csv:5", out)

    def test_a_row_name_in_a_message(self):
        body = "run,score,ref\na,60.0,1.1\n%sb,running,1.2\nc,75.0,1.3\nmean,67.5,1.2\n" % ZERO_WIDTH
        r = run_process(self.write(body), PYTHONIOENCODING="cp1252")
        self.assertEqual(r.returncode, 1)
        self.assertIn('(<U+200B>b, score: "running")', plain(r.stdout))

    def test_a_path_on_stderr(self):
        r = run_process(os.path.join(self.tmp, "no%s.csv" % CYRILLIC_A), PYTHONIOENCODING="cp1252")
        self.assertEqual(r.returncode, 2)
        self.assertIn("no<U+0430>.csv", plain(r.stderr))
        self.assertNotIn(b"Traceback", r.stderr)

    def test_a_wrong_option_on_stderr(self):
        path = self.write("task,score\na,60.0\nb,75.0\n")
        for args in (("--claim", "s%score" % CYRILLIC_A), ("--disable", "BLK-00%s" % CYRILLIC_A),
                     ("--label", ZERO_WIDTH), ("--where", EM_DASH)):
            with self.subTest(args[0]):
                r = run_process(path, *args, PYTHONIOENCODING="cp1252")
                self.assertEqual((r.returncode, r.stdout), (2, b""))
                self.assertNotIn(b"Traceback", r.stderr)
                plain(r.stderr)

    def test_json(self):
        body = "task,sc%sre,ref\na,60.0,1.1\nb,%s,1.2\nc,75.0,1.3\nmean,67.5,1.2\n" % (CYRILLIC_A, EM_DASH)
        r = run_process("--json", self.write(body), PYTHONIOENCODING="cp1252")
        self.assertEqual(r.returncode, 1)
        self.assertIn("BLK-003", plain(r.stdout))


if __name__ == "__main__":
    unittest.main()
