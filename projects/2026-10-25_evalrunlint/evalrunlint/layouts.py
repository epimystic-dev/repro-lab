"""Recognise the layout of a result file and read its records.

``detect`` names the layout of one JSON value:

  - ``lm_eval``: a result file of lm-evaluation-harness;
  - ``lighteval``: a result file of LightEval;
  - ``lm_eval_sample``: one line of a per-question log that
    lm-evaluation-harness writes beside its result file;
  - ``generic``: anything else that has scores or names a model;
  - ``other``: none of these.

``normalize`` turns the value into the record that the rules walk.
``parse_file`` reads a whole file, JSON or JSON Lines, and says what in it
could not be read, so that no part of a damaged file disappears silently.

Public spec sources paraphrased (never vendored):

  - LightEval documentation, "Saving and Reading Results", which prints
    an example of a result file.
  - Published lm-evaluation-harness and LightEval result files, and
    per-question logs of the former, for the key names only.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from . import _jsonguard
from .parser import (
    _MODEL_ARGS_FIELDS, _MODEL_ARGS_NAMES, _MODEL_FIELDS, _RESULT_BLOCKS,
    _SAMPLING_FIELDS, TASK_BLOCKS, HarnessRecord, _coerce_model_args,
    _collect_results, _collect_seeds, _collect_timestamps, _extract_revision,
    _first_present, as_dict, as_text, bare_task, collect_counts,
    collect_errors, collect_groups, collect_scores, collect_settings,
    collect_task_setup, collect_thinking, holds_value, normalize_record,
    unread_fields, without_count, without_run_fields,
)


LM_EVAL = "lm_eval"
LIGHTEVAL = "lighteval"
LM_EVAL_SAMPLE = "lm_eval_sample"
GENERIC = "generic"
OTHER = "other"


def detect(obj: Any) -> str:
    """Name the layout of one JSON value."""
    if not isinstance(obj, dict):
        return OTHER
    if isinstance(obj.get("results"), dict):
        if isinstance(obj.get("config"), dict) and any(
                k in obj for k in ("configs", "versions", "n-shot",
                                   "n-samples")):
            return LM_EVAL
        if isinstance(obj.get("config_general"), dict):
            return LIGHTEVAL
    if ("doc_id" in obj and "results" not in obj
            and ("resps" in obj or "filtered_resps" in obj)):
        return LM_EVAL_SAMPLE
    if (any(isinstance(obj.get(k), dict) for k in _RESULT_BLOCKS)
            or _first_present(obj, _MODEL_FIELDS + _MODEL_ARGS_FIELDS)):
        return GENERIC
    return OTHER


def normalize(obj: Dict[str, Any], layout: str, line: int) -> HarnessRecord:
    """Turn a value of a known layout into a record."""
    if layout == LM_EVAL:
        rec = _lm_eval(obj, line)
    elif layout == LIGHTEVAL:
        rec = _lighteval(obj, line)
    elif layout == LM_EVAL_SAMPLE:
        rec = HarnessRecord(
            source_line=line, requests_sampling_seen=_question_options(obj))
    else:
        rec = normalize_record(obj, line)
        rec.settings = collect_settings(obj)
        rec.task_setup = collect_task_setup(rec, *[
            obj.get(k) for k in TASK_BLOCKS])
        rec.other = unread_fields(obj)
    rec.layout = layout
    return rec


# Blocks of lm-eval-harness that say of each task what came out, not how it
# was set up. The members of a group are compared with its average only.
_LM_EVAL_RESULTS = ("results", "groups", "samples", "higher_is_better",
                    "group_subtasks")


def _lm_eval(obj: Dict[str, Any], line: int) -> HarnessRecord:
    rec = normalize_record(obj, line)
    cfg = rec.config
    # ``config.model`` is the backend, such as ``hf``, not the model.
    rec.model = None
    for source, names in ((obj, ("model_name",) + _MODEL_FIELDS),
                          (rec.model_args_dict, _MODEL_ARGS_NAMES)):
        key = _first_present(source, names)
        if key is not None:
            rec.model = str(source[key])
            break
    if cfg.get("limit") is not None:
        rec.limit = cfg["limit"]
    rec.sampling_declared.update(
        _sampling(_coerce_model_args(cfg.get("gen_kwargs"))))
    # Beside ``config``, an object with the name of a task in it holds one
    # entry per task. ``pretty_env_info`` describes the computer, down to its
    # clock rate of the moment.
    tasks = set(rec.tasks_reported + rec.tasks_declared)
    per_task = [k for k, v in obj.items() if k != "config"
                and isinstance(v, dict) and tasks.intersection(v)]
    rec.settings = collect_settings(obj, "pretty_env_info", *per_task)
    rec.task_setup = collect_task_setup(rec, *[
        obj.get(k) for k in sorted(set(TASK_BLOCKS).union(per_task))
        if k not in _LM_EVAL_RESULTS])
    return rec


# What LightEval hashes of a task before the model answers.
_LIGHTEVAL_HASHES = ("hash_examples", "hash_full_prompts",
                     "hash_input_tokens")


def _lighteval_hashes(obj: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for task, summary in as_dict(obj.get("summary_tasks")).items():
        hashes = as_dict(as_dict(summary).get("hashes"))
        out[task] = {k: hashes.get(k) for k in _LIGHTEVAL_HASHES}
    return out


def _lighteval_settings(obj: Dict[str, Any]) -> str:
    """Everything in the file beside what is compared for each task."""
    general = without_run_fields(obj["config_general"])
    if isinstance(general.get("model_config"), dict):
        # Where the model is stored says nothing about the run.
        general["model_config"] = {
            k: v for k, v in general["model_config"].items()
            if k != "cache_dir"}
    return as_text([general, without_run_fields({
        k: v for k, v in obj.items()
        if k != "config_general" and not k.startswith("summary_")
        and not (isinstance(v, dict)
                 and k in ("results", "versions", "config_tasks"))})])


def _lighteval(obj: Dict[str, Any], line: int) -> HarnessRecord:
    cfg = obj["config_general"]
    # Files since 2025 describe the model in a block of its own, with the
    # revision that was asked for instead of ``model_sha``.
    model = as_dict(cfg.get("model_config"))
    generation = (as_dict(cfg.get("generation_parameters"))
                  or as_dict(model.get("generation_parameters")))
    results = _collect_results(obj, "results")
    # A harness that does not know its own commit writes a question mark.
    harness = str(cfg.get("lighteval_sha") or "").strip("?") or None
    rec = HarnessRecord(
        source_line=line,
        raw=obj,
        config=cfg,
        model=str(cfg.get("model_name") or model.get("model_name")
                  or "") or None,
        revision=_extract_revision([cfg, model]),
        seed_fields=_collect_seeds(model, generation),
        sampling_declared=_sampling(generation),
        limit=cfg.get("max_samples"),
        results=results,
        scores=collect_scores(results),
        tasks_reported=list(results),
        groups=collect_groups(obj, list(results)),
        sample_counts=collect_counts(
            obj.get("config_tasks"), "original_num_docs",
            "effective_num_docs"),
        enable_thinking=collect_thinking([cfg, model, generation]),
        harness_git=harness,
        error_fields_present=collect_errors(obj, "results"),
        timestamp_fields=_collect_timestamps(cfg),
        settings=_lighteval_settings(obj),
    )
    rec.task_setup = collect_task_setup(
        rec, obj.get("config_tasks"), obj.get("versions"),
        _lighteval_hashes(obj), bare=bare_task)
    return rec


def compare_tasks(rec: HarnessRecord) -> Tuple[List[str], List[str]]:
    """The tasks that a record declares, and those of them without a result.

    An entry without any value is no result, except for a group of tasks,
    which need not have a score of its own.

    LightEval spells the name of a task differently in its two blocks. A
    result whose name is configured counts for that task only. Any other
    counts for the tasks of the same name in the same group, or in any group
    if one of the two names has none. A result for ``mmlu:anatomy`` counts
    for ``mmlu`` as well.
    """
    groups = set(as_dict(rec.raw.get("groups"))).union(
        t for t, members in as_dict(rec.raw.get("group_subtasks")).items()
        if members)
    errors = set(rec.error_fields_present)
    reported = [t for t, body in rec.results.items() if t in groups
                or holds_value({k: v for k, v in body.items()
                                if (t, k) not in errors})]
    if rec.layout != LIGHTEVAL:
        found = set(reported)
        return rec.tasks_declared, [
            t for t in rec.tasks_declared if t not in found]
    declared = list(as_dict(rec.raw.get("config_tasks")))
    missing, left = declared, reported
    for spelling in (str, without_count):
        wanted = set(map(spelling, missing))
        found = wanted.intersection(map(spelling, left))
        missing = [t for t in missing if spelling(t) not in found]
        left = [t for t in left if spelling(t) not in found]
    names = set()
    for group, task in map(_group_and_task, left):
        for name in (task, task.split(":")[0]):
            names.update([(group, name), ("any", name)])
    return declared, [
        t for t, (group, task) in zip(missing, map(_group_and_task, missing))
        if names.isdisjoint([(group, task), ("", task)] if group
                            else [("any", task)])]


def _group_and_task(name: str) -> Tuple[str, str]:
    group, _, task = without_count(name).rpartition("|")
    return group, task


def _sampling(options: Dict[str, Any]) -> Dict[str, Any]:
    """The sampling options that carry a value."""
    return {k: options[k] for k in _SAMPLING_FIELDS
            if options.get(k) not in (None, "")}


def _question_options(obj: Dict[str, Any]) -> Dict[str, Any]:
    """The generation options logged with one question.

    A generation task logs ``arguments.gen_args_<n>`` with the prompt as
    ``arg_0`` and the options as ``arg_1``. Other tasks log no options.
    """
    out: Dict[str, Any] = {}
    for call in as_dict(obj.get("arguments")).values():
        out.update(as_dict(as_dict(call).get("arg_1")))
    return out


@dataclass
class ParsedFile:
    """What one file holds, and what in it could not be read."""

    path: str = ""
    # Name of the layout; None if nothing could be read.
    layout: Optional[str] = None
    records: List[HarnessRecord] = field(default_factory=list)
    # Every value read, records or not.
    values: int = 0
    # Lines of a per-question log, and every option seen in them.
    questions: int = 0
    question_options: Dict[str, Any] = field(default_factory=dict)
    # One sentence for each thing that went wrong, with its line.
    problems: List[Tuple[int, str]] = field(default_factory=list)

    @property
    def foreign(self) -> bool:
        """The file could be read, and nothing in it is about a run."""
        return self.layout == OTHER and not self.problems


def _load(text: str) -> Tuple[Any, List[Tuple[Tuple[str, ...], List[Any]]]]:
    """Read JSON, and list the keys that one object holds more than once.

    ``json.loads`` keeps the last value of a repeated key and drops the
    others. The second result holds the path of each such key and all of
    its values.
    """
    repeats: Dict[int, Tuple[dict, Dict[str, List[Any]]]] = {}

    def hook(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
        out = dict(pairs)
        if len(out) != len(pairs):
            values: Dict[str, List[Any]] = {}
            for k, v in pairs:
                values.setdefault(k, []).append(v)
            # Keeping ``out`` keeps its id from being used again.
            repeats[id(out)] = (
                out, {k: v for k, v in values.items() if len(v) > 1})
        return out

    obj = _jsonguard.loads(text, object_pairs_hook=hook)
    found: List[Tuple[Tuple[str, ...], List[Any]]] = []
    todo = deque([((), obj)] if repeats else [])
    while todo:
        path, node = todo.popleft()
        if isinstance(node, list):
            todo.extend((path + (str(i),), v) for i, v in enumerate(node))
        elif isinstance(node, dict):
            repeated = repeats.get(id(node), (node, {}))[1]
            for k, v in node.items():
                if k in repeated:
                    found.append((path + (k,), repeated[k]))
                for each in repeated.get(k, [v]):
                    todo.append((path + (k,), each))
    return obj, found


def _is_json(text: str) -> bool:
    try:
        _load(text)
    except ValueError:
        return False
    return True


def parse_file(content: str, path: str = "") -> ParsedFile:
    """Read a result file: one JSON document, or one per line."""
    out = ParsedFile(path=path)
    # Not splitlines(): JSON text may hold U+2028 and the like as they are.
    lines = [(i, line.strip()) for i, line in enumerate(
        content.replace("\r\n", "\n").replace("\r", "\n").split("\n"), 1)]
    lines = [(i, line) for i, line in lines if line]
    if not lines:
        out.problems.append((0, "the file is empty"))
        return out
    error = ""
    if len(lines) == 1 or not _is_json(lines[0][1]):
        try:
            obj, repeated = _load(content)
        except ValueError as e:
            error = "could not parse result file: invalid JSON: " + str(e)
        else:
            if isinstance(obj, list):
                of_item: Dict[str, list] = {}
                for keys, each in repeated:
                    of_item.setdefault(keys[0], []).append((keys[1:], each))
                _add_all(out, [(i, item, of_item.get(str(i - 1), []))
                               for i, item in enumerate(obj, 1)], "item")
            else:
                _add_all(out, [(1, obj, repeated)], "record")
            return out
    values = []
    bad: List[int] = []
    reason = ""
    for i, line in lines:
        try:
            values.append((i,) + _load(line))
        except ValueError as e:
            if not bad:
                reason = getattr(e, "msg", str(e))
            bad.append(i)
    if error and not path.lower().endswith(".jsonl") and not any(
            isinstance(v[1], dict) and v[1] for v in values):
        # One damaged document, not a list of records.
        out.problems.append((0, error))
        return out
    _add_all(out, values, "line")
    if bad:
        out.problems.append((bad[0], "%d of %d lines are not valid JSON,"
                             " first at line %d (%s)"
                             % (len(bad), len(lines), bad[0], reason)))
    return out


def _add_all(out: ParsedFile, values: List[Tuple[int, Any, list]], unit: str
             ) -> None:
    """Add the records of a file and name its layout."""
    layouts = set()
    unknown: List[int] = []
    for i, obj, repeated in values:
        layout = detect(obj)
        layouts.add(layout)
        if layout == OTHER:
            unknown.append(i)
            continue
        rec = normalize(obj, layout, i)
        if layout == LM_EVAL_SAMPLE:
            out.questions += 1
            out.question_options.update(rec.requests_sampling_seen)
            continue
        rec.path = out.path
        rec.repeated_keys = repeated
        out.records.append(rec)
    out.values = len(values)
    if len(layouts) > 1:
        out.layout = "mixed"
    else:
        out.layout = layouts.pop() if layouts else OTHER
    if unknown and out.layout == "mixed":
        out.problems.append((unknown[0], "%d of %d %ss are in no known layout,"
                             " first at %s %d"
                             % (len(unknown), len(values), unit, unit,
                                unknown[0])))


__all__ = [
    "LM_EVAL",
    "LIGHTEVAL",
    "LM_EVAL_SAMPLE",
    "GENERIC",
    "OTHER",
    "ParsedFile",
    "compare_tasks",
    "detect",
    "normalize",
    "parse_file",
]
