"""Rule registry for evalrunlint.

Seventeen rules spanning model-pin, seed-pin, few-shot, limit, sampling,
tasks-declared-vs-reported, timestamps, bootstrap, enable-thinking, and
harness-identity defects. Every rule cites a public source. Rule IDs use
the ``EVAL-`` prefix.

A clean run means the record is internally consistent and complete
against the named checklist. It never means the reported numbers are
correct, or that the model would produce them on re-run.

Public spec sources paraphrased (never vendored):

  - lm-evaluation-harness README, configuration docs, and the v0.4.13
    release notes documenting the few-shot leakage fix, the scalar-seed
    normalization fix, the ``enable_thinking`` config validation, and
    the ``gen_prefix`` resolution fix.
  - LightEval configuration docs on ``sampling_params`` and the
    reported silent-drop of ``top_k`` / ``min_p`` / ``presence_penalty``.
  - PromptLayer 2026 "Why LLM Evaluation Results Aren't Reproducible"
    guide for the comparability checklist (model pin, seed pin, limit,
    few-shot count, sampling).
"""

from __future__ import annotations

import datetime
import json
import os
import re
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from .layouts import GENERIC, LM_EVAL, ParsedFile, compare_tasks, parse_file
from .parser import (
    COUNT_FIELDS, MAIN_SCORES, HarnessRecord, beside_scores, beside_tasks,
    has_empty_results, is_error_bar, is_movable_ref, is_number, named_scores,
    scored_tasks, split_score_name,
)
from .types import Finding, Options, Severity


Check = Callable[[List[HarnessRecord], Options, str], List[Finding]]


@dataclass(frozen=True)
class Rule:
    id: str
    severity: Severity
    title: str
    description: str
    citation: str
    check: Check


# A loose regex-free check: a model string "looks pinned" if it has an
# explicit revision/sha/commit either as a field or as a suffix after
# ``@`` or ``#``. A branch-name revision (``main``, ``master``, ``HEAD``)
# is treated as unpinned on either path - the two code paths must agree
# so that revision="main" and model="org/m@main" are both flagged.
def _looks_pinned(model: str, revision: object) -> bool:
    if revision not in (None, "") and not is_movable_ref(revision):
        return True
    if "@" in (model or "") or "#" in (model or ""):
        tail = model.split("@", 1)[-1].split("#", 1)[-1]
        return bool(tail) and not is_movable_ref(tail)
    return False


# A sampling param "looks silently dropped" if it is declared in the
# config but is absent from every recorded request. We only fire when
# the record actually has a recorded requests list to compare against -
# otherwise we have no evidence of silence.
_SILENT_DROP_CANDIDATES = ("top_k", "min_p", "presence_penalty",
                           "frequency_penalty", "typical_p")


def _multiple_choice_task(name: str) -> bool:
    n = name.lower()
    return any(tok in n for tok in (
        "mmlu", "arc", "hellaswag", "winogrande", "piqa", "openbookqa",
        "boolq", "truthfulqa_mc", "mc1", "mc2", "logiqa",
    ))


# ---------------------------------------------------------------------------
# Rule implementations
# ---------------------------------------------------------------------------


def _no_model(records, options, path):
    out: List[Finding] = []
    for rec in records:
        if not rec.model:
            out.append(Finding(
                rule_id="EVAL-001",
                severity=Severity.HIGH,
                message="result file has no model identifier",
                subject="(record)",
                line=rec.source_line,
                path=path,
                hint="add a 'model' or 'model_args' field so a reader can tell which model was run",
                citation="lm-eval-harness README; LightEval config docs",
            ))
    return out


def _unpinned_model(records, options, path):
    out: List[Finding] = []
    for rec in records:
        if rec.model and not _looks_pinned(rec.model, rec.revision):
            out.append(Finding(
                rule_id="EVAL-002",
                severity=Severity.HIGH,
                message=("model identifier is not pinned to an immutable"
                         " revision"),
                subject=rec.model,
                line=rec.source_line,
                path=path,
                hint=("add a revision/sha/commit field or '@<sha>' suffix;"
                      " a tag or branch moves"),
                citation=("Hugging Face Hub model-revision docs;"
                          " lm-eval-harness model_args"),
            ))
    return out


