"""Each documented layout is recognised and read by its own key names.

The records are written by hand from the public key names. One fixture for
each layout lies in ``examples/``; the tests change copies of it.
"""

from __future__ import annotations

import copy
import json
import os
import unittest

from tests.support import rule_ids, scan_string

from evalrunlint.layouts import compare_tasks, detect, normalize, parse_file
from evalrunlint.types import Options


_EXAMPLES = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "examples")
_SHA = "0f3bd4ad1e9d8e1f2a3b4c5d6e7f8091a2b3c4d5"


def _example(*parts: str) -> dict:
    with open(os.path.join(_EXAMPLES, *parts), encoding="utf-8") as f:
        return json.load(f)


_LM_EVAL = _example("lm_eval_run", "results_2026-12-01T10-00-00.json")
_LIGHTEVAL = _example("lighteval_results.json")

_SAMPLE = {"doc_id": 0, "doc": {}, "resps": [], "filtered_resps": []}


def _ids(obj: dict, **options) -> tuple:
    options.setdefault("include_info", True)
    return rule_ids(scan_string(json.dumps(obj), Options(**options)))


def _message(obj: dict, rule_id: str) -> str:
    found = [f.message for f in scan_string(json.dumps(obj))
             if f.rule_id == rule_id]
    assert len(found) == 1, found
    return found[0]


class Detect(unittest.TestCase):
    def test_each_layout(self):
        for expected, obj in (
            ("lm_eval", _LM_EVAL),
            ("lm_eval", {"results": {}, "config": {}, "versions": {}}),
            ("lighteval", _LIGHTEVAL),
            ("lm_eval_sample", _SAMPLE),
            ("generic", {"results": {"boolq": {"acc": 0.7}}}),
            ("generic", {"task_results": {}}),
            ("generic", {"scores": {}}),
            ("generic", {"metrics": {}}),
            ("generic", {"model": "org/m"}),
            ("other", {"name": "x", "version": "1.0.0"}),
            ("other", {"model": None}),
            ("other", {"results": [1, 2]}),
            ("other", [1]),
            ("other", 5),
            ("other", None),
        ):
            with self.subTest(expected=expected, obj=str(obj)[:60]):
                self.assertEqual(detect(obj), expected)

    def test_question_with_results_is_not_a_log_line(self):
        self.assertEqual(
            detect(dict(_SAMPLE, results={"boolq": {"acc": 1}})), "generic")

    def test_normalize_names_the_layout(self):
        rec = normalize(_LM_EVAL, "lm_eval", 7)
        self.assertEqual(rec.layout, "lm_eval")
        self.assertEqual(rec.source_line, 7)
        self.assertEqual(rec.scores[("gsm8k", "exact_match",
                                     "strict-match")], 0.41)
        self.assertEqual(rec.sample_counts["gsm8k"], (1319, 1319))
        self.assertNotIn(("gsm8k", "exact_match_stderr", "strict-match"),
                         rec.scores)


