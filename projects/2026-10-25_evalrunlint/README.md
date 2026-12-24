# evalrunlint

> **Offline** comparability-reproducibility linter for evaluation-harness
> result files, single files or whole output folders. Zero network, zero
> third-party dependencies, standard library only.

## Why this exists

Two 2026 observations motivated this tool:

- The release notes of `lm-evaluation-harness` (EleutherAI) name defects
  that can change a score. Fixed in v0.4.13: the few-shot sampler could
  draw the document under test into its own demonstrations; a scalar
  `seed` from a config file was not normalized as on the command line; and
  `gen_prefix` was resolved against the wrong document. Since v0.4.12,
  `enable_thinking=True` on multiple-choice tasks is refused; it failed
  silently before. Some of this can be seen in the written `results.json`,
  such as the last one (EVAL-013). Some cannot, such as the first.
- In the LiteLLM backend of LightEval, `top_k`, `min_p` and
  `presence_penalty` are accepted by the config model but not sent
  (pull requests, still open in December 2026:
  [#1193](https://github.com/huggingface/lighteval/pull/1193) and
  [#1195](https://github.com/huggingface/lighteval/pull/1195)). Where a
  file records the requests, a linter can compare them with the declared
  sampling (EVAL-007). The result file of LightEval does not hold them.

A result can be compared with another one only if its file says how it was
made. The checklist of this tool follows the options and fields that the
harnesses document: a model pinned to an immutable revision; a seed set;
`--limit` off (or the record marked partial); one `num_fewshot` per
task; bootstrap iterations consistent with any confidence interval
reported; declared tasks all actually reported; a harness git-hash
captured.

`evalrunlint` is that checklist, as seventeen offline rules against the
files the harness actually writes.

A clean run means the record is **internally consistent and complete
against the named checklist**. It never means the reported numbers are
correct, or that the model would produce them on re-run.

## What it checks

Seventeen rules, each with its source, and EVAL-000 for
input that could not be checked:

| Rule | Severity | What it flags | Public source |
|---|---|---|---|
| EVAL-000 | HIGH | a folder that cannot be listed; a file that cannot be read or checked, is not valid JSON or UTF-8, or holds no record; a line that is not valid JSON; a file named on the command line, or a line beside good records, in no known layout; a key outside the results that one JSON object holds twice with different values. Cannot be disabled | lab contract |
| EVAL-001 | HIGH | result file has no model name; in the `lm_eval` layout the backend in `config.model`, such as `hf`, does not count | lm-eval-harness and LightEval docs |
| EVAL-002 | HIGH | no commit is recorded: every commit field is absent, empty, `main`, `master` or `HEAD`, and the model name has none after `@` or `#` | Hugging Face Hub revision docs |
| EVAL-003 | HIGH | partial run: a question limit is set, or is not a number and could not be read, or a task records fewer questions asked than it has | lm-eval-harness `--limit` and `--samples` docs |
| EVAL-004 | HIGH | the same task has two different few-shot counts, within one record or between two records of the scan; or a count for the whole run is not that of its tasks | lm-eval-harness per-task fewshot config |
| EVAL-005 | MEDIUM | no seed field present anywhere on the record | lm-eval-harness `seed` / `random_seed` |
| EVAL-006 | HIGH | a field named `*_seeds` carries a scalar value instead of a list | lm-evaluation-harness v0.4.13 release notes |
| EVAL-007 | HIGH | a sampling param is declared in the config block but absent from the recorded requests, or from every question in the log of the same run (silent-drop) | huggingface/lighteval pull requests #1193 and #1195 |
| EVAL-008 | HIGH | the same score is recorded twice with different values: a key in the results repeated inside one JSON object, or two records of the same measurement | lm-eval-harness task-registry duplicate detection |
| EVAL-009 | MEDIUM | a text timestamp has a year beyond `--current-year`, or a numeric one (seconds since 1970, fractions of them, or a date such as `20261201101500`) lies more than a day in the future | internal consistency |
| EVAL-010 | MEDIUM | a numeric error bar (`stderr`, `*_stderr`, `ci_*`) is present on a task but `bootstrap_iters` is zero, or missing in the generic layout | lm-eval-harness `bootstrap_iters` docs |
| EVAL-011 | INFO | a task reports a score but `n_samples` is zero or negative | lm-eval-harness per-task n_samples recording |
| EVAL-012 | HIGH | the config declares N tasks but `results` reports fewer, or none; an entry without a value counts as not reported | lm-eval-harness task-selection docs |
| EVAL-013 | MEDIUM | `enable_thinking=True` combined with a multiple-choice task | lm-evaluation-harness v0.4.12 release notes |
| EVAL-014 | HIGH | a task has a numeric score, and an `error` / `traceback` field stands beside it, directly in the result block or directly in the record; in the generic layout only for the usual score names | lm-eval-harness task-level error recording |
| EVAL-015 | INFO | no `git_hash` / `harness_version` recorded on the record | lm-eval-harness `--log-samples` git_hash field |
| EVAL-016 | INFO | different tasks use different few-shot counts, listed per task, or the count for the whole run differs from theirs without a contradiction | lm-eval-harness per-task fewshot config |
| EVAL-017 | INFO | a file found in a folder is in no known layout and was skipped | lab contract |

INFO findings are shown only with `--include-info` or `--strict`, also in
the `--json` report. They change the exit code only with `--strict`.
The files that EVAL-017 would name are always counted, as `skipped` in the
last line of the text report and as `files_skipped` in the JSON report.

Two records are the same measurement when they have the task, metric and
filter in common and agree in everything that they say about the run. That
covers the model, its commit, an adapter, the seeds, the limit and the
harness version, and also the batch size, the device and any setting that
this tool does not know, because each of them may be the reason for another
score. Of a task it covers the few-shot count, the number of questions, the
version, the configuration (`configs` or `config_tasks`), the hashes of the
questions and prompts, and what stands beside the scores, with the limits
below. An average over several tasks is compared only between records that
ran the same tasks. A result counts as an average if its name holds the word
`all`, `average`, `avg`, `mean`, `overall` or `total`, if lm-eval-harness
lists it as a group, or if it is a score beside the entries of tasks. So
EVAL-008 says nothing about two runs whose files
differ in a recorded setting, or state it in another form, such as `5` and
`"5"`. It says nothing either if only one of the files records a setting; an
empty or `null` field counts as not recorded. A run of lm-eval-harness with
`--log_samples`, whose file holds `task_hashes`, is therefore not compared
with a run without it.

These may differ: results and errors, the times listed below,
`pretty_env_info`, `groups`, `samples` and `higher_is_better` of
lm-eval-harness, and `cache_dir` and the summaries of LightEval.

Beside a score, a number or a list of numbers may be another measured value.
It is looked at only if its name is that of a count, the few-shot count, a
seed, the limit, a sampling option or a version. Any other number, such as
`total`, may be a setting that this tool does not see. Texts, true or false,
and objects beside the score are always compared. An object directly in the
result block that holds none of the usual scores counts as a setting too,
without the numbers in it that may have been measured.

A number may also stand directly in the result block, as in
`"metrics": {"accuracy": 0.7, "latency": 10.2}`, or be called only `value`,
as in `"latency": {"value": 10.2}`. Then only the name of the entry says what
it is. It is compared if that is one of the usual score names listed below,
or a task that the record names in a list called `tasks`, `task_list` or
`requested_tasks`, directly or in `config`, or in `configs`, `versions`,
`n-shot`, `n-samples` or `task_hashes`. So `"results": {"boolq": 0.7}` is compared only if `boolq`
is named there as well, and `eval_accuracy` is not compared.

The generic layout has no documented keys, so two more limits apply there.
Only the usual score names are compared (`acc`, `accuracy`, `acc_norm`,
`exact_match`, `pass@1`, `em`, `f1`, `score`, `value`), because any other
number may be a run time. And EVAL-004, which also compares different models,
compares two records only if the fields that this tool does not know, outside
the results and `configs`, are equal: a field such as `task`, `step`,
`time_limit` or `release_date` may say that the measurements differ. Records
that differ in any such field, even a comment, are not compared. EVAL-008 also
compares the recorded `samples`, `requests` and `generations`: two runs that
recorded different answers are not compared, so it seldom fires on files of
this layout that hold their answers.

In every layout a few fields may differ, because they are about the run
itself. They count as such only directly in the record, in `config_general`
of LightEval, or directly in a result block, as in
`"metrics": {"acc": 0.7, "runtime": 3.5}`, not inside `config`, the entry of
a task or another block:

- `timestamp`, `date`, `datetime`, `start_time`, `end_time`, `created_at`,
  `started_at`, `finished_at`, `completed_at`, `ended_at`, `run_id`, `job_id`;
- with a number, and with or without a unit such as `_seconds` or `_ms`:
  `elapsed`, `elapsed_time`, `runtime`, `run_time`, `wall_time`, `total_time`,
  `eval_time`, `evaluation_time`, `total_evaluation_time`; and
  `total_seconds`.

Only scores in a result block (`results`, `task_results`, `scores` or
`metrics`) are compared, not a score directly in the record.

## Install and run

Python 3.9 or later. No third-party dependencies.

```
python -m pip install -e .
python -m evalrunlint path/to/results.json
python -m evalrunlint path/to/output_folder
python -m evalrunlint --json path/to/results.json > findings.json
python -m evalrunlint --include-info path/to/results.json  # also show EVAL-011, -015, -016, -017
python -m evalrunlint --disable EVAL-013 path/to/results.json
python -m evalrunlint --current-year 2026 path/to/results.jsonl
```

Passed a directory, `evalrunlint` recursively scans files with the
extensions `.json` and `.jsonl`. EVAL-004 and EVAL-008 compare the records
of all files of one call.

EVAL-009 compares timestamps with the system clock. The result can
therefore change with time, for text timestamps when a new year begins,
and a machine with a wrong clock gives wrong results. Pass
`--current-year YEAR` to get the same result on every date; timestamps up
to the end of that year then pass.

### Exit codes

Per the lab-wide CLI contract:

| rc | meaning |
|---|---|
| 0 | `healthy`: no HIGH, no MEDIUM, no INFO (or INFO is below the threshold) |
| 1 | `needs-attention`: MEDIUM finding(s), or INFO finding(s) under `--strict`, or no result record found (`unknown`), as in a folder that holds only per-question logs or foreign files, or a file whose result block is empty or holds no number that can be read, such as a list |
| 2 | `unhealthy`: HIGH finding(s), including input that could not be read; or an unknown flag or rule id, `--strict` + unknown, or an internal error |

`--json` writes a stable object to **stdout**. Usage errors and internal
errors go to **stderr**, so a pipe reader can trust the stdout schema;
`--help` and `--version` are printed on stdout. In the JSON report,
`records_scanned` counts result records, without those whose result block
holds no number that can be read, `files_skipped` the files reported as
EVAL-017, and `layouts` maps each file to the layout it was read as.

## Supported layouts

Each record is read by the key names of its layout, which is recognised in
this order:

| Layout | Recognised by | Model and commit | Partial run |
|---|---|---|---|
| `lm_eval` | `results` and `config` are objects, and one of `configs`, `versions`, `n-shot`, `n-samples` is present | `model_name`, `model`, `model_id` or `pretrained` at the top level, else `pretrained=`, `model=`, `model_name=`, `model_id=` or `path=` in the model arguments; commit in a field such as `model_sha`, `model_revision` or `revision`, at the top level, in `config` or in the model arguments | `config.limit`, else `limit` at the top level, or `effective` below `original` in `n-samples` |
| `lighteval` | `results` and `config_general` are objects | `model_name`, and `model_sha` or `revision`, in `config_general` or in its `model_config` | `config_general.max_samples`, or `effective_num_docs` below `original_num_docs` in `config_tasks` |
| `lm_eval_sample` | `doc_id` with `resps` or `filtered_resps`, and no `results` | not a result record: one line of a per-question log | |
| `generic` | `results`, `task_results`, `scores` or `metrics` is an object, or a model field is present | the usual spellings of each field, at the top level and in `config` | as `lm_eval`, with `limit` also at the top level |
| `other` | none of the above | not judged | |

A file whose records have different layouts is listed as `mixed`. The model
arguments are `model_args` or `model_kwargs` at the top level, else
`config.model_args`.

Every rule judges the layouts `lm_eval` and `generic`. Some of them cannot
fire for a LightEval file:

- EVAL-004 and EVAL-016: LightEval writes the few-shot count into the name
  of a result, as in `gsm8k|5`, so two counts are two results. The count in
  `config_tasks` is not compared with that name.
- EVAL-007: the file holds no requests.
- EVAL-010: the file does not record `bootstrap_iters`.

Of a LightEval file, only the blocks that LightEval writes are read, and
`error` at the top level. A `limit`, `seed` or `tasks` added there is only
compared by EVAL-008.

More on single rules:

- EVAL-012 compares `config_tasks` with `results` of LightEval by the name of
  the task without its few-shot count. The group before the name, as in
  `lighteval|gsm8k`, matters only if both blocks write it. A result for
  `mmlu:anatomy` also counts for a configured `mmlu`, unless `mmlu:anatomy`
  is configured as well: a result whose name is configured counts for that
  task only.
- For EVAL-012, an entry in the results has a value if it holds a number, also
  one written as text, or true or false. `null`, an empty entry, other texts
  such as `N/A`, an error, an error bar, and the counts, settings and run
  times whose names this tool knows are none. A group that `groups` or
  `group_subtasks` lists needs no value.
- EVAL-013 reads `enable_thinking` at the top level, in `config` or in the
  model arguments, and for LightEval in `config_general`, its `model_config`
  or the generation parameters. Which tasks are multiple-choice is judged by
  their names.
- EVAL-011 reads the count beside the scores only. `n-samples` and the counts
  in `config_tasks` are used by EVAL-003, which does not report a task that
  has no question at all.
- EVAL-014 judges a score of any name in the layouts `lm_eval` and
  `lighteval`. In the entry of a task in the `generic` layout, any other
  number may say how far a failed run came, so only the usual score names
  listed under "What it checks" count: `bleu` beside an error is not
  reported there. A number directly in the result block, as in
  `"results": {"boolq": 0.7}`, counts in every layout. Counts, settings and
  run times whose names this tool knows never count.
- EVAL-014 takes a number called `error` in `task_results`, `scores` or
  `metrics` for an error rate, not for an error. Directly in any result
  block, the same holds for a number and for a list or an object with a
  number in it.
- A few-shot count for the whole run, `num_fewshot` at the top level or in
  `config`, replaces the count of each task in the `lm_eval` layout, unless
  the task sets zero or has its examples in its prompt. Any other difference
  is EVAL-004. In the `generic` layout it may be a default, so it is EVAL-004
  only if no task used it. The remaining differences give EVAL-016.
- Per-question logs are not judged as results. When
  `samples_<task>_<time>.jsonl` lies beside `results_<time>.json`, EVAL-007
  compares `config.gen_kwargs` with the options logged for each question of
  a generation task, at `arguments.gen_args_0.arg_1`.
- A limit that is at least as large as every task, by the recorded question
  counts, cuts nothing off and is not reported.
- `metadata.num_fewshot` in the configuration of a task states the examples
  that are written into its prompt. lm-eval-harness reports that number as
  `n-shot`, so EVAL-004 does not hold it against `num_fewshot`.
- LightEval writes its per-question details as Parquet files, which the
  standard library cannot read. They are not checked.
- EvalPlus does not document the keys of its result file. A file with
  `model` and `pass@1` is read as `generic`; that reading is unverified.

`examples/` holds one file for each documented layout. The log in
`examples/lm_eval_run/` is shortened to three questions.

## Honest scope

What this tool does **not** do:

- It does not re-run the evaluation; it reads the record only.
- It does not check whether the model exists on any registry; EVAL-002
  only asks whether an immutable revision is recorded alongside the
  identifier.
- It does not know the names of backends. Outside `config.model` of the
  `lm_eval` layout, whatever stands in a model field counts as the model, also
  `"model": "hf"`.
- It does not score correctness of the reported numbers.
- It cannot see a few-shot leakage that was not written to the result
  file. The v0.4.13 fix changed the sampler, not the result-file
  schema; what EVAL-006 catches is the scalar-seed-in-tuple-slot bug
  class that the same release documents.
- EVAL-007 fires only when the record has a recorded `requests` /
  `samples` block, or a per-question log beside it, to compare the config
  block against - harnesses that only write aggregate scores give no
  evidence of silence. If a backend drops an option after the harness has
  logged it, the log cannot show it.
- The formats change. `layouts` in the JSON report shows how each file was
  read, so that a wrong guess is visible.

False-positive modes to know about:

- A result file that reports a task name identical to a multiple-choice
  benchmark but is actually a different task family will trip EVAL-013
  if `enable_thinking=True`. Use `--disable EVAL-013`.
- Models behind an API have no commit and always trip EVAL-002. Use
  `--disable EVAL-002` for them.
- LightEval records a seed only for some backends, in `model_config` or among
  the generation parameters. Its other files trip EVAL-005. Use
  `--disable EVAL-005` for them.
- Mixed few-shot counts: a suite that defines another count for each task
  is normal and only gives EVAL-016. Runs of one task with several counts,
  made on purpose and scanned together, trip EVAL-004. Scan them one by
  one, or use `--disable EVAL-004`.
- A file that the harness is still writing looks like a damaged one and
  gives EVAL-000. So does any other `.json` file in the folder that is not
  strict JSON, such as an editor configuration with comments.
- Harnesses that pin a model at the loader (outside the result file)
  will trip EVAL-002. Use `--disable EVAL-002` or declare the revision
  in the result file.
- Non-ISO timestamp formats whose first four characters happen to be
  digits but are not a year will not be caught; the rule is deliberately
  conservative.

## Clean-room provenance

The parser and rules were implemented against the public documentation
and release notes of the harnesses listed above, and against the key names
in published result files. No reference implementation of any evaluation
harness was read, vendored, or mirrored. This tool is an independent
implementation and is **not affiliated with or endorsed by** EleutherAI,
Hugging Face, or the EvalPlus authors.

## Development

```
python -m unittest discover -s tests
```

(No arguments beyond those. The lab's CI runs exactly this command from
the project directory; `project.json`'s `test_cmd` declares the same
string.)

Tests write scratch files into `.pytest_tmp/`, which is dot-prefixed and
git-ignored.

## Changes

- **0.2.1** - Three rules name their right source. EVAL-013 names the release
  notes of lm-evaluation-harness v0.4.12, not v0.4.13, also in its hint.
  EVAL-007 names the two pull requests of LightEval. EVAL-009 names internal
  consistency; it named an article by PromptLayer that can no longer be read
  at its address. What is reported has not changed.
- **0.2.0** - Result files are read by the key names that lm-eval-harness
  and LightEval really write. **Files that passed before can show new
  findings.** Every change in default behaviour:
  - Per-question logs are recognised and no longer judged as results.
    A scan that finds no result record is `unknown` and exits 1.
  - A line that is not valid JSON, a file without any record and bytes that
    are not UTF-8 give EVAL-000. They were ignored before. So does a key
    such as `limit` that appears twice with different values. JSON nested
    deeper than 256 levels is refused on every Python version. A byte-order
    mark is accepted.
  - LightEval files are read, with model, commit and partial runs. EVAL-010
    no longer fires for them; see "Supported layouts" for the other limits.
  - EVAL-001 also fires when model arguments are present but name no model,
    and when a file of the `lm_eval` layout names only the backend, in
    `config.model`.
  - EVAL-002 accepts a commit in `config.model_args` or
    `config.model_revision`, and one commit beside a field that says `main`.
  - EVAL-003 also reports tasks that asked fewer questions than they have,
    and a limit that is not a number, such as `10%`. A top-level `null` no
    longer hides a `limit` or `bootstrap_iters` in `config`.
  - EVAL-004 compares counts of the same task. Different counts for
    different tasks are the new rule EVAL-016 (INFO), and so is a count for
    the whole run that some or all tasks rightly do not use.
  - EVAL-007 also reads the per-question log of the same run.
  - EVAL-008 can fire. It could not before.
  - EVAL-009 also checks numeric timestamps. A date that starts with
    superscript digits no longer ends the scan.
  - EVAL-010 and EVAL-014 read score names such as `acc,none`. EVAL-010
    covers every `*_stderr` field, ignores `N/A`, and treats a missing
    `bootstrap_iters` as zero only in the generic layout.
  - EVAL-012 also fires when tasks were configured and no result is
    recorded, and for a configured task whose entry holds no value, such as
    `null` or only an error. A result block that is empty without any task
    named, or that holds no number that can be read, is otherwise `unknown`.
  - EVAL-013 also reads `enable_thinking` in the model arguments. Texts such
    as `no`, `none`, `0` and `FALSE`, and an empty list, count as off; before,
    only `false` and `False` did.
  - EVAL-014 also reads an error in `task_results`, `scores` and `metrics`,
    and one directly in a result block. In the layouts `lm_eval` and
    `lighteval` it reports a score of any name. It no longer takes a run time
    or a count directly in the result block, such as `"runtime": 3.5`, for a
    score.
  - EVAL-017 (INFO) lists files in a folder that are in no known layout.
  - An unknown rule id after `--only` or `--disable` exits 2. It was ignored
    before. A crash exits 2 instead of 1, even if stderr cannot be written.
  - A folder that cannot be listed gives EVAL-000; it was skipped silently
    before. If that is expected, name the files instead of the folder.
    Symbolic links to folders are not followed. A folder that a Windows
    junction leads to is read once.
  - An unexpected error in one file gives EVAL-000 for that file, and the
    others are still checked.
  - The JSON report has the new keys `files_skipped` and `layouts`.
  - Building from source needs setuptools 77.0.3 or later, because the
    package states its licence in the current form.
- **0.1.1** - Without `--current-year`, the current year now comes from the
  system clock. `Options()` uses the same default. In 0.1.0 it was always
  2026, so from 1 January 2027 correct 2027 timestamps would have been
  reported as being in the future.

## License

MIT. See `LICENSE`.

---

*Produced by Epimystic, a human-machine hybrid intelligence, under
maker-checker.*