def _number(value: Any) -> Any:
    """The number that a text spells, or the value as it is."""
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            pass
    return value


def _sets_limit(value: Any) -> bool:
    value = _number(value)
    if is_number(value):
        return 0 < value < float("inf")
    if isinstance(value, str):
        # "10%" cuts something off; "all" and "none" do not.
        return re.search("[1-9]", value) is not None
    if isinstance(value, (list, dict)):
        return any(map(_sets_limit, value.values()
                       if isinstance(value, dict) else value))
    return value is True


def _limit(rec: HarnessRecord) -> Any:
    """The question limit of a run, or None if it had none.

    A limit that is not one number, such as ``10%``, is returned as it is.
    """
    return _number(rec.limit) if _sets_limit(rec.limit) else None


def _partial_run(records, options, path):
    out: List[Finding] = []
    for rec in records:
        if not rec.results:
            continue
        limit = _limit(rec)
        counts = rec.sample_counts
        cut = ["%s %d of %d" % (task, asked, total)
               for task, (total, asked) in counts.items() if asked < total]
        # A limit that no task reaches cuts nothing off.
        readable = is_number(limit)
        if readable and not cut and counts and all(
                limit >= total for total, _asked in counts.values()):
            limit = None
        if limit is None and not cut:
            continue
        said = []
        if limit is not None:
            said.append(("" if readable else "the limit could not be read: ")
                        + "limit=" + str(rec.limit))
        if cut:
            said.append("questions asked: " + ", ".join(cut))
        out.append(Finding(
            rule_id="EVAL-003",
            severity=Severity.HIGH,
            message=("result reported for a partial run; " if readable or cut
                     else "result may be from a partial run; ")
            + "; ".join(said),
            subject=",".join(sorted(rec.results.keys())[:3]),
            line=rec.source_line,
            path=path,
            hint=("rerun on all questions, or do not present the scores as"
                  " those of a full run"),
            citation="lm-eval-harness --limit and --samples docs",
        ))
    return out


def _contradicting_fewshot(records, options, path):
    out: List[Finding] = []
    for rec in records:
        for task, stated in rec.fewshot.items():
            if len(set(stated.values())) > 1:
                out.append(_fewshot_finding(
                    rec, "task '" + task + "' has different few-shot counts: "
                    + ", ".join(k + "=" + str(v)
                                for k, v in sorted(stated.items())),
                    task))
        run = rec.run_fewshot
        said = ", ".join(k + "=" + str(v) for k, v in sorted(run.items()))
        if len(set(run.values())) > 1 and run not in rec.fewshot.values():
            out.append(_fewshot_finding(
                rec, "the whole run has different few-shot counts: " + said,
                "num_fewshot"))
        against = _against_the_run(rec)
        if against:
            out.append(_fewshot_finding(
                rec, "the few-shot count of the whole run (" + said
                + ") is not that of its tasks: " + ", ".join(
                    task + " " + "/".join(map(str, _fewshot_of(rec, task)))
                    for task in against), "num_fewshot"))
    return out


def _against_the_run(rec: HarnessRecord) -> List[str]:
    """Tasks whose few-shot count contradicts the one for the whole run.

    For lm-eval-harness that count is an option which replaces the count of
    each task, except where the task sets it to zero. Elsewhere it may be a
    default, which is wrong only if no task used it. Examples that are
    written into the prompt of a task are there in any case.
    """
    run = set(rec.run_fewshot.values())
    if not run:
        return []
    other = [t for t in sorted(rec.fewshot)
             if run.isdisjoint(_fewshot_of(rec, t))]
    if rec.layout == LM_EVAL:
        other = [t for t in other if _fewshot_of(rec, t) != (0,)]
    elif len(other) < len(rec.fewshot):
        return []
    return [t for t in other if t not in rec.prompt_fewshot]


def _fewshot_finding(rec: HarnessRecord, message: str, subject: str
                     ) -> Finding:
    return Finding(
        rule_id="EVAL-004",
        severity=Severity.HIGH,
        message=message,
        subject=subject,
        line=rec.source_line,
        path=rec.path,
        hint=("scores of one task are comparable only with the same number"
              " of examples; rerun with one count, or keep the runs apart"),
        citation="lm-eval-harness per-task fewshot config",
    )