class LmEval(unittest.TestCase):
    def setUp(self):
        self.rec = copy.deepcopy(_LM_EVAL)
        self.config = self.rec["config"]

    def test_example_is_healthy(self):
        self.assertEqual(_ids(self.rec, include_info=False), ())

    def test_commit_beside_model_revision_main(self):
        self.assertEqual(self.config["model_revision"], "main")
        self.assertNotIn("EVAL-002", _ids(self.rec))

    def test_commit_only_in_model_args(self):
        self.config.update(
            model_sha="", model_args="pretrained=org/m,revision=" + _SHA)
        self.assertNotIn("EVAL-002", _ids(self.rec))

    def test_commit_in_model_args_with_spaces_or_as_object(self):
        for args in ("pretrained=org/m revision=" + _SHA + " dtype=float16",
                     {"pretrained": "org/m", "revision": _SHA}):
            with self.subTest(args=args):
                self.config.update(model_sha="", model_args=args)
                self.assertNotIn("EVAL-002", _ids(self.rec))

    def test_commit_only_in_model_revision(self):
        self.config.update(model_sha="", model_args="pretrained=org/m",
                           model_revision=_SHA)
        self.assertNotIn("EVAL-002", _ids(self.rec))

    def test_branch_without_a_commit(self):
        for args in ("pretrained=org/m,revision=main",
                     "pretrained=org/m,revision=None",
                     {"pretrained": "org/m", "revision": None}):
            with self.subTest(args=args):
                self.config.update(model_sha="", model_args=args)
                self.assertIn("EVAL-002", _ids(self.rec))

    def test_backend_is_not_a_model(self):
        del self.rec["model_name"]
        self.config["model_args"] = "dtype=bfloat16"
        self.assertIn("EVAL-001", _ids(self.rec))
        for args in ("pretrained=org/m", "path=/models/x.nemo",
                     "model_id=org/m"):
            with self.subTest(args=args):
                self.config["model_args"] = args
                self.assertNotIn("EVAL-001", _ids(self.rec))

    def test_different_counts_for_different_tasks(self):
        ids = _ids(self.rec)
        self.assertNotIn("EVAL-004", ids)
        self.assertIn("EVAL-016", ids)
        self.assertIn("25 for arc_challenge", _message(self.rec, "EVAL-016"))

    def test_two_counts_for_one_task(self):
        self.rec["n-shot"]["gsm8k"] = 8
        message = _message(self.rec, "EVAL-004")
        self.assertIn("configs.gsm8k.num_fewshot=5", message)
        self.assertIn("n-shot.gsm8k=8", message)

    def test_count_given_for_the_whole_run(self):
        # As an option it replaces the count of every task but a zero.
        gsm8k, arc = (self.rec["configs"][t]
                      for t in ("gsm8k", "arc_challenge"))
        for block in (self.rec, self.config):
            block["num_fewshot"] = 25
            message = _message(self.rec, "EVAL-004")
            self.assertIn("num_fewshot=25) is not that of its tasks: gsm8k 5",
                          message)
            self.assertNotIn("arc_challenge", message)
            block["num_fewshot"] = None
        self.config["num_fewshot"] = 5
        for task in (gsm8k, arc):
            task["num_fewshot"] = 0
        self.rec["n-shot"] = {"gsm8k": 0, "arc_challenge": 0}
        self.assertNotIn("EVAL-004", _ids(self.rec))
        self.assertIn("0 for arc_challenge, gsm8k; 5 for the run as a whole",
                      _message(self.rec, "EVAL-016"))
        # Examples written into the prompt stay there.
        gsm8k["metadata"] = {"num_fewshot": 4}
        self.rec["n-shot"]["gsm8k"] = 4
        self.assertNotIn("EVAL-004", _ids(self.rec))

    def test_thinking_among_the_model_arguments(self):
        self.config["model_args"] += ",enable_thinking=True"
        self.assertIn("arc_challenge", _message(self.rec, "EVAL-013"))

    def test_null_count_is_not_compared(self):
        self.rec["configs"]["gsm8k"]["num_fewshot"] = None
        self.assertNotIn("EVAL-004", _ids(self.rec))

    def test_examples_written_into_the_prompt(self):
        # The task guide documents metadata.num_fewshot for such tasks; the
        # harness reports that number as n-shot.
        task = self.rec["configs"]["gsm8k"]
        task.update(num_fewshot=0, metadata={"version": 1, "num_fewshot": 5})
        self.assertNotIn("EVAL-004", _ids(self.rec))
        self.assertIn("5 for gsm8k", _message(self.rec, "EVAL-016"))
        # It explains only its own number.
        self.rec["n-shot"]["gsm8k"] = 8
        self.assertIn("EVAL-004", _ids(self.rec))
        self.rec["n-shot"]["gsm8k"] = 0
        self.assertIn("0 for gsm8k", _message(self.rec, "EVAL-016"))
        del self.rec["n-shot"]
        self.assertIn("5 for gsm8k", _message(self.rec, "EVAL-016"))

    def test_group_is_not_a_task(self):
        self.rec["group_subtasks"]["suite"] = ["gsm8k"]
        self.rec["n-shot"] = {"gsm8k": 5, "suite": 0}
        del self.rec["configs"]["arc_challenge"]
        self.assertNotIn("EVAL-016", _ids(self.rec))

    def test_fewer_questions_than_the_task_has(self):
        self.rec["n-samples"]["gsm8k"]["effective"] = 20
        self.assertIsNone(self.config["limit"])
        self.assertIn("gsm8k 20 of 1319", _message(self.rec, "EVAL-003"))

    def test_limit(self):
        self.config["limit"] = 10
        self.assertIn("limit=10", _message(self.rec, "EVAL-003"))

    def test_limit_that_no_task_reaches(self):
        self.config["limit"] = 5000
        self.assertNotIn("EVAL-003", _ids(self.rec))
        del self.rec["n-samples"]
        self.assertIn("EVAL-003", _ids(self.rec))

    def test_limit_that_is_not_one_number(self):
        for limit in ("10%", [5], {"gsm8k": 50, "arc_challenge": None}):
            with self.subTest(limit=limit):
                self.config["limit"] = limit
                message = _message(self.rec, "EVAL-003")
                self.assertIn("may be from a partial run", message)
                self.assertIn("could not be read: limit=" + str(limit),
                              message)
        for limit in ("None", "all", "", [], {"gsm8k": None}, -1, "-1"):
            with self.subTest(limit=limit):
                self.config["limit"] = limit
                self.assertNotIn("EVAL-003", _ids(self.rec))

    def test_seeds_and_harness_version(self):
        ids = _ids(self.rec)
        self.assertNotIn("EVAL-005", ids)
        self.assertNotIn("EVAL-015", ids)
        for k in ("random_seed", "numpy_seed", "torch_seed"):
            self.config[k] = None
        self.assertNotIn("EVAL-005", _ids(self.rec))
        self.config["fewshot_seed"] = None
        self.assertIn("EVAL-005", _ids(self.rec))

    def test_error_bar_without_resampling(self):
        self.config["bootstrap_iters"] = 0
        self.assertIn("EVAL-010", _ids(self.rec))
        for body in self.rec["results"].values():
            for k in body:
                if "stderr" in k:
                    body[k] = "N/A"
        self.assertNotIn("EVAL-010", _ids(self.rec))

    def test_unrecorded_resampling_is_not_zero(self):
        del self.config["bootstrap_iters"]
        self.assertNotIn("EVAL-010", _ids(self.rec))


