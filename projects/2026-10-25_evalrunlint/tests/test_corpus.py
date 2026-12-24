"""Whole files and folders, through the command line.

The folders look like the ones that the harnesses write: result files,
per-question logs, and files that have nothing to do with an evaluation.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from tests import support

from evalrunlint import layouts


_EXAMPLES = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "examples")
_TIME = "2026-12-01T10-00-00"


def _record(**changes) -> dict:
    out = {"model": "org/m", "revision": "abc123", "seed": 1,
           "results": {"boolq": {"acc": 0.7}}}
    out.update(changes)
    return out


class CorpusTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="evalrunlint_")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def write(self, name: str, *lines, raw: bytes = b"") -> str:
        path = os.path.join(self.dir, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        text = "\n".join(x if isinstance(x, str) else json.dumps(x)
                         for x in lines)
        with open(path, "wb") as f:
            f.write(raw or text.encode("utf-8"))
        return path

    def scan(self, *args) -> dict:
        rc, out, _err = support.run_cli(["--json", *args])
        report = json.loads(out)
        report["rc"] = rc
        report["ids"] = [f["rule_id"] for f in report["findings"]]
        return report

    def scan_dir(self, *args) -> dict:
        return self.scan(*args, self.dir)


class NoSilentLoss(CorpusTest):
    def test_cut_off_last_line(self):
        p = self.write("r.jsonl", _record(revision="main"),
                       '{"model": "org/m", "limit": 50, "resu')
        r = self.scan(p)
        self.assertEqual(r["rc"], 2)
        # The good line is still checked.
        self.assertEqual(sorted(r["ids"]), ["EVAL-000", "EVAL-002"])
        found = [f for f in r["findings"] if f["rule_id"] == "EVAL-000"][0]
        self.assertIn("1 of 2 lines are not valid JSON, first at line 2",
                      found["message"])
        self.assertEqual(found["line"], 2)

    def test_damaged_line_is_reported_in_a_folder_too(self):
        self.write("samples_arc_" + _TIME + ".jsonl",
                   {"doc_id": 0, "resps": []}, '{"doc_id": 1, "re')
        self.assertEqual(self.scan_dir()["ids"], ["EVAL-000"])

    def test_no_record(self):
        for text in ("[]", "", "\n\n"):
            with self.subTest(text=text):
                r = self.scan(self.write("e.json", text))
                self.assertEqual((r["ids"], r["rc"]), (["EVAL-000"], 2))

    def test_byte_order_mark(self):
        body = b"\xef\xbb\xbf" + json.dumps(_record()).encode("ascii")
        for name in ("b.json", "b.jsonl"):
            r = self.scan(self.write(name, raw=body))
            self.assertEqual((r["ids"], r["rc"]), ([], 0))

    def test_bytes_that_are_not_utf8(self):
        body = json.dumps(_record(note="caf@")).encode("ascii")
        p = self.write("latin.json", raw=b"\n" + body.replace(b"@", b"\xe9"))
        r = self.scan(p)
        self.assertEqual((r["ids"], r["rc"]), (["EVAL-000"], 2))
        self.assertIn("line 2", r["findings"][0]["message"])

    def test_records_in_no_known_layout_beside_good_ones(self):
        self.write("r.jsonl", _record(), {"note": 1}, "7")
        r = self.scan_dir()
        self.assertEqual((r["ids"], r["rc"]), (["EVAL-000"], 2))
        self.assertIn("2 of 3 lines are in no known layout, first at line 2",
                      r["findings"][0]["message"])

    def test_file_that_cannot_be_opened(self):
        good = self.write("a.json", _record())
        self.write("b.json", _record())
        from evalrunlint import scanner
        read = scanner._read

        def refuse(path):
            if os.path.basename(path) == "b.json":
                raise PermissionError(13, "Permission denied", path)
            return read(path)

        with mock.patch.object(scanner, "_read", refuse):
            r = self.scan_dir()
        self.assertEqual((r["ids"], r["rc"]), (["EVAL-000"], 2))
        self.assertEqual(list(r["layouts"]), [good])

    def test_folder_that_cannot_be_listed(self):
        self.write("a.json", _record(revision="main"))
        self.write("locked/b.json", _record())
        real = os.scandir

        def scandir(path="."):
            if os.path.abspath(path) in locked:
                raise PermissionError(13, "Permission denied", path)
            return real(path)

        inner = os.path.join(self.dir, "locked")
        for locked, ids in (([inner], ["EVAL-000", "EVAL-002"]),
                            ([os.path.abspath(self.dir)], ["EVAL-000"])):
            with mock.patch.object(os, "scandir", scandir):
                r = self.scan_dir()
            self.assertEqual((sorted(r["ids"]), r["rc"]), (ids, 2))
            found = [f for f in r["findings"] if f["rule_id"] == "EVAL-000"][0]
            self.assertEqual(os.path.abspath(found["path"]), locked[0])
            self.assertIn("cannot read folder: ", found["message"])
            self.assertIn("name the files", found["hint"])

    def test_unexpected_error_in_one_file(self):
        self.write("a.json", _record(revision="main"))
        bad = self.write("b.json", _record())
        from evalrunlint import scanner

        class Unprintable(Exception):
            def __str__(self):
                raise RuntimeError("no text")

        for name, at in (("_read", lambda x: x), ("run_file", lambda x: x.path)):
            real = getattr(scanner, name)
            for error, reason in ((RecursionError("deep"), "RecursionError: deep"),
                                  (Unprintable(), "Unprintable: (no message)")):

                def fail(first, *args):
                    if at(first) == bad:
                        raise error
                    return real(first, *args)

                with self.subTest(name, reason=reason), \
                        mock.patch.object(scanner, name, fail):
                    r = self.scan_dir()
                    self.assertEqual((sorted(r["ids"]), r["rc"]),
                                     (["EVAL-000", "EVAL-002"], 2))
                    found = [f for f in r["findings"] if f["path"] == bad]
                    self.assertIn(reason, found[0]["message"])
        with mock.patch.object(scanner, "run_across", side_effect=ValueError("x")):
            r = self.scan_dir()
        self.assertEqual((sorted(r["ids"]), r["rc"]), (["EVAL-000", "EVAL-002"], 2))


class NoScore(CorpusTest):
    """A result block without any result is not a healthy result."""

    def test_tasks_were_configured(self):
        lm_eval = {"model_name": "org/m", "results": {},
                   "config": {"model_sha": "abc123", "random_seed": 0},
                   "configs": {"boolq": {}, "arc": {}}}
        lighteval = {"config_general": {"model_name": "org/m",
                                        "model_sha": "abc123"},
                     "config_tasks": {"lighteval|boolq": {}}, "results": {}}
        for obj in (lm_eval, lighteval,
                    _record(tasks=["boolq"], results={})):
            r = self.scan("--disable", "EVAL-005",
                          self.write("r.json", obj))
            self.assertEqual((r["ids"], r["rc"]), (["EVAL-012"], 2))
            self.assertIn("reported 0", r["findings"][0]["message"])

    def test_no_task_is_named(self):
        r = self.scan(self.write("r.json", _record(results={})))
        self.assertEqual((r["ids"], r["verdict"], r["rc"]),
                         ([], "unknown", 1))
        self.assertEqual(r["records_scanned"], 0)
        # Scores in another block, or without a block, are results.
        for change in ({"results": {}, "metrics": {"acc": 0.7}},
                       {"results": None, "acc": 0.7},
                       {"results": None, "acc": 0.7, "tasks": ["boolq"]},
                       {"results": {"bleu": 31.2}, "metrics": ["bleu"]}):
            r = self.scan(self.write("r.json", _record(**change)))
            self.assertEqual((r["verdict"], r["rc"]), ("healthy", 0))

    def test_nothing_that_can_be_read(self):
        for change in ({"results": None, "error": "boom"},
                       {"results": []}, {"results": [0.5, 0.6]},
                       {"results": "see the table"}, {"results": {"boolq": {}}},
                       {"results": {"boolq": {"acc": "N/A"}}},
                       {"results": [{"task": "boolq", "acc": 0.5}],
                        "tasks": ["boolq"]}):
            with self.subTest(change=change):
                r = self.scan(self.write("r.json", _record(**change)))
                self.assertEqual((r["ids"], r["verdict"], r["rc"]),
                                 ([], "unknown", 1))
                self.assertEqual(r["records_scanned"], 0)
        # A run that failed did not report the task that it names.
        r = self.scan(self.write("r.json", _record(
            tasks=["boolq"], results=None, error="boom")))
        self.assertEqual((r["ids"], r["rc"]), (["EVAL-012"], 2))


class Folders(CorpusTest):
    def test_example_run_is_healthy(self):
        r = self.scan(os.path.join(_EXAMPLES, "lm_eval_run"))
        self.assertEqual((r["ids"], r["rc"]), ([], 0))
        self.assertEqual(r["records_scanned"], 1)
        self.assertEqual(sorted(r["layouts"].values()),
                         ["lm_eval", "lm_eval_sample"])

    def test_log_lines_are_not_results(self):
        self.write("results_" + _TIME + ".json", _record(limit=5))
        self.write("samples_arc_" + _TIME + ".jsonl", *[
            {"doc_id": i, "doc": {}, "resps": [], "filtered_resps": [],
             "acc": 1.0} for i in range(1172)])
        r = self.scan_dir()
        self.assertEqual(r["ids"], ["EVAL-003"])
        self.assertEqual((r["files_scanned"], r["files_skipped"]), (2, 0))

    def test_logs_alone_prove_nothing(self):
        p = self.write("samples_arc.jsonl", {"doc_id": 0, "resps": []})
        for args in ([p], [self.dir]):
            r = self.scan(*args)
            self.assertEqual((r["verdict"], r["rc"]), ("unknown", 1))
        rc, out, _err = support.run_cli([p])
        self.assertIn("no result record was checked", out)

    def test_foreign_file(self):
        p = self.write("package.json", {"name": "x", "version": "1.0.0"})
        r = self.scan_dir("--include-info")
        self.assertEqual((r["ids"], r["verdict"], r["rc"]),
                         (["EVAL-017"], "unknown", 1))
        self.assertEqual((r["files_scanned"], r["files_skipped"]), (0, 1))
        self.assertEqual(r["layouts"], {p: "other"})
        # The same file, named on the command line.
        r = self.scan(p)
        self.assertEqual((r["ids"], r["rc"]), (["EVAL-000"], 2))

    def test_foreign_file_beside_a_result(self):
        self.write("package.json", {"name": "x", "version": "1.0.0"})
        self.write("r.json", _record())
        self.assertEqual(self.scan_dir()["rc"], 0)
        rc, out, _err = support.run_cli([self.dir])
        self.assertIn("skipped=1", out)
        ids = self.scan_dir("--include-info", "--disable", "EVAL-017")["ids"]
        self.assertNotIn("EVAL-017", ids)

    def test_order_of_the_file_system_does_not_matter(self):
        self.write("b.json", _record(results={"boolq": {"acc": 0.9}}))
        self.write("a.json", _record())
        walk = [(self.dir, [], ["b.json", "a.json"])]
        with mock.patch("evalrunlint.scanner.os.walk", return_value=walk):
            r = self.scan_dir()
        self.assertEqual([os.path.basename(f["path"])
                          for f in r["findings"]], ["b.json"])


class Duplicates(CorpusTest):
    def scan_pair(self, a: dict, b: dict) -> list:
        self.write("a.json", _record(**a))
        self.write("b.json", _record(**b))
        return self.scan_dir()["ids"]

    def test_repeated_task_key(self):
        p = self.write("r.json", json.dumps(_record()).replace(
            '"boolq": {"acc": 0.7}',
            '"boolq": {"acc": 0.7}, "boolq": {"acc": 0.91}'))
        r = self.scan(p)
        self.assertEqual((r["ids"], r["rc"]), (["EVAL-008"], 2))
        self.assertIn("acc 0.7, 0.91", r["findings"][0]["message"])

    def test_repeated_score_key(self):
        p = self.write("r.json", json.dumps(_record()).replace(
            '"acc": 0.7', '"acc": 0.7, "acc": 0.91'))
        self.assertEqual(self.scan(p)["ids"], ["EVAL-008"])

    def test_repeated_key_with_one_value(self):
        p = self.write("r.json", json.dumps(_record()).replace(
            '"boolq": {"acc": 0.7}',
            '"boolq": {"acc": 0.7}, "boolq": {"acc": 0.70}'))
        self.assertEqual(self.scan(p)["ids"], [])

    def test_two_lines(self):
        p = self.write("d.jsonl", _record(),
                       _record(results={"boolq": {"acc": 0.91}}))
        r = self.scan(p)
        self.assertEqual((r["ids"], r["rc"]), (["EVAL-008"], 2))
        self.assertEqual(r["findings"][0]["line"], 2)

    def test_two_files(self):
        other = {"results": {"boolq": {"acc": 0.91}}}
        self.assertEqual(self.scan_pair({}, other), ["EVAL-008"])
        self.assertEqual(self.scan_pair({}, {}), [])

    def test_not_the_same_measurement(self):
        other = {"boolq": {"acc": 0.91}}
        for change in (
            {"model": "org/n"},
            {"revision": "def456"},
            {"seed": 2},
            {"model_args": "pretrained=org/m,peft=org/adapter"},
            {"sampling_params": {"temperature": 0.7}},
            {"chat_template_sha": "77"},
            {"versions": {"boolq": 2}},
            {"n-samples": {"boolq": {"original": 9, "effective": 9}}},
            {"git_hash": "4c1d2e3f"},
            {"lm_eval_version": "0.4.9"},
        ):
            with self.subTest(change=change):
                self.assertEqual(
                    self.scan_pair({}, dict(change, results=other)), [])

    def test_field_that_tells_two_measurements_apart(self):
        # The generic layout has no documented keys. What the record says
        # beyond the known fields decides, whatever the field is called.
        # EVAL-012 takes the names of the metrics for tasks.
        flags = ("--disable", "EVAL-012")
        for block in ({"metrics": {"accuracy": 0.7}},
                      {"results": {"acc": 0.7}},
                      {"results": {"overall": {"acc": 0.7}}},
                      {"scores": {"test": {"acc": 0.7}}}):
            for a, b in (({"task": "boolq"}, {"task": "arc"}),
                         ({"task": "boolq"}, {}),
                         ({"tasks": ["boolq"]}, {"tasks": ["arc"]}),
                         ({"dataset": {"name": "x"}},
                          {"dataset": {"name": "y"}}),
                         ({"config": {"split": "a"}},
                          {"config": {"split": "b"}}),
                         ({"step": 100}, {"step": 200})):
                with self.subTest(block=block, a=a, b=b):
                    head = {"model": "org/m", "revision": "abc", "seed": 1}
                    other = json.loads(json.dumps(block).replace("7", "5"))
                    p = self.write(
                        "r.jsonl", dict(head, num_fewshot=5, **block, **a),
                        dict(head, num_fewshot=25, **other, **b))
                    self.assertEqual(self.scan(*flags, p)["ids"], [])
                    p = self.write(
                        "r.jsonl", dict(head, **block, **a),
                        dict(head, **other, **a))
                    self.assertEqual(self.scan(*flags, p)["ids"], ["EVAL-008"])

    def test_field_that_is_only_about_the_run(self):
        a = {"run_id": "a", "wall_time": 10.5, "createdAt": "2026-01-01",
             "tasks": ["boolq"], "limit": None, "note": "",
             "total_seconds": 3, "runtime": "0:00:03", "elapsed_ms": 9}
        b = {"run_id": "b", "wall_time": 12.5, "tasks": ["boolq", "arc"],
             "results": {"boolq": {"acc": 0.9}, "arc": {"acc": 0.5}}}
        self.assertEqual(self.scan_pair(a, b), ["EVAL-008"])

    def test_setting_named_after_a_time(self):
        # Only fields that clearly hold a time or duration of the run are
        # left out, and only where they speak of the run.
        for name in ("time_limit", "release_date", "start_date",
                     "cutoff_date", "timeout_seconds", "time_split",
                     "time_window", "dataset_date", "max_time",
                     "latency_mode", "context_ms", "evaluated_at",
                     "training_run_id"):
            for wrap in (lambda x: {name: x}, lambda x: {"config": {name: x}},
                         lambda x: {"dataset": {name: x}}):
                self.assert_apart(wrap(5), wrap(30))
        for a, b in (({"config": {"start_time": "2024-01"}},
                      {"config": {"start_time": "2024-06"}}),
                     ({"dataset": {"created_at": "2024-01"}},
                      {"dataset": {"created_at": "2024-06"}}),
                     ({"runtime": "engine-a"}, {"runtime": "engine-b"})):
            self.assert_apart(a, b)

    def assert_apart(self, a: dict, b: dict) -> None:
        with self.subTest(a=a, b=b):
            other = dict(b, results={"boolq": {"acc": 0.9}})
            self.assertEqual(self.scan_pair(
                dict(a, num_fewshot=0), dict(other, num_fewshot=2)), [])
            self.assertEqual(self.scan_pair(a, dict(other, **a)),
                             ["EVAL-008"])

    def test_key_repeated_outside_the_results(self):
        text = json.dumps(_record(limit=5))
        for old, new, ids in (
                ('"limit": 5', '"limit": 5, "limit": null', ["EVAL-000"]),
                ('"limit": 5', '"limit": null, "limit": null', []),
                ('"limit": 5', '"x": {"a": NaN}, "x": {"a": NaN}', []),
                ('"limit": 5', '"config": {"seed": 1, "seed": 2}',
                 ["EVAL-000"])):
            with self.subTest(new=new):
                r = self.scan("--disable", "EVAL-008", self.write(
                    "r.json", text.replace(old, new)))
                self.assertEqual((r["ids"], r["rc"]),
                                 (ids, 2 if ids else 0))

    def test_repeated_keys_of_many_items(self):
        # Each item gets its own keys, in one pass over all of them.
        item = '{"model": "m@1", "seed": 1, "results": {"t": {"acc": %s}}}'
        text = "[%s]" % ", ".join(
            item % ("0.1" if i % 2 else '0.1, "acc": 0.2') for i in range(40))
        passes = []

        class Counted(list):
            def __iter__(self):
                passes.append(1)
                return list.__iter__(self)

        load = layouts._load
        with mock.patch.object(layouts, "_load", lambda text: (
                load(text)[0], Counted(load(text)[1]))):
            parsed = layouts.parse_file(text)
        self.assertEqual(
            [r.repeated_keys for r in parsed.records],
            [[], [(("results", "t", "acc"), [0.1, 0.2])]][::-1] * 20)
        self.assertEqual(len(passes), 1)

    def test_average_over_other_tasks(self):
        a = {"results": {"boolq": {"acc": 0.7}, "all": {"acc": 0.7}}}
        b = {"results": {"arc": {"acc": 0.5}, "all": {"acc": 0.5}}}
        self.assertEqual(self.scan_pair(a, b), [])
        b = {"results": {"boolq": {"acc": 0.7}, "all": {"acc": 0.5}}}
        self.assertEqual(self.scan_pair(a, b), ["EVAL-008"])

    def test_other_numbers_of_the_generic_layout(self):
        a = {"results": {"boolq": {"acc": 0.7, "runtime": 10.1}}}
        b = {"results": {"boolq": {"acc": 0.7, "runtime": 12.9}}}
        self.assertEqual(self.scan_pair(a, b), [])


class BesideTheTasks(CorpusTest):
    """What stands directly in the result block of a plain record."""

    def compared(self, a: dict, b: dict) -> bool:
        self.write("a.json", _record(results=a))
        self.write("b.json", _record(results=b))
        ids = self.scan_dir()["ids"]
        self.assertIn(ids, ([], ["EVAL-008"]))
        return bool(ids)

    def test_an_object_without_a_score_is_a_setting(self):
        for name, one, two in (
                ("generation_config", {"temperature": 0.0}, {"temperature": 1.0}),
                ("dataset", {"name": "boolq"}, {"name": "arc"}),
                ("by_task", {"boolq": 0.7, "arc": 0.5}, {"boolq": 0.7})):
            for score, other in ((0.7, 0.9), ({"acc": 0.7}, {"acc": 0.9})):
                with self.subTest(name=name, score=score):
                    a = {"acc" if score == 0.7 else "boolq": score, name: one}
                    b = {"acc" if score == 0.7 else "boolq": other, name: two}
                    self.assertFalse(self.compared(a, b))
                    self.assertTrue(self.compared(a, dict(b, **{name: one})))

    def test_numbers_of_another_task_do_not_matter(self):
        a = {"boolq": {"acc": 0.7}, "wmt": {"bleu": 31.2, "seconds": 9.5}}
        b = {"boolq": {"acc": 0.9}, "wmt": {"bleu": 30.9, "seconds": 9.9}}
        self.assertTrue(self.compared(a, b))

    def test_an_average_over_other_tasks(self):
        for name in ("macro_avg", "Weighted Average", "mean", "all_tasks"):
            a = {"boolq": {"acc": 0.7}, "arc": {"acc": 0.5}, name: {"acc": 0.6}}
            b = {"boolq": {"acc": 0.7}, name: {"acc": 0.7}}
            with self.subTest(name=name):
                self.assertFalse(self.compared(a, b))
                self.assertTrue(self.compared(a, dict(a, **{name: {"acc": 0.9}})))
        a = {"boolq": {"acc": 0.7}, "arc": {"acc": 0.5}, "accuracy": 0.6}
        self.assertFalse(self.compared(a, {"boolq": {"acc": 0.7}, "accuracy": 0.7}))
        self.assertTrue(self.compared(a, dict(a, accuracy=0.9)))

    def test_many_plain_numbers_are_read_quickly(self):
        names = ["task%d" % i for i in range(20000)]
        p = self.write("r.json", _record(
            tasks=names, results=dict.fromkeys(names, 0.5)))
        start = time.perf_counter()
        self.assertEqual(self.scan(p)["ids"], [])
        self.assertLess(time.perf_counter() - start, 10)


class AnotherSetting(CorpusTest):
    """A recorded difference may be the reason for another score."""

    def assert_compared(self, a: dict, b: dict, changes, expected: list
                        ) -> None:
        """Scan ``a`` beside ``b``, a second run with another score."""
        for path, value in changes:
            changed = json.loads(json.dumps(b))
            block = changed
            for key in path[:-1]:
                block = block.setdefault(key, {})
            block[path[-1]] = value
            with self.subTest(path=path):
                self.write("a.json", a)
                self.write("b.json", changed)
                ids = self.scan_dir("--disable", "EVAL-003",
                                    "--disable", "EVAL-005",
                                    "--disable", "EVAL-012")["ids"]
                self.assertEqual(ids, expected)

    def pair(self, name: str, *score: str) -> tuple:
        with open(os.path.join(_EXAMPLES, *name.split("/")),
                  encoding="utf-8") as f:
            text = f.read()
        a, b = json.loads(text), json.loads(text)
        body = b["results"]
        for key in score[:-1]:
            body = body[key]
        body[score[-1]] += 0.06
        return a, b

    def test_lm_eval(self):
        a, b = self.pair("lm_eval_run/results_" + _TIME + ".json",
                         "gsm8k", "exact_match,strict-match")
        a["pretty_env_info"] = "CPU MHz: 2249.998"
        a["configs"]["gsm8k"]["process_results"] = "<function f at 0x7fa0>"
        b["configs"]["gsm8k"]["process_results"] = "<function f at 0x55c1>"
        for obj in (a, b):
            obj["task_hashes"] = {"gsm8k": "aa", "arc_challenge": "bb"}
        task = ("configs", "gsm8k")
        self.assert_compared(a, b, [
            (task + ("doc_to_text",), "Q: {{question}}"),
            (task + ("description",), "Solve it."),
            (task + ("generation_kwargs",), {"do_sample": True}),
            (task + ("test_split",), "train"),
            (task + ("process_results",), "<function g at 0x7fa0>"),
            (("task_hashes", "gsm8k"), "9f86d081"),
            (("config", "batch_size"), 1),
            (("config", "model_dtype"), "torch.float16"),
            (("config", "peft_sha"), "0f3bd4ad"),
            (("transformers_version",), "4.56.0"),
            (("a_setting_of_tomorrow",), True),
            (("a_block_of_tomorrow", "precision"), 8),
            (("a_block_of_tomorrow", "gsm8k"), {"precision": 8}),
            (("num_fewshot", "gsm8k"), 8),
        ], [])
        self.assert_compared(a, b, [
            (("date",), 1796205600.5),
            (("total_evaluation_time_seconds",), "2900.1"),
            (("pretty_env_info",), "CPU MHz: 3391.624"),
            # Blocks with one entry per task.
            (("higher_is_better", "gsm8k"), {"exact_match": True}),
            (("samples", "gsm8k"), [{"doc_id": 0, "resps": [["5"]]}]),
            (("groups", "gsm8k"), {"exact_match": 0.5}),
            # The configuration of another task is another matter.
            (("configs", "arc_challenge", "doc_to_text"), "Q: {{question}}"),
            (("task_hashes", "arc_challenge"), "9f86d081"),
            (("config", "limit"), None),
            (("upper_git_hash",), None),
        ], ["EVAL-008"])

    def test_lighteval(self):
        a, b = self.pair("lighteval_results.json", "gsm8k|0", "em")
        # The two blocks spell the name of a task differently.
        task = ("config_tasks", "lighteval|gsm8k")
        hashes = ("summary_tasks", "gsm8k|0", "hashes")
        for obj in (a, b):
            obj["summary_tasks"]["gsm8k|0"]["hashes"] = {
                "hash_examples": "aa", "hash_cont_tokens": "bb"}
        self.assert_compared(a, b, [
            (task + ("generation_size",), 512),
            (task + ("prompt_function",), "other"),
            (hashes + ("hash_examples",), "cc"),
            (("config_general", "override_batch_size"), 7),
            (("config_general", "model_config"), {"dtype": "float16"}),
            (("config_general", "model_config"), "other"),
            (("a_setting_of_tomorrow",), 8),
        ], [])
        self.assert_compared(a, b, [
            (hashes + ("hash_cont_tokens",), "dd"),
            (("config_general", "end_time"), 12.5),
            (("config_general", "total_evaluation_time_secondes"), "61.25"),
            (("config_general", "model_config", "cache_dir"), "/data/hub"),
            (("config_tasks", "lighteval|other"), {"version": 0}),
        ], ["EVAL-008"])
        # An average depends on every task.
        a, b = self.pair("lighteval_results.json", "all", "em")
        self.assert_compared(a, b, [
            (("config_tasks", "lighteval|other"), {"version": 0}),
        ], [])
        self.assert_compared(a, b, [
            (("config_general", "job_id"), "17"),
        ], ["EVAL-008"])

    def test_generic(self):
        a = _record(configs={"boolq": {"split": "dev", "num_fewshot": 5},
                             "arc": {}},
                    results={"boolq": {"acc": 0.7}, "arc": {"acc": 0.5}})
        b = _record(configs={"boolq": {"split": "dev", "num_fewshot": 5}},
                    results={"boolq": {"acc": 0.9}})
        self.assert_compared(a, b, [
            (("configs", "boolq", "split"), "test"),
            (("requests",), [{"gen_kwargs": {"temperature": 1}}]),
            (("samples",), [4, 5, 6]),
            # Not a version of the task, and not hidden by its other blocks.
            (("versions",), {"torch": "2.5"}),
            (("versions",), "2024-06"),
            (("model_name",), "another name"),
            (("results", "boolq", "split"), "test"),
        ], [])
        self.assert_compared(a, b, [
            (("error",), ""),
            (("results", "boolq", "runtime"), 12.5),
        ], ["EVAL-008"])
        # Another count is a finding of its own, also with other answers.
        self.assert_compared(a, b, [
            (("configs", "boolq", "num_fewshot"), 0),
        ], ["EVAL-004"])
        b["generations"] = ["yes"]
        self.assert_compared(a, b, [
            (("configs", "boolq", "num_fewshot"), 0),
        ], ["EVAL-004"])


    def assert_pair(self, a: dict, b: dict, expected: list) -> None:
        with self.subTest(a=a, b=b):
            path = self.write("r.jsonl", a, b)
            ids = self.scan("--disable", "EVAL-012", path)["ids"]
            self.assertEqual(ids, expected)

    def test_groups_without_a_list_of_their_members(self):
        # As the first 0.4 releases of lm-eval-harness write it.
        def run(score, prompt="Q: {{q}}", count=5, tasks=("anatomy", "law")):
            names = ["mmlu_" + t for t in tasks]
            return {
                "results": dict({t: {"acc,none": score} for t in names},
                                mmlu={"acc,none": score}),
                "groups": {"mmlu": {"acc,none": score}},
                "configs": {t: {"doc_to_text": prompt, "num_fewshot": count}
                            for t in names},
                "versions": dict({t: 0 for t in names}, mmlu="N/A"),
                "n-shot": dict({t: count for t in names}, mmlu=0),
                "config": {"model": "hf", "random_seed": 0, "model_args":
                           "pretrained=org/m,revision=abc123"}}

        a = run(0.5)
        self.assert_pair(a, run(0.6, prompt="{{q}}"), [])
        self.assert_pair(run(0.5, tasks=["law"]),
                         run(0.6, tasks=["anatomy"]), [])
        # The tasks have another count; the group itself has none.
        self.assert_pair(a, run(0.6, count=0), ["EVAL-004"])
        self.assert_pair(a, run(0.6), ["EVAL-008"] * 3)
        r = self.scan("--include-info", self.write("a.json", a))
        self.assertNotIn("EVAL-016", r["ids"])

    def test_few_shot_count_that_is_no_integer(self):
        other = {"boolq": {"acc": 0.9}}
        for x, y in (("0", "5"), (0.0, 5.0), (False, True), ([0], [5]),
                     ("0-shot", "5-shot"), ({"boolq": 0}, {"boolq": 5}),
                     (None, "3")):
            for name in ("num_fewshot", "fewshot", "n_shots"):
                a, b = {name: x}, {name: y}
                self.assert_pair(_record(**a), _record(results=other, **b),
                                 [])
                self.assert_pair(_record(config=a),
                                 _record(config=b, results=other), [])
                self.assert_pair(_record(**b), _record(results=other, **b),
                                 ["EVAL-008"])

    def test_setting_beside_a_score(self):
        def record(score, extra):
            return _record(results={"boolq": dict(extra, acc=score)})

        for x, y in (({"num_fewshot": 0}, {"num_fewshot": 5}),
                     ({"limit": 5}, {"limit": 50}), ({"seed": 1}, {"seed": 2}),
                     ({"seeds": [1]}, {"seeds": [2]}),
                     ({"temperature": 0}, {"temperature": 1}),
                     ({"version": 1}, {"version": 2}),
                     ({"cot": True}, {"cot": False}),
                     ({"config": {"beams": 1}}, {"config": {"beams": 2}})):
            self.assert_pair(record(0.7, x), record(0.9, y), [])
            self.assert_pair(record(0.7, x), record(0.9, x), ["EVAL-008"])
        for x, y in (({"runtime": 10.5}, {"runtime": 12.5}),
                     ({"ci": [0.6, 0.8]}, {"ci": [0.8, 1.0]}),
                     ({"error": None}, {"error": "boom"})):
            ids = ["EVAL-014"] if y.get("error") else []
            self.assert_pair(record(0.7, x), record(0.9, y),
                             sorted(["EVAL-008"] + ids))

    def test_setting_in_a_block_of_scores_without_tasks(self):
        def record(**metrics):
            return _record(results=None, metrics=metrics)

        a = record(acc=0.7, num_fewshot=5, split="dev", runtime=3.5)
        self.assert_pair(a, record(
            acc=0.7, num_fewshot=5, split="dev", runtime=9.5), [])
        self.assert_pair(a, record(
            acc=0.9, num_fewshot=5, split="dev", runtime=9.5), ["EVAL-008"])
        self.assert_pair(a, record(acc=0.9, num_fewshot=0, split="dev"), [])
        self.assert_pair(a, record(acc=0.9, num_fewshot=5, split="test"), [])

    def test_number_that_only_its_entry_names(self):
        def record(score, block="metrics", wrap=float, **fields):
            return _record(**dict({"results": None}, **fields, **{
                block: {k: wrap(v) for k, v in score.items()}}))

        def assert_scores(a, b, expected, **how):
            self.assert_pair(record(a, **how), record(b, **how), expected)

        # Two correct repeats of one run. Neither a run time nor a price or
        # a setting is a score, whatever the harness calls it.
        for how in ({}, {"block": "results"},
                    {"wrap": lambda v: {"value": v}},
                    # Read as the layout of lm-eval-harness.
                    {"block": "results", "config": {},
                     "versions": {"torch": 2}}):
            for name in ("latency", "eval_runtime", "cost_usd", "k",
                         "eval_samples_per_second", "total_tokens"):
                assert_scores({"accuracy": 0.8, name: 12.1},
                              {"accuracy": 0.8, name: 12.4}, [], **how)
            for name in ("accuracy", "acc,none"):
                assert_scores({name: 0.8, "latency": 12.1},
                              {name: 0.7, "latency": 12.4}, ["EVAL-008"],
                              **how)
            # The name of a task has to be known.
            assert_scores({"boolq": 0.8}, {"boolq": 0.7}, [], **how)
            for named in ({"tasks": ["boolq"]},
                          {"config": {"task_list": ["boolq"]}},
                          {"configs": {"boolq": {}}},
                          {"versions": {"boolq": 1}}):
                assert_scores({"boolq": 0.8, "latency": 12.1},
                              {"boolq": 0.7, "latency": 12.4}, ["EVAL-008"],
                              **dict(how, **named))

    def test_file_with_hashes_beside_one_without(self):
        a, b = self.pair("lm_eval_run/results_" + _TIME + ".json",
                         "gsm8k", "exact_match,strict-match")
        a["task_hashes"] = {"gsm8k": "aa", "arc_challenge": "bb"}
        self.assert_compared(a, b, [(("task_hashes",), {})], [])
        a["task_hashes"] = {}
        self.assert_compared(a, b, [(("task_hashes",), {})], ["EVAL-008"])

    def test_list_that_was_not_read(self):
        for name in ("tasks", "results"):
            def record(task, score):
                return _record(**dict({"results": None}, metrics={
                    "acc": score}, **{name: [{"name": task}]}))

            self.assert_pair(record("boolq", 0.7), record("arc", 0.9), [])
            self.assert_pair(record("boolq", 0.7), record("boolq", 0.9),
                             ["EVAL-008"])

    def test_texts_of_many_groups_are_shared(self):
        names = ["t%d" % i for i in range(50)]
        groups = ["g%d" % i for i in range(20)]
        body = {"acc,none": 0.5}
        rec = layouts.normalize({
            "results": dict.fromkeys(names + groups, body),
            "groups": dict.fromkeys(groups, body),
            "configs": {t: {"doc_to_text": "Q"} for t in names},
            "config": {}}, layouts.LM_EVAL, 1)
        self.assertEqual(rec.groups, frozenset(groups))
        for texts in zip(*[rec.task_setup[g] for g in groups]):
            self.assertEqual(len(set(map(id, texts))), 1)


class FewShotBetweenRecords(CorpusTest):
    def test_one_task_with_two_counts(self):
        self.write("a.json", _record(num_fewshot=5))
        self.write("b.json", _record(num_fewshot=0, model="org/n"))
        r = self.scan_dir()
        self.assertEqual((r["ids"], r["rc"]), (["EVAL-004"], 2))
        self.assertIn("boolq 0 here, 5 there", r["findings"][0]["message"])
        self.assertEqual(self.scan_dir("--disable", "EVAL-004")["ids"], [])

    def test_one_record_for_each_task(self):
        def line(task, count):
            return {"model": "org/m", "revision": "abc", "seed": 1,
                    "task": task, "num_fewshot": count,
                    "metrics": {"accuracy": 0.5}}
        p = self.write("r.jsonl", line("gsm8k", 5), line("arc", 25))
        self.assertEqual(self.scan(p)["ids"], [])
        p = self.write("r.jsonl", line("gsm8k", 5), line("gsm8k", 8))
        self.assertEqual(self.scan(p)["ids"], ["EVAL-004"])

    def test_absent_count_is_not_compared(self):
        self.write("a.json", _record(num_fewshot=5))
        self.write("b.json", _record(model="org/n"))
        self.assertEqual(self.scan_dir()["ids"], [])


class NullBesideAValue(CorpusTest):
    def test_null_does_not_hide_the_config(self):
        p = self.write("r.json", _record(limit=None, config={"limit": 5}))
        self.assertEqual(self.scan(p)["ids"], ["EVAL-003"])
        p = self.write("r.json", _record(
            bootstrap_iters=None, config={"bootstrap_iters": 1000},
            results={"boolq": {"acc": 0.7, "acc_stderr": 0.01}}))
        self.assertEqual(self.scan(p)["ids"], [])


class SamplingInTheLog(CorpusTest):
    """The options of a question are at arguments.gen_args_0.arg_1."""

    def run_folder(self, gen_kwargs, options, time=_TIME) -> list:
        with open(os.path.join(_EXAMPLES, "lm_eval_run",
                               "results_" + _TIME + ".json"),
                  encoding="utf-8") as f:
            result = json.load(f)
        result["config"]["gen_kwargs"] = gen_kwargs
        self.write("results_" + _TIME + ".json", result)
        self.write("samples_gsm8k_" + time + ".jsonl", *[
            {"doc_id": i, "resps": [["4"]], "filtered_resps": ["4"],
             "arguments": {"gen_args_0": {"arg_0": "2 + 2 = ?",
                                          "arg_1": options}}}
            for i in range(3)])
        return self.scan_dir()["ids"]

    def test_dropped_option(self):
        seen = {"until": ["Question:"], "temperature": 0.7}
        for declared in ("temperature=0.7,top_k=50",
                         "temperature=0.7 top_k=50",
                         {"temperature": 0.7, "top_k": 50}):
            with self.subTest(declared=declared):
                self.assertEqual(self.run_folder(declared, seen),
                                 ["EVAL-007"])

    def test_option_that_arrived(self):
        self.assertEqual(self.run_folder("top_k=50", {"top_k": 50}), [])

    def test_log_of_another_run(self):
        self.assertEqual(self.run_folder(
            "top_k=50", {"until": []}, time="2026-12-02T10-00-00"), [])

    def test_task_that_logs_no_options(self):
        self.assertEqual(self.run_folder("top_k=50", " an answer"), [])


class NumericTimestamps(CorpusTest):
    NOW = 1798761600.0  # 2027-01-01T00:00:00Z

    def ids_at(self, timestamp, *flags) -> list:
        p = self.write("t.json", _record(timestamp=timestamp))
        clock = SimpleNamespace(time=lambda: self.NOW)
        with mock.patch("evalrunlint.types.time", clock):
            return self.scan(*flags, p)["ids"]

    def test_against_the_clock(self):
        day = 86400
        self.assertEqual(self.ids_at(self.NOW - day), [])
        self.assertEqual(self.ids_at(self.NOW + day / 2), [])
        self.assertEqual(self.ids_at(self.NOW + 2 * day), ["EVAL-009"])

    def test_milliseconds(self):
        self.assertEqual(self.ids_at(int(self.NOW) * 1000), [])
        self.assertEqual(self.ids_at(int(self.NOW) * 10 ** 9), [])
        self.assertEqual(self.ids_at(4102444800000), ["EVAL-009"])

    def test_hostile_numbers(self):
        for text in (float("inf"), 10 ** 400, 1e300):
            self.assertEqual(self.ids_at(text), ["EVAL-009"])
        for text in (float("nan"), -1.0, 0, True):
            self.assertEqual(self.ids_at(text), [])

    def test_current_year_replaces_the_clock(self):
        # 2027-06-01, with the clock at the start of 2027
        self.assertEqual(self.ids_at(1811808000), ["EVAL-009"])
        self.assertEqual(
            self.ids_at(1811808000, "--current-year", "2027"), [])
        self.assertEqual(
            self.ids_at(1811808000, "--current-year", "2026"), ["EVAL-009"])

    def test_date_written_as_one_number(self):
        for number in (20270101, 2027010100, 202701010000, 20270101000000,
                       20270101000000.0, 20270101000000123,
                       20270101000000123456):
            with self.subTest(number=number):
                self.assertEqual(self.ids_at(number), [])
        p = self.write("t.json", _record(timestamp=20310501101500))
        r = self.scan(p, "--current-year", "2030")
        self.assertEqual(r["ids"], ["EVAL-009"])
        self.assertIn("(2031-05-01)", r["findings"][0]["message"])
        # Seconds in the year 2030, not a date in the year 1898.
        self.assertEqual(self.ids_at(1898123112), ["EVAL-009"])

    def test_text_that_only_looks_like_a_year(self):
        # str.isdigit accepts superscripts, which int refuses.
        self.assertEqual(self.ids_at(chr(0xB2) * 4 + "-01"), [])

    def test_time_since_the_machine_started(self):
        # The harnesses write start_time and end_time in this form.
        p = self.write("t.json", _record(start_time=620979.8))
        self.assertEqual(self.scan(p)["ids"], [])


if __name__ == "__main__":
    unittest.main()