def _fewshot_of(rec: HarnessRecord, task: str) -> Tuple[int, ...]:
    return tuple(sorted(set(rec.fewshot.get(task, {}).values())))


def _measured(rec: HarnessRecord) -> Dict[str, str]:
    """What else tells each result from one of the same name.

    In the generic layout the name may be a metric, a data split or an
    average instead of a task. The task is then named in another field.
    """
    if rec.layout != GENERIC:
        return dict.fromkeys(rec.tasks_reported, "")
    declared = set(rec.tasks_declared)
    text = rec.other + (_canonical(sorted(declared)) if declared else "")
    return {name: rec.other if name in declared else text
            for name in rec.tasks_reported}


def _fewshot_differs_between_records(records: List[HarnessRecord]
                                     ) -> List[Finding]:
    out: List[Finding] = []
    first: Dict[Tuple[str, str], Tuple[HarnessRecord, int]] = {}
    for rec in records:
        # One finding for each earlier record that this one disagrees with.
        differing: Dict[int, List[str]] = {}
        where: Dict[int, HarnessRecord] = {}
        measured = _measured(rec)
        for task in rec.tasks_reported:
            counts = _fewshot_of(rec, task)
            if len(counts) != 1:
                continue
            earlier, count = first.setdefault(
                (task, measured[task]), (rec, counts[0]))
            if count != counts[0]:
                where[id(earlier)] = earlier
                differing.setdefault(id(earlier), []).append(
                    "%s %d here, %d there" % (task, counts[0], count))
        for key, tasks in differing.items():
            out.append(_fewshot_finding(
                rec, "few-shot count differs from " + _place(where[key])
                + ": " + "; ".join(tasks), "num_fewshot"))
    return out


def _place(rec: HarnessRecord) -> str:
    return rec.path + ":" + str(rec.source_line)


def _mixed_fewshot(records, options, path):
    out: List[Finding] = []
    for rec in records:
        by_count: Dict[int, List[str]] = {}
        for task in sorted(rec.fewshot):
            counts = _fewshot_of(rec, task)
            if len(counts) == 1:
                by_count.setdefault(counts[0], []).append(task)
        run = set(rec.run_fewshot.values())
        if by_count and len(run) == 1 and not _against_the_run(rec):
            by_count.setdefault(run.pop(), ["the run as a whole"])
        if len(by_count) > 1:
            out.append(Finding(
                rule_id="EVAL-016",
                severity=Severity.INFO,
                message=("tasks use different few-shot counts: " + "; ".join(
                    str(n) + " for " + ", ".join(by_count[n])
                    for n in sorted(by_count))),
                subject="num_fewshot",
                line=rec.source_line,
                path=path,
                hint=("many suites are defined this way; state the count"
                      " beside each score"),
                citation="lm-eval-harness per-task fewshot config",
            ))
    return out


def _no_seed(records, options, path):
    out: List[Finding] = []
    for rec in records:
        if not rec.seed_fields:
            out.append(Finding(
                rule_id="EVAL-005",
                severity=Severity.MEDIUM,
                message=("no seed field present anywhere on the record"),
                subject="(record)",
                line=rec.source_line,
                path=path,
                hint=("set 'seed', 'random_seed', or an equivalent so the"
                      " run is reproducible"),
                citation=("lm-eval-harness seed / random_seed /"
                          " fewshot_random_seed"),
            ))
    return out


# EVAL-006: lm-eval-harness v0.4.13 release-note bug: a scalar seed read
# from a config file where a 4-tuple was required silently normalized to
# a non-equivalent state. We flag any field named *_seeds (plural, or
# "seeds" alone) whose value is a scalar.
def _scalar_seed_in_tuple_slot(records, options, path):
    out: List[Finding] = []
    for rec in records:
        for k, v in rec.seed_fields.items():
            looks_plural = k.endswith("seeds") or k == "seeds"
            if looks_plural and isinstance(v, (int, float)):
                out.append(Finding(
                    rule_id="EVAL-006",
                    severity=Severity.HIGH,
                    message=("field '" + k +
                             "' is a scalar; expected a list/tuple"),
                    subject=k + "=" + str(v),
                    line=rec.source_line,
                    path=path,
                    hint=("use a list like [seed_a, seed_b, seed_c, seed_d]"
                          " instead of a single int"),
                    citation=("lm-evaluation-harness v0.4.13 release notes"
                              " on scalar seed normalization"),
                ))
    return out