class LightEval(unittest.TestCase):
    def setUp(self):
        self.rec = copy.deepcopy(_LIGHTEVAL)
        self.general = self.rec["config_general"]

    def test_example(self):
        ids = _ids(self.rec)
        self.assertEqual(sorted(ids), ["EVAL-003", "EVAL-005"])
        self.assertIn("1 of 1319", _message(self.rec, "EVAL-003"))

    def test_full_run(self):
        self.general["max_samples"] = None
        task = self.rec["config_tasks"]["lighteval|gsm8k"]
        task["effective_num_docs"] = 1319
        self.assertNotIn("EVAL-003", _ids(self.rec))

    def test_negative_counts_mean_not_recorded(self):
        task = self.rec["config_tasks"]["lighteval|gsm8k"]
        task.update(original_num_docs=100, effective_num_docs=-1)
        self.general["max_samples"] = None
        self.assertNotIn("EVAL-003", _ids(self.rec))
        self.general["max_samples"] = 100
        self.assertIn("EVAL-003", _ids(self.rec))

    def test_missing_commit_and_model(self):
        self.general["model_sha"] = ""
        self.assertIn("EVAL-002", _ids(self.rec))
        self.general["model_name"] = ""
        self.assertIn("EVAL-001", _ids(self.rec))

    def test_model_config_block(self):
        # Published files since 2025 have no model_sha. They describe the
        # model in config_general.model_config, seed included.
        del self.general["model_sha"], self.general["model_name"]
        self.general["lighteval_sha"] = "?"
        model = self.general["model_config"] = {
            "model_name": "org/m", "revision": _SHA, "seed": 1234,
            "generation_parameters": {"temperature": 0, "seed": None}}
        ids = _ids(self.rec)
        for rule_id in ("EVAL-001", "EVAL-002", "EVAL-005"):
            self.assertNotIn(rule_id, ids)
        self.assertIn("EVAL-015", ids)
        rec = normalize(self.rec, "lighteval", 1)
        self.assertEqual(rec.sampling_declared, {"temperature": 0})
        model["revision"] = "main"
        self.assertIn("EVAL-002", _ids(self.rec))
        self.general["model_sha"] = _SHA
        self.assertNotIn("EVAL-002", _ids(self.rec))

    def test_seed_among_the_generation_parameters(self):
        self.general["generation_parameters"] = {"seed": 42, "top_k": None}
        self.assertNotIn("EVAL-005", _ids(self.rec))

    def test_score_beside_an_error(self):
        self.rec["results"]["gsm8k|0"]["error"] = "Traceback"
        self.assertIn("gsm8k|0", _message(self.rec, "EVAL-014"))
        self.rec["results"]["gsm8k|0"]["error"] = None
        self.assertNotIn("EVAL-014", _ids(self.rec))
        self.rec["error"] = "Traceback"
        self.assertIn("EVAL-014", _ids(self.rec))

    def test_score_of_any_name_beside_an_error(self):
        for name in ("extractive_match", "loglikelihood_acc", "qem", "mc2",
                     "prompt_level_strict_acc", "bleu", "maj@4"):
            with self.subTest(name=name):
                body = {name: 0.5, "error": "Traceback"}
                self.rec["results"] = {"lighteval|gsm8k|0": body}
                self.assertIn("EVAL-014", _ids(self.rec))
                lm_eval = copy.deepcopy(_LM_EVAL)
                lm_eval["results"]["gsm8k"] = {
                    name + ",none": 0.5, "error": "Traceback"}
                self.assertIn("EVAL-014", _ids(lm_eval))
        for name in (name + "_stderr", "n_samples", "seed", "runtime"):
            with self.subTest(name=name):
                self.rec["results"] = {"lighteval|gsm8k|0": {
                    name: 5, "error": "Traceback"}}
                self.assertNotIn("EVAL-014", _ids(self.rec))

    def test_entry_without_a_value(self):
        self.rec["config_tasks"]["lighteval|boolq"] = {}
        for entry in (None, {}, {"em": None}, {"error": "Traceback"}):
            with self.subTest(entry=entry):
                self.rec["results"]["lighteval|boolq|0"] = entry
                self.assertIn("missing: lighteval|boolq",
                              _message(self.rec, "EVAL-012"))

    def test_thinking_on_a_multiple_choice_task(self):
        self.rec["results"]["lighteval|mmlu:anatomy|0"] = {"acc": 0.5}
        model = self.general["model_config"] = {"generation_parameters": {}}
        self.assertNotIn("EVAL-013", _ids(self.rec))
        for block in (self.general, model, model["generation_parameters"]):
            block["enable_thinking"] = True
            self.assertIn("mmlu:anatomy", _message(self.rec, "EVAL-013"))
            block["enable_thinking"] = False
            self.assertNotIn("EVAL-013", _ids(self.rec))
            del block["enable_thinking"]

    def test_task_without_a_result(self):
        self.rec["config_tasks"]["lighteval|boolq"] = {}
        message = _message(self.rec, "EVAL-012")
        self.assertIn("declared 2 tasks, reported 1; missing: lighteval|boolq",
                      message)

    def test_spelling_of_the_tasks(self):
        for configured, reported, missing in (
            (["lighteval|gsm8k"], ["lighteval|gsm8k|5"], 0),
            (["lighteval|gsm8k"], ["gsm8k|5"], 0),
            (["gsm8k"], ["lighteval|gsm8k|5|0"], 0),
            (["gsm8k|5"], ["gsm8k|5"], 0),
            (["a|arc:challenge"], ["a|arc:challenge|25", "all"], 0),
            (["a|mmlu"], ["a|mmlu:law|5", "a|mmlu:_average|5"], 0),
            (["a|gsm8k"], ["a|gsm8k|0", "a|gsm8k|5"], 0),
            (["a|gsm8k", "b|gsm8k"], ["b|gsm8k|0", "a|gsm8k|0"], 0),
            (["a|gsm8k", "b|gsm8k"], ["gsm8k|0"], 0),
            (["a|gsm8k", "b|gsm8k"], ["a|gsm8k|0", "a|gsm8k|5"], 1),
            (["a|gsm8k|0", "a|gsm8k|5"], ["a|gsm8k|0"], 1),
            (["a|mmlu:law", "a|mmlu:art"], ["mmlu:law|5"], 1),
            (["a|gsm8k"], ["b|gsm8k|5"], 1),
            (["a|gsm8k", "b|gsm8k"], ["a|gsm8k|5", "c|gsm8k|5"], 1),
            (["a|mmlu"], ["b|mmlu:law|5"], 1),
            (["a|mmlu"], ["mmlu:law|5"], 0),
            (["mmlu"], ["b|mmlu:law|5"], 0),
            (["a|mmlu", "a|mmlu:law"], ["a|mmlu:law|5"], 1),
            (["a|gsm8k", "a|boolq"], ["all"], 2),
        ):
            with self.subTest(configured=configured, reported=reported):
                self.rec["config_tasks"] = dict.fromkeys(configured, {})
                self.rec["results"] = {t: {"em": 0.5} for t in reported}
                rec = normalize(self.rec, "lighteval", 1)
                declared, without = compare_tasks(rec)
                self.assertEqual((declared, len(without)),
                                 (configured, missing))
                self.assertEqual("EVAL-012" in _ids(self.rec), missing > 0)


