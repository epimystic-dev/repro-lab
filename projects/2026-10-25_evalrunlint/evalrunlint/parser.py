"""Field reading for evaluation-harness result files.

The public harness formats share a core shape (a results map keyed by
task name, a config block, a model identifier, optional few-shot and
sampling blocks) but spell field names differently. This module holds the
normalized record that the rules walk, and ``normalize_record``, which
fills it by trying the known spellings one after the other. That is the
reading for the ``generic`` layout; ``layouts.py`` recognises the layouts
whose keys are documented and corrects the fields that mean something else
there. Nothing here contacts any registry.

Public spec sources paraphrased (never vendored):

  - lm-evaluation-harness README and configuration section, github
    EleutherAI/lm-evaluation-harness, including the ``results``,
    ``configs``, ``model``, ``model_args``, ``num_fewshot``, ``limit``,
    ``bootstrap_iters``, ``seed`` and ``git_hash`` keys.
  - LightEval configuration docs for ``sampling_params`` (``top_k``,
    ``min_p``, ``presence_penalty`` et al).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Tuple


# Field aliases: harnesses spell the same concept several ways. We walk
# the record and promote whichever one is present. Order matters: the
# first match wins.

_MODEL_FIELDS: Tuple[str, ...] = (
    "model", "model_name", "model_id", "pretrained",
)

# The same inside a model_args block.
_MODEL_ARGS_NAMES: Tuple[str, ...] = (
    "pretrained", "model", "model_name", "model_id", "path",
)

_MODEL_ARGS_FIELDS: Tuple[str, ...] = (
    "model_args", "model_kwargs",
)

_REVISION_FIELDS: Tuple[str, ...] = (
    "revision", "model_sha", "commit", "commit_hash", "revision_hash",
    "digest", "sha", "model_commit", "model_revision",
)

_SEED_FIELDS: Tuple[str, ...] = (
    "seed", "random_seed", "rng_seed", "numpy_seed", "numpy_random_seed",
    "torch_seed", "torch_random_seed", "fewshot_random_seed",
    "fewshot_seed",
    # Plural / tuple-expecting slots. EVAL-006 inspects their shape.
    "seeds", "random_seeds", "rng_seeds", "numpy_random_seeds",
)

_SAMPLING_FIELDS: Tuple[str, ...] = (
    "temperature", "top_k", "top_p", "min_p", "typical_p",
    "repetition_penalty", "presence_penalty", "frequency_penalty",
    "num_beams", "do_sample", "max_new_tokens", "max_tokens",
)

_FEWSHOT_FIELDS: Tuple[str, ...] = (
    "num_fewshot", "fewshot", "n_shot", "n_shots", "num_shots",
)

# Blocks that hold one body per task, in the order in which they are tried.
_RESULT_BLOCKS: Tuple[str, ...] = (
    "results", "task_results", "scores", "metrics",
)

# Names of the main score of a task.
MAIN_SCORES: Tuple[str, ...] = (
    "acc", "accuracy", "acc_norm", "exact_match", "pass@1", "em", "f1",
    "score", "value",
)

COUNT_FIELDS: Tuple[str, ...] = ("n_samples", "num_samples", "n", "num")

# Entries beside the tasks that average over whatever tasks were run, such as
# ``all`` or ``macro_avg``.
_AVERAGE = re.compile(r"(?:^|[^a-z])(?:all|average|avg|mean|overall|total)"
                      r"(?:[^a-z]|$)")

_HARNESS_GIT_FIELDS: Tuple[str, ...] = (
    "git_hash", "harness_git_hash", "harness_revision",
    "lm_eval_harness_version", "harness_version",
)

_ERROR_FIELDS: Tuple[str, ...] = (
    "error", "traceback", "exception", "stack_trace",
)

_TIMESTAMP_FIELDS: Tuple[str, ...] = (
    "timestamp", "date", "datetime", "end_time", "start_time",
    "created_at",
)

_TASK_LIST_FIELDS: Tuple[str, ...] = ("tasks", "task_list", "requested_tasks")

_REQUEST_FIELDS: Tuple[str, ...] = ("requests", "samples", "generations")

_SAMPLING_BLOCKS: Tuple[str, ...] = (
    "gen_kwargs", "sampling_params", "generation_config",
)

# Blocks that say of each task how it was set up.
TASK_BLOCKS: Tuple[str, ...] = (
    "configs", "versions", "n-shot", "n-samples", "task_hashes",
)

# Objects that are read on their own, so they are not kept as settings.
_READ_BLOCKS = frozenset(_RESULT_BLOCKS + TASK_BLOCKS + ("group_subtasks",))

# Fields that ``unread_fields`` leaves out as well, because the tool knows
# them: two models can be compared although these differ.
_KNOWN_FIELDS = frozenset(
    _MODEL_FIELDS + _MODEL_ARGS_FIELDS + _REVISION_FIELDS + _SEED_FIELDS
    + _SAMPLING_FIELDS + _HARNESS_GIT_FIELDS + _REQUEST_FIELDS
    + ("limit", "bootstrap_iters"))

# Names beside the scores of a task whose numbers are not scores.
_NEVER_SCORES = frozenset(
    COUNT_FIELDS + _FEWSHOT_FIELDS + _SEED_FIELDS + _SAMPLING_FIELDS
    + _REVISION_FIELDS + ("limit", "bootstrap_iters", "version"))

# Fields that say when a run was made or which run it was, and how long it
# took. Whole names, because a name that only contains such a word is often a
# setting: ``time_limit``, ``release_date``, ``timeout_seconds``.
_RUN_NAMES = frozenset(_TIMESTAMP_FIELDS + (
    "started_at", "finished_at", "completed_at", "ended_at", "run_id",
    "job_id",
))
_RUN_DURATION = re.compile(
    "(elapsed|elapsed_time|runtime|run_time|wall_time|total_time|eval_time"
    "|evaluation_time|total_evaluation_time)"
    # LightEval spells it ``total_evaluation_time_secondes``.
    "(_(s|sec|secs|seconds|secondes|ms))?"
    "|total_seconds")


@dataclass
class HarnessRecord:
    """One normalized record extracted from a result file.

    Multiple records per file are possible (JSONL, or a single JSON
    that packs several task-level records under one envelope).

    ``scores`` is keyed by task, metric and filter. ``sample_counts``
    holds the questions of a task and how many of them were asked.
    ``groups`` names the results that average over several tasks.
    ``fewshot`` holds the example counts of each task by the field that
    states them, ``run_fewshot`` those stated for the whole run, and
    ``prompt_fewshot`` names the tasks whose examples are written into the
    prompt. ``task_setup`` says how each task was set up, and
    ``settings`` is everything else that the record says about the run, see
    ``collect_task_setup`` and ``collect_settings``; two scores contradict
    each other only when both agree. ``other`` is the text of the fields
    that a record of the generic layout holds beyond the known ones; see
    ``unread_fields``.
    """

    source_line: int = 0
    path: str = ""
    layout: str = "generic"
    model: Optional[str] = None
    model_args_raw: Optional[Any] = None
    model_args_dict: Dict[str, str] = field(default_factory=dict)
    revision: Optional[str] = None
    seed_fields: Dict[str, Any] = field(default_factory=dict)
    sampling_declared: Dict[str, Any] = field(default_factory=dict)
    fewshot: Dict[str, Dict[str, int]] = field(default_factory=dict)
    run_fewshot: Dict[str, int] = field(default_factory=dict)
    prompt_fewshot: FrozenSet[str] = frozenset()
    tasks_declared: List[str] = field(default_factory=list)
    tasks_reported: List[str] = field(default_factory=list)
    results: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    results_block: str = "results"
    scores: Dict[Tuple[str, str, str], object] = field(default_factory=dict)
    sample_counts: Dict[str, Tuple[int, int]] = field(default_factory=dict)
    task_setup: Dict[str, Tuple[str, ...]] = field(default_factory=dict)
    settings: str = ""
    other: str = ""
    groups: FrozenSet[str] = frozenset()
    repeated_keys: List[Tuple[Tuple[str, ...], List[Any]]] = field(
        default_factory=list)
    config: Dict[str, Any] = field(default_factory=dict)
    limit: Any = None
    bootstrap_iters: Any = None
    enable_thinking: Any = None
    harness_git: Optional[str] = None
    error_fields_present: List[Tuple[str, str]] = field(default_factory=list)
    timestamp_fields: Dict[str, Any] = field(default_factory=dict)
    requests_sampling_seen: Dict[str, Any] = field(default_factory=dict)
    raw: Dict[str, Any] = field(default_factory=dict)


def _first_present(d: Dict[str, Any], keys: Tuple[str, ...]) -> Optional[str]:
    for k in keys:
        if k in d and d[k] not in (None, ""):
            return k
    return None


def _parse_model_args_string(s: str) -> Dict[str, str]:
    """Parse the lm-eval-harness ``k=v,k=v`` model-args string.

    The harness also accepts ``k=v k=v``. Values that contain ``=`` are
    preserved; empty values are kept as empty strings so a rule can see
    them, and ``None`` is empty as well.
    """
    out: Dict[str, str] = {}
    if not isinstance(s, str) or not s:
        return out
    for piece in re.split(r",|\s+(?=[\w.-]+=)", s):
        if not piece.strip():
            continue
        if "=" in piece:
            k, _, v = piece.partition("=")
            out[k.strip()] = "" if v.strip() == "None" else v.strip()
        else:
            out[piece.strip()] = ""
    return out


def _coerce_model_args(obj: Any) -> Dict[str, str]:
    if isinstance(obj, str):
        return _parse_model_args_string(obj)
    if isinstance(obj, dict):
        return {str(k): "" if v is None else str(v)
                for k, v in obj.items()}
    return {}


# Branch / symbolic refs that move. The Hugging Face Hub revision docs
# are explicit that a branch pointer such as ``main`` is resolved to
# whatever commit it currently points at; only a commit sha (or an
# immutable tag) will reproduce the recorded run later.
_MOVABLE_REF_NAMES = frozenset(("main", "master", "head"))


def is_movable_ref(name: object) -> bool:
    if not isinstance(name, str):
        return False
    return name.strip().lower() in _MOVABLE_REF_NAMES


def _extract_revision(sources: List[Dict[str, Any]]) -> Optional[str]:
    """The commit named by any source; a branch name only if there is none.

    Harnesses record what was asked for (``main``) next to what it
    resolved to (a commit), so one commit is enough to pin the model.
    """
    found = [str(d[k]) for d in sources for k in _REVISION_FIELDS if d.get(k)]
    for value in found:
        if not is_movable_ref(value):
            return value
    return found[0] if found else None


def _is_present_seed(v: Any) -> bool:
    """A seed field counts as "present" only if it carries a usable value.

    ``null`` and the empty string are treated as absent: they are
    indistinguishable from "the seed was not set" when it comes to
    re-running the experiment. This matches the convention used by
    ``_first_present`` for model fields. ``0`` is a valid seed value.
    """
    if v is None:
        return False
    if isinstance(v, str) and v.strip() == "":
        return False
    return True


def _collect_seeds(record: Dict[str, Any],
                   model_args: Dict[str, str]) -> Dict[str, Any]:
    seeds: Dict[str, Any] = {}
    for k in _SEED_FIELDS:
        if k in record and _is_present_seed(record[k]):
            seeds[k] = record[k]
        if k in model_args and _is_present_seed(model_args[k]):
            seeds[k] = model_args[k]
    cfg = record.get("config") or {}
    if isinstance(cfg, dict):
        for k in _SEED_FIELDS:
            if k in cfg and _is_present_seed(cfg[k]):
                seeds[k] = cfg[k]
    gk = record.get("gen_kwargs")
    if isinstance(gk, dict):
        for k in _SEED_FIELDS:
            if k in gk and _is_present_seed(gk[k]):
                seeds[k] = gk[k]
    return seeds


def _collect_sampling(record: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k in _SAMPLING_FIELDS:
        if k in record:
            out[k] = record[k]
    for parent in _SAMPLING_BLOCKS + ("config",):
        sub = record.get(parent)
        if isinstance(sub, dict):
            for k in _SAMPLING_FIELDS:
                if k in sub:
                    out[k] = sub[k]
    return out


def _collect_requests_sampling(record: Dict[str, Any]) -> Dict[str, Any]:
    """Walk any ``requests`` / ``samples`` list on the record and
    return the sampling params that *actually* appear on the recorded
    calls, so a rule can compare them against the declared config.
    """
    out: Dict[str, Any] = {}
    for key in _REQUEST_FIELDS:
        lst = record.get(key)
        if isinstance(lst, list):
            for item in lst:
                if not isinstance(item, dict):
                    continue
                for inner in (item, item.get("gen_kwargs") or {},
                              item.get("sampling_params") or {}):
                    if not isinstance(inner, dict):
                        continue
                    for k in _SAMPLING_FIELDS:
                        if k in inner:
                            out[k] = inner[k]
    return out


def is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def is_count(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def as_dict(v: Any) -> Dict[str, Any]:
    return v if isinstance(v, dict) else {}


def _collect_fewshot(rec: HarnessRecord) -> None:
    """Fill in the example counts of each task and of the whole run.

    A count for the whole run applies to the tasks that have no count of
    their own. ``metadata.num_fewshot`` of a task states the examples that
    are written into its prompt, and the harness then reports that number
    as ``n-shot``. It replaces the configured count unless ``n-shot`` says
    otherwise.
    """
    record = rec.raw
    n_shot = as_dict(record.get("n-shot"))
    in_prompt = set()
    out: Dict[str, Dict[str, int]] = {}
    for task, cfg in as_dict(record.get("configs")).items():
        written = as_dict(as_dict(cfg).get("metadata")).get("num_fewshot")
        if is_count(written) and (not is_count(n_shot.get(task))
                                  or n_shot[task] == written):
            out[str(task)] = {
                "configs." + str(task) + ".metadata.num_fewshot": written}
            in_prompt.add(str(task))
            continue
        for k in _FEWSHOT_FIELDS:
            v = as_dict(cfg).get(k)
            if is_count(v):
                out.setdefault(str(task), {})[
                    "configs." + str(task) + "." + k] = v
    groups = collect_groups(record, list(n_shot))
    for task, v in n_shot.items():
        # A group of tasks is not a task; its members are listed as well.
        if is_count(v) and task not in groups:
            out.setdefault(str(task), {})["n-shot." + str(task)] = v
    whole_run: Dict[str, int] = {}
    for prefix, block in (("", record), ("config.", record.get("config"))):
        for k in _FEWSHOT_FIELDS:
            v = as_dict(block).get(k)
            if is_count(v):
                whole_run[prefix + k] = v
    if whole_run:
        tasks = [t for t in rec.tasks_reported if t not in rec.groups]
        for task in tasks or ["(record)"]:
            out.setdefault(task, whole_run)
    rec.fewshot = out
    rec.run_fewshot = whole_run
    rec.prompt_fewshot = frozenset(in_prompt)


def _results_block(record: Dict[str, Any]) -> str:
    for name in _RESULT_BLOCKS:
        if isinstance(record.get(name), dict) and record[name]:
            return name
    return _RESULT_BLOCKS[0]


def _collect_results(record: Dict[str, Any], block: str
                     ) -> Dict[str, Dict[str, Any]]:
    return {str(k): (v if isinstance(v, dict) else {"value": v})
            for k, v in as_dict(record.get(block)).items()}


def has_empty_results(record: Dict[str, Any]) -> bool:
    """A result block is there, but no score, neither in it nor beside it."""
    blocks = [record[k] for k in _RESULT_BLOCKS if k in record]
    return (bool(blocks) and not any(blocks)
            and not any(is_number(record.get(k)) for k in MAIN_SCORES))


def has_result(rec: HarnessRecord) -> bool:
    """False if a result block is there, but no measured value can be read.

    That holds for a text or a list as result block, and for tasks without
    any number. ``"metrics": ["bleu"]`` only names what was measured, and a
    record without a result block may hold its scores under any name.
    """
    blocks = [rec.raw[k] for k in _RESULT_BLOCKS if k in rec.raw
              and not (rec.raw[k] and _names_tasks(rec.raw[k]))]
    return (not blocks or bool(rec.scores)
            or any(is_number(rec.raw.get(k)) for k in MAIN_SCORES))


def split_score_name(key: str) -> Tuple[str, str]:
    """``exact_match,strict-match`` is a metric and the filter it used."""
    name, _, filter_name = key.partition(",")
    return name.strip(), filter_name.strip()


def is_error_bar(name: str) -> bool:
    return (name == "stderr" or name.endswith("_stderr")
            or name in ("ci_low", "ci_high", "confidence_interval"))


def collect_scores(results: Dict[str, Dict[str, Any]]
                   ) -> Dict[Tuple[str, str, str], object]:
    """Every number that is neither an error bar nor a count.

    The text ``N/A`` stands for "not computed" and is not a score.
    """
    out: Dict[Tuple[str, str, str], object] = {}
    for task, body in results.items():
        for key, v in body.items():
            name, filter_name = split_score_name(str(key))
            if (is_number(v) and not is_error_bar(name)
                    and name not in COUNT_FIELDS):
                out[(task, name, filter_name)] = v
    return out


def _may_be_score(name: str) -> bool:
    """False for the names of counts, settings, error bars and times."""
    return not (name in _NEVER_SCORES or is_error_bar(name)
                or _is_run_field(name, 0))


def scored_tasks(rec: "HarnessRecord") -> FrozenSet[str]:
    """The results that hold a score, as far as the names of numbers tell.

    In the generic layout any number beside an error may say how far the run
    came, so only the usual names count there. A number directly in the
    result block has the name of its entry.
    """
    errors = set(rec.error_fields_present)
    return frozenset(
        task for task, metric, _filter in rec.scores
        if (task, metric) not in errors
        and (rec.layout != "generic" or metric in MAIN_SCORES)
        and _may_be_score(split_score_name(task)[0] if metric == "value"
                          else metric))


# A number written as a text, also with a unit or an error bar behind it.
_NUMBER_TEXT = re.compile(r"\s*[-+]?\.?\d[\d.,]*(?:[eE][-+]?\d+)?(?!\w)")


def holds_value(value: Any) -> bool:
    """Whether a result holds a value that may have been measured.

    ``null``, an empty object, an error text or a count alone is none.
    """
    if isinstance(value, dict):
        return any(
            _may_be_score(split_score_name(str(k))[0]) and holds_value(v)
            and (is_number(v) or k not in _ERROR_FIELDS)
            for k, v in value.items())
    if isinstance(value, list):
        return any(map(holds_value, value))
    if isinstance(value, str):
        return _NUMBER_TEXT.match(value) is not None
    return isinstance(value, (int, float))


def _is_setting(name: str, value: Any) -> bool:
    """False for what may have been measured: a number of an unknown name,
    a list of numbers, an error bar or an error text."""
    if name in _NEVER_SCORES:
        return True
    if name in _ERROR_FIELDS or is_error_bar(split_score_name(name)[0]):
        return False
    return not is_number(value) and not (
        isinstance(value, list) and all(map(is_number, value)))


def holds_score(body: Any) -> bool:
    """Whether an object in a result block is the entry of a task."""
    return isinstance(body, dict) and any(
        is_number(v) and split_score_name(str(k))[0] in MAIN_SCORES
        for k, v in body.items())


def _outline(name: str, value: Any) -> Any:
    """``value`` without the numbers that may have been measured."""
    if isinstance(value, dict):
        return {k: _outline(str(k), v) for k, v in value.items()}
    return value if _is_setting(name, value) else "..."


def beside_tasks(rec: "HarnessRecord") -> str:
    """What a result block of the generic layout holds beside its tasks.

    In ``"metrics": {"accuracy": 0.7, "split": "test"}`` the split is about
    all of them, and so is an object that holds no usual score.
    """
    block = without_run_fields(as_dict(rec.raw.get(rec.results_block)))
    return as_text({k: _outline(str(k), v) for k, v in block.items()
                    if (isinstance(v, dict) and not holds_score(v))
                    or (not isinstance(v, dict) and _is_setting(str(k), v))})


def beside_scores(body: Dict[str, Any]) -> str:
    """What stands beside the scores of a task and is no score, as text."""
    return as_text({k: v for k, v in body.items() if _is_setting(k, v)})


def named_scores(rec: HarnessRecord) -> FrozenSet[str]:
    """The results whose name alone shows that a number is a score.

    That is a usual name of a score, or that of a task that the record names
    outside its results. Anything else, such as ``latency``, may be a run
    time, a price or a setting.
    """
    tasks = set(rec.tasks_declared).union(*(
        as_dict(rec.raw.get(k)) for k in TASK_BLOCKS))
    return frozenset(name for name in rec.results if name in tasks
                     or split_score_name(name)[0] in MAIN_SCORES)


def collect_groups(record: Dict[str, Any], names: List[str]
                   ) -> FrozenSet[str]:
    """Those of ``names`` that average over several tasks.

    The first 0.4 releases of lm-eval-harness list the averages in
    ``groups`` and not in ``group_subtasks``. An average has no
    configuration. A score directly in the result block, beside the entries
    of tasks, is an average as well.
    """
    members = as_dict(record.get("group_subtasks"))
    listed = (as_dict(record.get("groups")).keys()
              - as_dict(record.get("configs")).keys())
    block = as_dict(record.get(_results_block(record)))
    beside = any(map(holds_score, block.values()))
    return frozenset(
        t for t in names
        if members.get(t) or t in listed or _AVERAGE.search(t.lower())
        or (beside and is_number(block.get(t))))


def collect_counts(block: Any, total_key: str, asked_key: str
                   ) -> Dict[str, Tuple[int, int]]:
    """Questions of each task and how many were asked.

    Negative numbers stand for "not recorded" and are left out.
    """
    out: Dict[str, Tuple[int, int]] = {}
    for task, body in as_dict(block).items():
        total = as_dict(body).get(total_key)
        asked = as_dict(body).get(asked_key)
        if is_count(total) and is_count(asked) and min(total, asked) >= 0:
            out[str(task)] = (total, asked)
    return out


def _is_run_field(name: str, value: Any) -> bool:
    # Both ``start_time`` and ``startTime``.
    name = re.sub("(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()
    if _RUN_DURATION.fullmatch(name):
        # ``runtime`` may also name the software that ran the model.
        return is_number(value) or str(value)[:1].isdigit()
    return name in _RUN_NAMES


# Where a function was in memory: ``<function score at 0x7f3a10>``.
_ADDRESS = re.compile(r" at 0x[0-9A-Fa-f]+")


def as_text(value: Any) -> str:
    """Settings as text, equal if they say the same."""
    value = _without_empty(value)
    if value in (None, "", [], {}):
        return ""
    return _ADDRESS.sub("", json.dumps(value, sort_keys=True))


def _without_empty(value: Any) -> Any:
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, list):
        return [_without_empty(v) for v in value]
    if not isinstance(value, dict):
        return value
    kept = {k: _without_empty(v) for k, v in value.items()}
    return {k: v for k, v in kept.items() if v not in (None, "", [], {})}


def _names_tasks(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(x, str) for x in value)


def without_run_fields(record: Dict[str, Any]) -> Dict[str, Any]:
    """The fields of a record without errors and the times of the run."""
    return {k: v for k, v in record.items()
            if k not in _ERROR_FIELDS and not _is_run_field(k, v)}


def _fields_as_text(record: Dict[str, Any],
                    left_out: Callable[[str, Any], bool]) -> str:
    """The fields of a record without some of them, as text.

    A field that is read on its own is left out only in the form in which it
    is read. ``versions`` may also be a text, for example.

    When a run was made, how long it took and its number differ between any
    two runs and are left out. That holds for fields directly in the record
    only: inside ``config`` a time is a setting, and inside another block,
    such as ``dataset``, it says something about that block.
    """
    def rest(block: Dict[str, Any]) -> Dict[str, Any]:
        return {k: v for k, v in block.items() if not left_out(k, v) and not (
            k in _TASK_LIST_FIELDS and _names_tasks(v))}

    out = {k: v for k, v in rest(without_run_fields(record)).items()
           if not (k in _READ_BLOCKS and isinstance(v, dict))}
    for name in _SAMPLING_BLOCKS + ("config",):
        if isinstance(out.get(name), dict):
            out[name] = rest(out[name])
    return as_text(out)


def unread_fields(record: Dict[str, Any]) -> str:
    """Everything a record says beyond the fields that are read, as text.

    The generic layout has no documented keys. A field that is not known,
    such as ``task``, ``dataset`` or ``step``, may be what tells two
    measurements apart, so records that differ in one are not the same
    measurement.
    """
    return _fields_as_text(record, lambda k, v: k in _KNOWN_FIELDS or (
        k in _FEWSHOT_FIELDS and is_count(v)))


def collect_settings(record: Dict[str, Any], *left_out: str) -> str:
    """Everything a record says about how the run was set up, as text.

    Any setting may be the reason why two runs give different scores, also
    one that this tool does not know. So nothing is picked here; only what
    is no setting, or is compared for each task, is left out.
    """
    return _fields_as_text(record, lambda k, v: k in left_out)


def without_count(name: str) -> str:
    """``lighteval|gsm8k`` for ``lighteval|gsm8k|5``."""
    parts = name.split("|")
    while len(parts) > 1 and parts[-1].isdigit():
        parts.pop()
    return "|".join(parts)


def bare_task(name: str) -> str:
    """``gsm8k`` for ``lighteval|gsm8k|5``.

    LightEval writes the group of a task before its name and the few-shot
    count behind it, but not in every block.
    """
    return without_count(name).split("|")[-1]


def collect_task_setup(rec: "HarnessRecord", *blocks: Any,
                       bare: Callable[[str], str] = str
                       ) -> Dict[str, Tuple[str, ...]]:
    """How the task behind each result was set up, as texts.

    Each of ``blocks`` holds one entry per task, such as its configuration
    or its version. ``bare`` turns the spelling of a name in the results and
    in the blocks into a common one. An average depends on every task. For a
    task without an entry nothing says which part of the block is about it,
    so the block counts as a whole as well.
    """
    names = {name: bare(name) for name in rec.tasks_reported}
    out: Dict[str, List[str]] = {name: [] for name in names}
    for block in blocks:
        entries: Dict[str, Dict[str, Any]] = {}
        for name, entry in as_dict(block).items():
            entries.setdefault(bare(str(name)), {})[str(name)] = entry
        texts = {name: as_text(entry) for name, entry in entries.items()}
        # One text, shared by all that need it.
        whole = "" if not rec.groups and entries.keys() >= set(
            names.values()) else as_text(entries)
        for name in names:
            out[name].append(whole if name in rec.groups
                             else texts.get(names[name], whole))
    ran = as_text([sorted(names), rec.raw.get("group_subtasks")])
    for name in rec.groups:
        out[name].append(ran)
    return {name: tuple(texts) for name, texts in out.items()}


def _collect_tasks_declared(record: Dict[str, Any]) -> List[str]:
    for key in _TASK_LIST_FIELDS:
        v = record.get(key)
        if _names_tasks(v):
            return list(v)
    cfg = record.get("config") or {}
    if isinstance(cfg, dict):
        for key in _TASK_LIST_FIELDS:
            v = cfg.get(key)
            if _names_tasks(v):
                return list(v)
    cfgs = record.get("configs")
    if isinstance(cfgs, dict):
        return [str(k) for k in cfgs.keys()]
    return []


def _collect_timestamps(record: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k in _TIMESTAMP_FIELDS:
        if k in record:
            out[k] = record[k]
    cfg = record.get("config") or {}
    if isinstance(cfg, dict):
        for k in _TIMESTAMP_FIELDS:
            if k in cfg:
                out[k] = cfg[k]
    return out


def collect_errors(record: Dict[str, Any], block: str
                   ) -> List[Tuple[str, str]]:
    """The error fields of each task in ``block``, and of the whole record.

    Beside the scores in ``metrics`` or the like, a number called ``error``
    is an error rate. An error directly in the block, beside the entries of
    the tasks, is about all of them; with a number in it, it is an entry.
    """
    out: List[Tuple[str, str]] = []
    results = as_dict(record.get(block))
    for ek in _ERROR_FIELDS:
        v = results.get(ek)
        inside = v.values() if isinstance(v, dict) else (
            v if isinstance(v, list) else [v])
        if v and not any(map(is_number, inside)):
            out.append(("", ek))
    for task, body in results.items():
        for ek in _ERROR_FIELDS:
            v = as_dict(body).get(ek)
            if v and (block == _RESULT_BLOCKS[0] or not is_number(v)):
                out.append((str(task), ek))
    for ek in _ERROR_FIELDS:
        if ek in record and record[ek]:
            out.append(("", ek))
    return out


def collect_thinking(sources: List[Dict[str, Any]]) -> Any:
    """``enable_thinking`` from the first source that says something."""
    for source in sources:
        if source.get("enable_thinking") not in (None, ""):
            return source["enable_thinking"]
    return None


def normalize_record(obj: Dict[str, Any], source_line: int = 0
                     ) -> HarnessRecord:
    """Read a record by trying the known field names one after the other."""
    rec = HarnessRecord(source_line=source_line, raw=obj)
    cfg = as_dict(obj.get("config"))
    rec.config = cfg
    args_key = _first_present(obj, _MODEL_ARGS_FIELDS)
    if args_key is not None:
        rec.model_args_raw = obj[args_key]
        rec.model_args_dict = _coerce_model_args(obj[args_key])
    cfg_args = _coerce_model_args(cfg.get("model_args"))
    # Beside a model_args block, ``config.model`` names the loader, so
    # it comes last.
    for source, names in ((obj, _MODEL_FIELDS),
                          (rec.model_args_dict, _MODEL_ARGS_NAMES),
                          (cfg_args, _MODEL_ARGS_NAMES),
                          (cfg, _MODEL_FIELDS)):
        model_key = _first_present(source, names)
        if model_key is not None:
            rec.model = str(source[model_key])
            break
    rec.revision = _extract_revision(
        [obj, rec.model_args_dict, cfg, cfg_args])
    rec.model_args_dict = rec.model_args_dict or cfg_args
    rec.seed_fields = _collect_seeds(obj, rec.model_args_dict)
    rec.sampling_declared = _collect_sampling(obj)
    rec.requests_sampling_seen = _collect_requests_sampling(obj)
    rec.results_block = _results_block(obj)
    rec.results = _collect_results(obj, rec.results_block)
    rec.scores = collect_scores(rec.results)
    rec.tasks_declared = _collect_tasks_declared(obj)
    rec.tasks_reported = list(rec.results.keys())
    rec.groups = collect_groups(obj, rec.tasks_reported)
    _collect_fewshot(rec)
    rec.sample_counts = collect_counts(
        obj.get("n-samples"), "original", "effective")
    for source in (cfg, obj):
        # A null says nothing, so it does not hide a value in the other.
        if source.get("limit") is not None:
            rec.limit = source["limit"]
        if source.get("bootstrap_iters") is not None:
            rec.bootstrap_iters = source["bootstrap_iters"]
    rec.enable_thinking = collect_thinking([obj, cfg, rec.model_args_dict])
    for source in (obj, cfg):
        gk = _first_present(source, _HARNESS_GIT_FIELDS)
        if gk is not None:
            rec.harness_git = str(source[gk])
            break
    rec.timestamp_fields = _collect_timestamps(obj)
    rec.error_fields_present = collect_errors(obj, rec.results_block)
    return rec


__all__ = [
    "HarnessRecord",
    "normalize_record",
]