# EVAL-007: declared-but-silently-dropped sampling params.
def _silent_sampling_drop(records, options, path):
    out: List[Finding] = []
    for rec in records:
        if not rec.requests_sampling_seen:
            continue
        for k in _SILENT_DROP_CANDIDATES:
            if k in rec.sampling_declared and k not in rec.requests_sampling_seen:
                out.append(_dropped(
                    rec, k, "sampling param '" + k + "' declared in config"
                    " but absent from recorded requests"))
    return out


def _dropped(rec: HarnessRecord, k: str, message: str) -> Finding:
    return Finding(
        rule_id="EVAL-007",
        severity=Severity.HIGH,
        message=message,
        subject=k + "=" + str(rec.sampling_declared[k]),
        line=rec.source_line,
        path=rec.path,
        hint=("verify the backend accepts this parameter and"
              " that the harness forwards it; LightEval reported"
              " a silent-drop class for exactly these fields"),
        citation=("LightEval sampling-params docs;"
                  " huggingface/lighteval issue tracker"),
    )


# Files of one lm-eval-harness run lie in one folder and share a time.
_TIME = r"_(\d{4}-\d\d-\d\dT[^_]+)"
_RESULTS_NAME = re.compile(r"results" + _TIME + r"\.json")
_SAMPLES_NAME = re.compile(r"samples_.+" + _TIME + r"\.jsonl")


def _run_of(path: str, name: "re.Pattern[str]") -> Optional[Tuple[str, str]]:
    m = name.fullmatch(os.path.basename(path))
    return (os.path.dirname(path), m.group(1)) if m else None


def _sampling_dropped_from_log(files: List[ParsedFile]) -> List[Finding]:
    """Compare ``config.gen_kwargs`` with the options of each question."""
    out: List[Finding] = []
    logs: Dict[Tuple[str, str], Dict[str, ParsedFile]] = {}
    for f in files:
        run = _run_of(f.path, _SAMPLES_NAME)
        # Only generation tasks log options.
        if run is not None and f.question_options:
            logs.setdefault(run, {})[f.path] = f
    for f in files:
        run = _run_of(f.path, _RESULTS_NAME)
        for rec in f.records:
            if run is None or rec.layout != LM_EVAL:
                continue
            for log in logs.get(run, {}).values():
                for k in _SILENT_DROP_CANDIDATES:
                    if (k in rec.sampling_declared
                            and k not in log.question_options):
                        out.append(_dropped(
                            rec, k, "sampling param '" + k + "' declared in"
                            " config.gen_kwargs but absent from all "
                            + str(log.questions) + " questions in "
                            + os.path.basename(log.path)))
    return out


_REPEATED_HINT = "find out which value is right and keep only that one"


def _duplicate_finding(rec: HarnessRecord, subject: str, message: str
                       ) -> Finding:
    return Finding(
        rule_id="EVAL-008",
        severity=Severity.HIGH,
        message=message,
        subject=subject,
        line=rec.source_line,
        path=rec.path,
        hint=_REPEATED_HINT,
        citation="lm-eval-harness task-registry duplicate detection",
    )


def _same(a: object, b: object) -> bool:
    # Two NaN values say the same thing, although they are not equal.
    return a == b or _canonical(a) == _canonical(b)


def _repeats(rec: HarnessRecord, scores: bool):
    """Keys that one JSON object holds with different values.

    ``scores`` chooses between the keys in the result block and the others.
    """
    for keys, values in rec.repeated_keys:
        if (keys[0] == rec.results_block) == scores and not all(
                _same(v, values[0]) for v in values):
            yield keys, values