class ScoreNames(unittest.TestCase):
    def _record(self, body: dict) -> dict:
        return {"model": "org/m", "revision": "abc123", "seed": 1,
                "bootstrap_iters": 0, "results": {"boolq": body}}

    def test_metric_and_filter(self):
        ids = _ids(self._record({"acc,none": 0.7, "acc_stderr,none": 0.01,
                                 "error": "backend 500"}))
        self.assertIn("EVAL-014", ids)
        self.assertIn("EVAL-010", ids)

    def test_text_is_not_a_score(self):
        ids = _ids(self._record({"acc,none": "N/A", "acc_stderr,none": "N/A",
                                 "error": "backend 500"}))
        self.assertNotIn("EVAL-014", ids)
        self.assertNotIn("EVAL-010", ids)

    def test_interval_given_as_a_pair(self):
        self.assertIn("EVAL-010", _ids(self._record(
            {"acc": 0.7, "confidence_interval": [0.6, 0.8]})))


class Parsing(unittest.TestCase):
    GOOD = json.dumps({"model": "org/m", "results": {"boolq": {"acc": 0.7}}},
                      ensure_ascii=False)

    def test_array_items_keep_their_repeated_keys(self):
        twice = ('{"model": "m", "results": {"boolq": {"acc": 0.7},'
                 ' "boolq": {"acc": 0.9}}}')
        parsed = parse_file("[" + self.GOOD + "," + twice + "]")
        self.assertEqual(parsed.records[0].repeated_keys, [])
        self.assertEqual(parsed.records[1].repeated_keys, [
            (("results", "boolq"), [{"acc": 0.7}, {"acc": 0.9}])])

    def test_unicode_line_separator_does_not_end_a_line(self):
        # JSON allows these characters inside a string as they are.
        for cp in (0x85, 0x2028, 0x2029):
            line = self.GOOD.replace("org/m", "org/m" + chr(cp))
            parsed = parse_file(line + "\n" + line + "\n", "r.jsonl")
            self.assertEqual(parsed.problems, [])
            self.assertEqual(len(parsed.records), 2)

    def test_windows_line_ends_and_blank_lines(self):
        parsed = parse_file("\r\n" + self.GOOD + "\r\n\r\n" + self.GOOD)
        self.assertEqual(parsed.problems, [])
        self.assertEqual([r.source_line for r in parsed.records], [2, 4])

    def test_damaged_document_is_not_taken_for_lines(self):
        text = json.dumps(_LM_EVAL, indent=2)
        parsed = parse_file(text[:len(text) // 2], "results.json")
        self.assertEqual(len(parsed.problems), 1)
        self.assertIn("could not parse", parsed.problems[0][1])

    def test_damaged_first_line(self):
        parsed = parse_file('{"model": \n' + self.GOOD, "r.jsonl")
        self.assertEqual(len(parsed.records), 1)
        self.assertIn("1 of 2 lines", parsed.problems[0][1])

    def test_number_too_long_for_the_interpreter(self):
        # Some Python versions refuse to convert it; none may crash.
        parse_file('{"model": "m", "limit": ' + "9" * 5000 + "}")


if __name__ == "__main__":
    unittest.main()
