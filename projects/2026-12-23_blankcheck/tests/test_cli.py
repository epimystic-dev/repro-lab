"""The command line: options, exit codes, the text report, the JSON report, and the examples."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from tests import golden
from tests.cases import RULES
from tests.support import EXAMPLES, Report, TempCase, plain, run_cli, run_process, stripped

import blankcheck
from blankcheck import Severity, Verdict
from blankcheck.model import Refused
from blankcheck.verdict import combine, exit_code, verdict_of

HEALTHY = "task,score\na,60.0\nb,80.0\nmean,70.0\n"
MEDIUM = "task,score,ref\na,60.0,1.1\nb,,1.2\nc,75.0,1.3\nmean,67.5,1.2\n"
HIGH = MEDIUM.replace("67.5", "45.0")


class Examples(TempCase):
    def test_reports_are_exactly_as_expected(self):
        for args, text, code in golden.ALL:
            with self.subTest(args):
                r = run_process(*args)
                self.assertEqual(stripped(plain(r.stdout)), stripped(text))
                self.assertEqual((r.returncode, r.stderr), (code, b""))

    def test_every_reading_of_the_runs(self):
        path = os.path.join(EXAMPLES, "runs.jsonl")
        for claim, code, rules in (("66.7%", 1, {"BLK-003"}), ("57.9%", 2, {"BLK-001"}),
                                   ("55.0%", 2, {"BLK-001"}), ("61.0%", 1, {"BLK-004"})):
            with self.subTest(claim):
                r = Report(run_cli(path, "--json", "--claim", "solved=" + claim))
                self.assertEqual((r.code, r.rules), (code, rules))
        r = Report(run_cli(path, "--json", "--claim", "solved=57.9%"))
        self.assertEqual(r.messages("BLK-001"), [
            'the claimed mean of solved = 57.9% counts the cells marked "timeout" as 0 and leaves the '
            'other gaps out (5 "timeout" (null), 2 "skipped" (null)). With every gap left out it would '
            "be 66.7%, with every gap as 0 55.0%."])


class SameInputSameOutput(TempCase):
    def test_two_runs_give_the_same_bytes(self):
        for args in (("examples/results.csv", "examples/leaderboard.csv", "examples/runs.jsonl"),
                     ("--json", "examples/results.csv", "examples/leaderboard.csv", "examples/runs.jsonl")):
            runs = [run_process(*args, PYTHONHASHSEED=seed) for seed in ("0", "77")]
            self.assertTrue(runs[0].stdout)
            self.assertEqual({(r.returncode, r.stdout, r.stderr) for r in runs}, {(2, runs[0].stdout, b"")})

    def test_the_date_plays_no_part(self):
        path = self.write(MEDIUM)
        first = run_cli(path, "--json")
        with mock.patch("time.time", side_effect=AssertionError("the clock was read")), \
                mock.patch("time.localtime", side_effect=AssertionError("the clock was read")), \
                mock.patch("time.gmtime", side_effect=AssertionError("the clock was read")):
            self.assertEqual(run_cli(path, "--json"), first)

    def test_the_input_is_left_alone(self):
        path = self.write(MEDIUM)
        run_cli(path)
        run_cli(path, "--json")
        with open(path, "rb") as f:
            self.assertEqual(f.read(), MEDIUM.encode())
        self.assertEqual(os.listdir(self.tmp), ["t.csv"])


class Usage(TempCase):
    def test_wrong_options_end_the_run(self):
        path = self.write(MEDIUM)
        for args in (("--dis", "BLK-003"), ("--stri",), ("--jso",), ("--nonsense",),
                     ("--disable",), ("--disable", "BLK-999"), ("--disable", "blk-003"),
                     ("--disable", "BLK-000"), ("--disable", "BLK-012"), ("--disable", "BLK-003 "), ("--disable", ""),
                     ("--disable", "BLK-003,BLK-001"), ("--disable", "BLK-003", "--disable", "BLK-3"),
                     ("--encoding", "utf8"), ("--encoding", "UTF-8"), ("--encoding", "ascii"),
                     ("--delimiter", "pipe"), ("--delimiter", ","), ("--decimal", "Comma"),
                     ("--claim", "score"), ("--claim", ""), ("--claim", "score="), ("--claim", "score=high"),
                     ("--claim", "score=1 000"), ("--claim", "median:score"), ("--claim", "score=nan"),
                     ("--where", "task"), ("--where", ""),
                     ("--label", "mean"), ("--label", "mean=Mean"), ("--label", "mean=mean"),
                     ("--average", "mean"), ("--average", "=a..c"), ("--average", "mean="),
                     ("--average", "mean=.."), ("--label", "mean="), ("--label", ""), ("--label", "=average"),
                     ("--label", "mean=data", "--label", "Mean=average"), ("--label", "meen=average"),
                     ("--delimiter", "comma", "--delimiter", "tab"),
                     ("--decimal", "point", "--decimal", "comma"),
                     ("--encoding", "utf-8", "--encoding", "cp1252"),
                     ("--header-line", "1", "--header-line", "2"),
                     ("--max-bytes", "10", "--max-bytes", "1000"),
                     ("--codebook", "a.json", "--codebook", "b.json")):
            with self.subTest(args):
                self.usage_error(path, *args)

    def test_no_file(self):
        self.usage_error()
        self.usage_error("--json")
        self.usage_error("--strict", "--claim", "score=1")

    def test_form_is_checked_before_any_file_is_read(self):
        r = self.usage_error(os.path.join(self.tmp, "absent.csv"), "--claim", "score")
        self.assertNotIn("absent.csv", r.err)

    def test_an_empty_file_name(self):
        self.assertEqual(run_cli("").code, 2)

    def test_list_rules(self):
        r = run_cli("--list-rules")
        self.assertEqual((r.code, r.err), (0, ""))
        for rule, severity, title, _, _ in RULES:
            hits = [line for line in r.out.split("\n") if rule in line]
            self.assertTrue(hits, rule)
            self.assertIn(severity, hits[0])
            self.assertIn(title, r.out)
        for rule in blankcheck.ALL_RULES:
            self.assertIn(rule.description, r.out)

    def test_help_names_every_option(self):
        r = run_cli("--help")
        self.assertEqual(r.code, 0)
        for option in ("--claim", "--where", "--codebook", "--label", "--average", "--delimiter", "--decimal", "--encoding",
                       "--header-line", "--units", "--max-bytes", "--json", "--strict", "--include-info",
                       "--disable", "--list-rules", "--version", "--help"):
            self.assertIn(option, r.out)


class Verdicts(TempCase):
    def several(self, **bodies):
        return [self.write(body, name + ".csv") for name, body in bodies.items()]

    def test_the_worst_file_counts(self):
        broken = "task,score\na,60.0,1\n"
        for bodies, verdict, code in (
            ({"a": HEALTHY, "b": HEALTHY}, "healthy", 0),
            ({"a": HEALTHY, "b": MEDIUM}, "needs-attention", 1),
            ({"a": broken, "b": HEALTHY}, "unknown", 2),
            ({"a": MEDIUM, "b": broken}, "unknown", 2),
            ({"a": broken, "b": HIGH, "c": HEALTHY}, "unhealthy", 2),
        ):
            with self.subTest(verdict):
                paths = self.several(**bodies)
                r = Report(run_cli("--json", *paths))
                self.assertEqual((r.summary["verdict"], r.code), (verdict, code))
                self.assertEqual([f["path"] for f in r.files], paths)
                text = run_cli(*paths)
                self.assertEqual(text.code, code)
                self.assertIn("blankcheck: %s; files=%d " % (verdict, len(paths)), text.out)

    def test_the_functions(self):
        order = [Verdict.UNHEALTHY, Verdict.UNKNOWN, Verdict.NEEDS_ATTENTION, Verdict.HEALTHY]
        for i, a in enumerate(order):
            for b in order[i:]:
                self.assertEqual((combine([a, b]), combine([b, a])), (a, a))
        self.assertEqual([v.value for v in order], ["unhealthy", "unknown", "needs-attention", "healthy"])

        def found(severity):
            return blankcheck.Finding(rule_id="BLK-004", severity=severity, message="m", subject="s",
                                      line=1, path="p", hint="h", citation="c")
        for severity, strict, verdict in (
            (Severity.HIGH, False, Verdict.UNHEALTHY), (Severity.MEDIUM, False, Verdict.NEEDS_ATTENTION),
            (Severity.INFO, False, Verdict.HEALTHY), (Severity.INFO, True, Verdict.NEEDS_ATTENTION),
        ):
            self.assertEqual(verdict_of([found(severity)], strict), verdict)
        self.assertEqual(verdict_of([], True), Verdict.HEALTHY)
        high, medium = found(Severity.HIGH), found(Severity.MEDIUM)
        for findings, verdict, code in (([], Verdict.HEALTHY, 0), ([medium], Verdict.NEEDS_ATTENTION, 1),
                                        ([medium], Verdict.UNKNOWN, 1), ([medium, high], Verdict.UNKNOWN, 2),
                                        ([high], Verdict.UNHEALTHY, 2), ([], Verdict.UNKNOWN, 2)):
            self.assertEqual(exit_code(blankcheck.ScanResult(findings, [], verdict)), code)

    def test_a_run_without_rules_is_never_healthy(self):
        off = [w for rule in RULES[1:-1] for w in ("--disable", rule[0])]
        for body in (HEALTHY, HIGH, "task,score\na,60.0\nb,1 000\nc,75.0\n"):
            r = run_cli(self.write(body), *off)
            self.assertEqual(r.code, 2)
            self.assertNotIn("blankcheck: healthy", r.out)

    def test_a_run_whose_rules_cannot_change_the_verdict_is_never_healthy(self):
        def only(*left):
            return [w for rule in RULES[1:-1] if rule[0] not in left for w in ("--disable", rule[0])]
        path = self.write(HIGH)
        for left in (("BLK-011",), ("BLK-010",), ("BLK-010", "BLK-011")):
            self.usage_error(path, *only(*left))
        self.assertEqual(run_cli(path, "--strict", *only("BLK-010")).code, 0)
        book = self.book({"blankcheck": 1, "marks": {"NA": "unknown"}})
        self.assertEqual(run_cli(path, *book, *only("BLK-011")).code, 2)

    def test_rules_that_are_off_are_named(self):
        path = self.write(HIGH)
        off = ("--disable", "BLK-003", "--disable", "BLK-001")
        self.assertIn("(switched off: BLK-001, BLK-003)", run_cli(path, *off).out)
        self.assertEqual(Report(run_cli("--json", path, *off)).summary["disabled"], ["BLK-001", "BLK-003"])
        self.assertNotIn("switched off", run_cli(path).out)

    def test_a_label_must_be_met_in_one_of_the_files(self):
        one, two = self.write(HIGH, "a.csv"), self.write(HIGH.replace("mean", "Mittel"), "b.csv")
        self.usage_error(one, "--label", "Mittel=average")
        self.assertEqual(run_cli(one, two, "--label", "Mittel=average").out.count("HIGH BLK-001"), 2)
        # A file that was not read might have had it.
        self.assertIn("blankcheck: unknown;", run_cli(os.path.join(self.tmp, "absent.csv"),
                                                      "--label", "Mittel=average").out)

    def test_the_library_refuses_what_the_command_line_refuses(self):
        path = self.write(HIGH)
        for wrong in ({"header_line": 0}, {"header_line": -3}, {"header_line": True}, {"max_bytes": 0},
                      {"delimiter": "bogus"}, {"decimal": "Comma"}, {"encoding": "utf8"}, {"claims": (5,)},
                      {"claims": "score=1"}, {"where": (None,)}, {"labels": (1,)}, {"averages": "mean=a..c"}):
            with self.subTest(wrong):
                with self.assertRaises(Refused):
                    blankcheck.scan([path], blankcheck.Options(**wrong))

    def test_an_input_error_says_what_to_do(self):
        for name, hint in (("absent.csv", "check the name"), ("t.md", "save the table as .csv")):
            r = run_cli(self.write(HIGH, name) if name == "t.md" else os.path.join(self.tmp, name))
            self.assertIn("hint: " + hint, r.out)
            self.assertNotIn("RFC", r.out)
        self.assertIn("hint: write the name exactly", run_cli(self.write(HIGH), "--claim", "scoer=1").out)

    def test_an_unread_column_is_told_when_one_rule_is_left(self):
        off = [w for rule in RULES[2:-1] for w in ("--disable", rule[0])]
        self.expect(self.proven("task,score / a,60.0 / b,1 000 / c,75.0 / mean,67.5", *off), 2, "BLK-000")

    def test_an_internal_error_is_exit_2(self):
        path = self.write(HEALTHY)
        for args in ((), ("--json",)):
            for error in (RuntimeError("inside"), KeyError("inside"), RecursionError(), MemoryError()):
                with self.subTest((args, repr(error))):
                    with mock.patch("blankcheck.scanner.scan_table", side_effect=error):
                        r = run_cli(path, *args)
                    self.assertEqual(r.code, 2)
                    self.assertTrue(r.err.strip())
                    self.assertNotIn("Traceback", r.err + r.out)
                    self.assertNotIn("healthy;", r.out.replace("unhealthy;", ""))


class TextReport(TempCase):
    def test_results_on_stdout_diagnostics_on_stderr(self):
        self.assertEqual(run_cli(self.write(HIGH)).err, "")
        r = run_cli(self.write(HIGH, "a.csv"), os.path.join(self.tmp, "absent.csv"))
        self.assertEqual(r.code, 2)
        self.assertIn("absent.csv", r.err)
        self.assertNotIn("a.csv:", r.err)
        self.assertIn("BLK-001", r.out)

    def test_a_table_without_averages_is_still_described(self):
        r = run_cli(self.write("task,score\na,60.0\nb,\nc,75.0\n"))
        self.assertEqual(r.code, 0)
        self.assertRegex(r.out, r"score +2 of 3 +1 blank +67\.50 +45\.00")
        self.assertIn("--claim", r.out)

    def test_a_long_table_of_gaps_says_how_many_lines_are_missing(self):
        n = 25
        head = "task," + ",".join("c%02d" % i for i in range(n))
        body = "\n".join([head, "a" + ",1.5" * n, "b" + "," * n, "c" + ",2.5" * n]) + "\n"
        r = run_cli(self.write(body))
        self.assertEqual(r.code, 0)
        shown = [line for line in r.out.split("\n") if "2 of 3" in line]
        self.assertEqual(len(shown), 20)
        self.assertRegex(r.out, r"(?<![0-9])5 more")

    def test_more_than_five_findings_of_a_kind(self):
        n = 7
        body = " / ".join(["task," + ",".join("m%d" % i for i in range(n)), "a" + ",60.0" * n,
                           "b" + ",NA" * n, "c" + ",75.0" * n, "mean" + ",67.5" * n])
        r = self.expect(self.proven(body), 1, "BLK-003")
        said = r.messages("BLK-003")
        self.assertEqual(len(said), 6)
        self.assertEqual(sum("uses 2 of 3 rows" in m for m in said), 5)
        rest = [m for m in said if "uses 2 of 3 rows" not in m]
        self.assertRegex(rest[0], r"(?<![0-9])2(?![0-9])")
        self.assertIn("--json", rest[0])
        self.assertEqual(len(r.file["averages"]), n + 1)

    def test_more_than_a_hundred_averages_on_a_line(self):
        n = 101
        body = " / ".join(["task," + ",".join("m%d" % i for i in range(n)), "a" + ",60.0" * n,
                           "b" + ",80.0" * n, "mean" + ",70.0" * n])
        r = self.expect(self.check(body), 0)
        self.assertTrue([x for x in r.file["notes"] if "101 averages" in x], r.file["notes"])

    def test_control_characters_are_made_visible(self):
        body = 'task,score\na,60.0\n"b\x1b[31m\u202e",\x07\nc,75.0\nmean,67.5\n'
        r = run_cli(self.write(body))
        self.assertEqual(r.code, 1)
        self.assertIn("<U+0007>", r.out)
        self.assertTrue(all(c == "\n" or " " <= c <= "~" for c in r.out + r.err))


class JsonReport(TempCase):
    def test_the_shape(self):
        paths = [self.write(HIGH, "a.csv"), self.write('{"s": 1.5}\n{"s": null}\n', "b.jsonl"),
                 os.path.join(self.tmp, "absent.csv")]
        r = Report(run_cli("--json", *paths))
        self.assertEqual(list(r.doc), ["tool", "version", "source", "findings", "summary"])
        self.assertEqual((r.doc["tool"], r.doc["version"]), ("blankcheck", blankcheck.__version__))
        self.assertEqual(r.doc["source"], ", ".join(paths))
        self.assertEqual({f["rule_id"] for f in r.findings}, {"BLK-000", "BLK-001"})
        for f in r.findings:
            self.assertEqual(set(f), {"rule_id", "severity", "message", "subject", "line", "path", "hint",
                                      "citation"})
        self.assertEqual(set(r.summary), {"verdict", "exit_code", "total_findings", "hidden_info",
                                          "disabled", "by_severity", "files"})
        self.assertEqual(r.summary["by_severity"], {"HIGH": 2, "MEDIUM": 0, "INFO": 0})
        self.assertEqual([f["path"] for f in r.files], paths)
        self.assertEqual([f["verdict"] for f in r.files], ["unhealthy", "healthy", "unknown"])
        for f in r.files:
            self.assertEqual(set(f), {"path", "verdict", "error", "rows", "summary_rows", "columns",
                                      "number_columns", "series", "averages", "notes"})
        self.assertFalse(r.files[0]["error"])
        self.assertTrue(r.files[2]["error"])

    def test_series_and_averages(self):
        r = Report(run_cli("--json", self.write(HIGH)))
        s = r.series("score")
        self.assertEqual(set(s), {"name", "numbers", "cells", "gaps", "codes", "zeros", "mean_left_out",
                                  "mean_as_zero", "gaps_follow"})
        self.assertEqual((s["numbers"], s["cells"], s["mean_left_out"], s["mean_as_zero"]),
                         (2, 3, "67.500000", "45.000000"))
        a = r.average("score")
        self.assertEqual(set(a), {"axis", "label", "stat", "scope", "of", "printed", "line", "judged", "fits",
                                  "readings"})
        self.assertEqual((a["label"], a["stat"], a["printed"], a["line"], a["judged"], a["fits"]),
                         ("mean", "mean", "45.0", 5, True, ["counted as 0"]))
        for x in a["readings"]:
            self.assertEqual(set(x), {"name", "value", "used", "zeroed"})
            self.assertRegex(x["value"], r"\A-?[0-9]+\.[0-9]{6}\Z")

    def test_the_document_is_ascii(self):
        body = '{"i": "\u0430", "s": 1.5}\n{"i": "\u200b", "s": "\u2014"}\n{"i": "x", "s": 2.5}\n'
        r = run_cli("--json", self.write(body, "t.jsonl"))
        self.assertEqual(r.code, 0)
        r.out.encode("ascii")

    def test_one_document_for_one_file_and_for_many(self):
        path = self.write(HIGH)
        one, two = Report(run_cli("--json", path)), Report(run_cli("--json", path, path))
        self.assertEqual(list(one.doc), list(two.doc))
        self.assertEqual((len(one.files), len(two.files)), (1, 2))


if __name__ == "__main__":
    unittest.main()