def _repeated_key(records, options, path):
    """A key that one JSON object holds twice; readers see only the last."""
    out: List[Finding] = []
    for rec in records:
        for keys, values in _repeats(rec, True):
            text = ("'" + ".".join(keys) + "' appears " + str(len(values))
                    + " times in one JSON object with different values")
            shown = []
            if all(isinstance(v, dict) for v in values):
                for name in values[0]:
                    each = [v.get(name) for v in values]
                    if all(is_number(v) for v in each) and not all(
                            _same(v, each[0]) for v in each):
                        shown.append(name + " " + ", ".join(map(str, each)))
            elif all(is_number(v) for v in values):
                shown.append(", ".join(map(str, values)))
            if shown:
                text += ": " + "; ".join(shown)
            out.append(_duplicate_finding(
                rec, keys[1] if len(keys) > 1 else keys[0], text))
    return out


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, default=str)


def _contradicting_scores(records: List[HarnessRecord]) -> List[Finding]:
    """Two records of one measurement that report different values."""
    out: List[Finding] = []
    first: Dict[tuple, Tuple[HarnessRecord, object]] = {}
    for rec in records:
        if not rec.model:
            continue  # EVAL-001; nothing says that the models are the same
        differing: Dict[str, List[str]] = {}
        measured = _measured(rec)
        named = named_scores(rec)
        beside = {t: beside_scores(body) for t, body in rec.results.items()}
        beside_all = beside_tasks(rec) if rec.layout == GENERIC else ""
        for (task, metric, filter_name), value in rec.scores.items():
            # Without a known layout, any other number may be a run time.
            if rec.layout == GENERIC and metric not in MAIN_SCORES:
                continue
            # ``"latency": 10.2`` and ``"latency": {"value": 10.2}``: only the
            # name of the entry says what was measured.
            if metric == "value" and task not in named:
                continue
            key = (
                task, metric, filter_name, rec.settings, rec.task_setup[task],
                measured[task], beside[task], beside_all)
            earlier, other = first.setdefault(key, (rec, value))
            if not _same(value, other):
                name = metric + ("," + filter_name if filter_name else "")
                differing.setdefault(task, []).append(
                    "%s is %s here and %s in %s"
                    % (name, value, other, _place(earlier)))
        for task, texts in differing.items():
            out.append(_duplicate_finding(
                rec, task, "task '" + task + "' is recorded twice for the same"
                " model and settings with different scores: "
                + "; ".join(texts)))
    return out


_FUTURE_HINT = ("set --current-year to override; otherwise a future date"
                " indicates clock skew or a fabricated record")
_FUTURE_CITATION = "PromptLayer 2026 reproducibility checklist"


# A date and a time written as one number: 20261201101500, with or without
# hour, minute, second and its fraction.
_DIGITS = re.compile(r"(\d{4})(\d\d)(\d\d)"
                     r"(?:(\d\d)(?:(\d\d)(?:(\d\d)(?:\d{3}|\d{6})?)?)?)?")


def _calendar_seconds(value) -> Optional[float]:
    """Seconds since 1970 of a number whose digits spell a date, or None."""
    if not 0 < value < 1e20 or value != int(value):
        return None
    m = _DIGITS.fullmatch(str(int(value)))
    if m is None:
        return None
    try:
        moment = datetime.datetime(*(int(part or 0) for part in m.groups()))
    except ValueError:
        return None
    seconds = (moment - datetime.datetime(1970, 1, 1)).total_seconds()
    return seconds if seconds >= 0 else None


def _seconds(value):
    """Seconds since 1970, also for a value in milli- or nanoseconds."""
    spelled = _calendar_seconds(value)
    if spelled is not None:
        return spelled
    for _ in range(3):
        if not 1e11 <= value < float("inf"):  # 1e11 seconds is year 5138
            break
        value = value // 1000
    return value


def _day(seconds) -> str:
    if seconds >= 1e11:
        return "beyond year 5138"
    epoch = datetime.date(1970, 1, 1).toordinal()
    return datetime.date.fromordinal(
        epoch + int(seconds // 86400)).isoformat()


def _future_timestamp(records, options, path):
    out: List[Finding] = []
    for rec in records:
        for k, v in rec.timestamp_fields.items():
            if is_number(v):
                seconds = _seconds(v)
                if seconds > options.latest_time:
                    out.append(Finding(
                        rule_id="EVAL-009",
                        severity=Severity.MEDIUM,
                        message=("timestamp field '" + k + "' is in the"
                                 " future (" + _day(seconds) + ")"),
                        subject=k + "=" + str(v),
                        line=rec.source_line,
                        path=path,
                        hint=_FUTURE_HINT,
                        citation=_FUTURE_CITATION,
                    ))
            if not isinstance(v, str):
                continue
            # ISO-like year prefix: four digits at the start.
            if len(v) >= 4 and v[:4].isdecimal():
                yr = int(v[:4])
                if yr > options.current_year:
                    out.append(Finding(
                        rule_id="EVAL-009",
                        severity=Severity.MEDIUM,
                        message=("timestamp field '" + k + "' year is in"
                                 " the future (" + str(yr) + ")"),
                        subject=k + "=" + v,
                        line=rec.source_line,
                        path=path,
                        hint=_FUTURE_HINT,
                        citation=_FUTURE_CITATION,
                    ))
    return out


def _bootstrap_zero_but_ci_present(records, options, path):
    out: List[Finding] = []
    for rec in records:
        # LightEval does not record the setting, and a documented layout
        # that lacks it does not say that it was zero.
        unset = (0, "0", False) + ((None,) if rec.layout == GENERIC else ())
        if rec.bootstrap_iters not in unset:
            continue
        for task_name, body in rec.results.items():
            for ci_key, value in body.items():
                bounds = value if isinstance(value, list) else [value]
                if (is_error_bar(split_score_name(ci_key)[0])
                        and any(is_number(v) for v in bounds)):
                    out.append(Finding(
                        rule_id="EVAL-010",
                        severity=Severity.MEDIUM,
                        message=("confidence-interval field '" + ci_key
                                 + "' present but bootstrap_iters is"
                                 " zero/missing on task '" + task_name
                                 + "'"),
                        subject=task_name + "." + ci_key,
                        line=rec.source_line,
                        path=path,
                        hint=("set bootstrap_iters > 0 to make the CI"
                              " meaningful"),
                        citation=("lm-eval-harness bootstrap_iters"
                                  " configuration docs"),
                    ))
    return out


def _n_samples_nonpositive(records, options, path):
    out: List[Finding] = []
    for rec in records:
        for task_name, body in rec.results.items():
            if not isinstance(body, dict):
                continue
            for k in COUNT_FIELDS:
                if k in body and isinstance(body[k], (int, float)):
                    if body[k] <= 0:
                        out.append(Finding(
                            rule_id="EVAL-011",
                            severity=Severity.INFO,
                            message=("task '" + task_name + "' reports a"
                                     " score but '" + k + "' is"
                                     " non-positive"),
                            subject=task_name + "." + k + "="
                                    + str(body[k]),
                            line=rec.source_line,
                            path=path,
                            hint=("verify the task was actually run on at"
                                  " least one sample"),
                            citation=("lm-eval-harness per-task n_samples"
                                      " recording"),
                        ))
    return out


def _declared_tasks_truncated(records, options, path):
    out: List[Finding] = []
    for rec in records:
        if not (rec.results or has_empty_results(rec.raw)):
            continue
        declared, missing = compare_tasks(rec)
        if missing:
            out.append(Finding(
                rule_id="EVAL-012",
                severity=Severity.HIGH,
                message=("declared " + str(len(declared)) +
                         " tasks, reported " +
                         str(len(declared) - len(missing)) +
                         "; missing: " + ",".join(sorted(missing)[:3])),
                subject=",".join(sorted(missing)[:3]),
                line=rec.source_line,
                path=path,
                hint=("rerun the missing tasks, or remove them from the"
                      " declared list before publishing"),
                citation="lm-eval-harness task-selection docs",
            ))
    return out


def _enable_thinking_on_mc(records, options, path):
    out: List[Finding] = []
    for rec in records:
        et = rec.enable_thinking
        # Model arguments are texts.
        if not et or str(et).strip().lower() in ("false", "none", "no", "0"):
            continue
        for task_name in rec.tasks_reported:
            if _multiple_choice_task(task_name):
                out.append(Finding(
                    rule_id="EVAL-013",
                    severity=Severity.MEDIUM,
                    message=("enable_thinking=True combined with"
                             " multiple-choice task '" + task_name + "'"),
                    subject="enable_thinking",
                    line=rec.source_line,
                    path=path,
                    hint=("v0.4.13 of lm-evaluation-harness disallows"
                          " enable_thinking for multiple_choice and"
                          " loglikelihood tasks; set it False or exclude"
                          " these tasks"),
                    citation=("lm-evaluation-harness v0.4.13 release notes"
                              " on enable_thinking validation"),
                ))
    return out


def _error_but_score(records, options, path):
    out: List[Finding] = []
    for rec in records:
        if not rec.error_fields_present:
            continue
        scored = scored_tasks(rec)
        errors: Dict[str, List[str]] = {}
        for task_name, field_name in rec.error_fields_present:
            errors.setdefault(task_name, []).append(field_name)
        for task_name in rec.results:
            if task_name in scored:
                task_errors = errors.get(task_name, []) + errors.get("", [])
                if task_errors:
                    out.append(Finding(
                        rule_id="EVAL-014",
                        severity=Severity.HIGH,
                        message=("task '" + task_name + "' reports a"
                                 " score but has an error field (" +
                                 ",".join(sorted(set(task_errors))) + ")"),
                        subject=task_name,
                        line=rec.source_line,
                        path=path,
                        hint=("remove the score or remove the error field;"
                              " a reader cannot tell which is authoritative"),
                        citation=("lm-eval-harness task-level error"
                                  " recording"),
                    ))
    return out


def _no_harness_git(records, options, path):
    out: List[Finding] = []
    for rec in records:
        if not rec.harness_git:
            out.append(Finding(
                rule_id="EVAL-015",
                severity=Severity.INFO,
                message=("no harness git-hash / version recorded on the"
                         " record"),
                subject="(record)",
                line=rec.source_line,
                path=path,
                hint=("set git_hash or harness_version so a reviewer can"
                      " reproduce under the same harness code"),
                citation=("lm-eval-harness --log-samples / --log-info"
                          " git_hash field"),
            ))
    return out


def _unknown_layout(records, options, path):
    """Judged per file; see run_file."""
    return []


REGISTRY: List[Rule] = [
    Rule("EVAL-001", Severity.HIGH,
         "no model identifier",
         "result file has no model name or model_args",
         "lm-eval-harness README",
         _no_model),
    Rule("EVAL-002", Severity.HIGH,
         "unpinned model",
         "model identifier has no immutable revision or sha",
         "Hugging Face Hub revision docs",
         _unpinned_model),
    Rule("EVAL-003", Severity.HIGH,
         "partial run",
         "a question limit was set or could not be read, or fewer questions"
         " were asked than the task has",
         "lm-eval-harness --limit and --samples docs",
         _partial_run),
    Rule("EVAL-004", Severity.HIGH,
         "inconsistent few-shot",
         "the same task has two different few-shot counts, or the count for"
         " the whole run is not that of its tasks",
         "lm-eval-harness per-task fewshot config",
         _contradicting_fewshot),
    Rule("EVAL-005", Severity.MEDIUM,
         "no seed",
         "no seed, random_seed, numpy_seed, torch_seed, or equivalent",
         "lm-eval-harness seed / random_seed",
         _no_seed),
    Rule("EVAL-006", Severity.HIGH,
         "scalar seed in a tuple-expecting slot",
         "field named *_seeds carries a scalar value",
         "lm-evaluation-harness v0.4.13 release notes",
         _scalar_seed_in_tuple_slot),
    Rule("EVAL-007", Severity.HIGH,
         "silent sampling-param drop",
         "a sampling param is declared in config but absent from the"
         " recorded requests or the per-question log",
         "huggingface/lighteval issue tracker on silent-drop sampling",
         _silent_sampling_drop),
    Rule("EVAL-008", Severity.HIGH,
         "duplicate task with differing scores",
         "the same score is recorded twice with different values",
         "lm-eval-harness task-registry duplicate detection",
         _repeated_key),
    Rule("EVAL-009", Severity.MEDIUM,
         "future timestamp",
         "a timestamp field has a year beyond --current-year, or lies more"
         " than a day ahead of the clock",
         "PromptLayer 2026 reproducibility checklist",
         _future_timestamp),
    Rule("EVAL-010", Severity.MEDIUM,
         "confidence interval without bootstrap",
         "a numeric error bar is present but bootstrap_iters is zero, or"
         " missing in the generic layout",
         "lm-eval-harness bootstrap_iters configuration docs",
         _bootstrap_zero_but_ci_present),
    Rule("EVAL-011", Severity.INFO,
         "non-positive sample count",
         "task reports a score but n_samples is zero or negative",
         "lm-eval-harness per-task n_samples recording",
         _n_samples_nonpositive),
    Rule("EVAL-012", Severity.HIGH,
         "declared tasks truncated",
         "configs declares N tasks but results reports fewer",
         "lm-eval-harness task-selection docs",
         _declared_tasks_truncated),
    Rule("EVAL-013", Severity.MEDIUM,
         "enable_thinking on multiple-choice",
         "enable_thinking True combined with a multiple-choice task",
         "lm-evaluation-harness v0.4.13 release notes",
         _enable_thinking_on_mc),
    Rule("EVAL-014", Severity.HIGH,
         "score reported alongside an error",
         "task has a score field and an error / traceback field",
         "lm-eval-harness task-level error recording",
         _error_but_score),
    Rule("EVAL-015", Severity.INFO,
         "no harness git hash",
         "no git_hash / harness_version recorded on the record",
         "lm-eval-harness --log-samples git_hash field",
         _no_harness_git),
    Rule("EVAL-016", Severity.INFO,
         "tasks with different few-shot counts",
         "different tasks use different numbers of examples",
         "lm-eval-harness per-task fewshot config",
         _mixed_fewshot),
    Rule("EVAL-017", Severity.INFO,
         "file skipped",
         "a file found in a folder is in no known layout and was skipped",
         "repro-lab/docs/CONVENTIONS.md",
         _unknown_layout),
]


def _active(rule: Rule, options: Options) -> bool:
    if not options.rule_enabled(rule.id):
        return False
    return (rule.severity is not Severity.INFO
            or options.include_info or options.strict)


def _unchecked(path: str, line: int, message: str,
               hint: str = "pass a JSON or JSONL evaluation-harness result"
                           " file") -> Finding:
    return Finding(
        rule_id="EVAL-000",
        severity=Severity.HIGH,
        message=message,
        subject="",
        line=line,
        path=path,
        hint=hint,
        citation="",
    )


def run_file(parsed: ParsedFile, options: Options, named: bool
             ) -> List[Finding]:
    """Findings about one file; ``named`` says that the user chose it."""
    out = [_unchecked(parsed.path, line, message)
           for line, message in parsed.problems]
    for rec in parsed.records:
        for keys, values in _repeats(rec, False):
            out.append(_unchecked(
                rec.path, rec.source_line,
                "'%s' appears %d times in one JSON object with different"
                " values; only the last one was read"
                % (".".join(keys), len(values)), _REPEATED_HINT))
    if parsed.foreign:
        message = ("the file is in no known layout" if parsed.values
                   else "the file holds no record")
        if named:
            out.append(_unchecked(parsed.path, 0, message))
        elif any(r.id == "EVAL-017" and _active(r, options)
                 for r in REGISTRY):
            out.append(Finding(
                rule_id="EVAL-017",
                severity=Severity.INFO,
                message=message + " and was skipped",
                subject="",
                line=0,
                path=parsed.path,
                hint="name the file on the command line to insist on it",
                citation="repro-lab/docs/CONVENTIONS.md",
            ))
    for rule in REGISTRY:
        if _active(rule, options):
            out.extend(rule.check(parsed.records, options, parsed.path))
    return out


def run_across(files: List[ParsedFile], options: Options) -> List[Finding]:
    """Findings that need the records of all files of a scan."""
    records = [rec for f in files for rec in f.records]
    out: List[Finding] = []
    if options.rule_enabled("EVAL-004"):
        out.extend(_fewshot_differs_between_records(records))
    if options.rule_enabled("EVAL-007"):
        out.extend(_sampling_dropped_from_log(files))
    if options.rule_enabled("EVAL-008"):
        out.extend(_contradicting_scores(records))
    return out


def run_all(content: str, path: str, options: Options
            ) -> List[Finding]:
    parsed = parse_file(content, path)
    return run_file(parsed, options, True) + run_across([parsed], options)


__all__ = ["REGISTRY", "Rule", "Check", "run_all", "run_file", "run_across"]
