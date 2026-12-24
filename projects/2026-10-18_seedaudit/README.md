# seedaudit

> **AST-based linter** for Python code: flags random-number-generator calls
> that run without a seeding call in scope. Zero third-party dependencies.

## Why this exists

The most common cause of non-reproducible ML runs is a seed that is **declared
somewhere but never applied to the randomization point**. Three documented
2026 incidents make the pattern concrete:

- `aidotse/LeakPro` [PR #451](https://github.com/aidotse/LeakPro/pull/451)
  retrofitted a `random_seed` field that had been in the audit schema but
  consumed nowhere.
- A protein-folding reproducibility audit reported `src/experiment.py` using
  `np.random.normal(...)` and `train_test_split(...)` without seeds, while
  `config.yaml` set `random_seed: null`.
- `lmstudio-ai/mlx-engine` [issue #379](https://github.com/lmstudio-ai/mlx-engine/issues/379)
  documented a `seed` parameter silently ignored on the batched path.

The pattern is always the same: a seed is declared but the function that
samples never saw it. `seedaudit` walks Python source with the standard
library `ast` module and flags every call to a known RNG function that
runs before its own library has been seeded and carries no `seed=` /
`random_state=` / `generator=` keyword. Seeding one library says nothing
about another: after `random.seed(0)`, `np.random.rand()` still differs
from run to run.

## What it checks

Nine rules, every one grounded in public documentation:

| Rule | Severity | What it flags | Public source |
|---|---|---|---|
| SEED-001 | MEDIUM | stdlib `random.*` sampling call while the stdlib generator is not seeded | Python stdlib `random` docs |
| SEED-002 | MEDIUM | legacy `numpy.random.*` sampling call while NumPy's global generator is not seeded | NumPy `numpy.random` docs |
| SEED-003 | MEDIUM | `torch.*` sampling call while the generator of its device (CPU or CUDA) is not seeded, and no `generator=` | PyTorch reproducibility notes |
| SEED-004 | MEDIUM | `tf.random.*` sampling call while TensorFlow is not seeded, and no `seed=` | TensorFlow `tf.random` docs |
| SEED-005 | **HIGH** | random scikit-learn split without `random_state` while NumPy's global generator is not seeded (see "scikit-learn splitters") | scikit-learn docs |
| SEED-006 | INFO | the same source of random numbers is seeded more than once in one function | reproducibility practice |
| SEED-007 | INFO | the file seeds something, but nothing in it samples or uses a generator that it creates | reproducibility practice |
| SEED-008 | **HIGH** | `random.seed`, `np.random.seed`, `np.random.default_rng`, `np.random.RandomState` or `random.Random` invoked with no argument or an explicit `None`, and not seeded afterwards with `.seed(value)` - the stdlib and NumPy docs say the RNG state is drawn from fresh system entropy, so nothing is reproducibly seeded even though it looks like it | Python stdlib `random` docs; NumPy `numpy.random` and `default_rng` docs |
| SEED-009 | MEDIUM | random scikit-learn split without `random_state` while NumPy's global generator is seeded - the split changes if any other code draws from NumPy first | scikit-learn glossary, `random_state` |

A file that cannot be read, parsed or checked is reported as SEED-000
(**HIGH**), and so is a folder that cannot be listed. The other files are
still scanned. SEED-000 cannot be disabled.

### What counts as seeded

Each source of random numbers is a *family* of its own: `stdlib`, `numpy`
(NumPy's legacy global generator), `torch-cpu`, `torch-cuda` and
`tensorflow`.

| Call | Families it seeds |
|---|---|
| `random.seed` | stdlib |
| `numpy.random.seed` | numpy |
| `torch.manual_seed`, `torch.random.manual_seed` | torch-cpu, torch-cuda |
| `torch.cuda.manual_seed`, `torch.cuda.manual_seed_all` | torch-cuda |
| `tensorflow.random.set_seed`, `tensorflow.set_random_seed` | tensorflow |
| `transformers.set_seed`, `transformers.trainer_utils.set_seed`, `accelerate.utils.set_seed` | stdlib, numpy, torch-cpu, torch-cuda |
| `seed_everything` from `lightning`, `lightning.pytorch`, `lightning.fabric` or `pytorch_lightning`, with or without a value | stdlib, numpy, torch-cpu, torch-cuda |
| `keras.utils.set_random_seed`, `tensorflow.keras.utils.set_random_seed` | stdlib, numpy, tensorflow |
| `seedline.seed_all`, and `seedline.seeded` inside its `with` block | stdlib, numpy, torch-cpu, torch-cuda |
| `default_rng`, `RandomState`, `random.Random`, `jax.random.PRNGKey`, `jax.random.key` | none: they create a separate generator or key |

`seedaudit` follows seeds through the functions of a file. A local
`set_seed()` helper counts where it is called. A function is checked with
the families that are seeded at every place that calls it or passes it on;
a function that nothing in the file calls is checked with everything that
running the file as a script would seed, including seeds in `main()` or
under `if __name__ == "__main__":`. A call with `None` as its first
argument seeds nothing. A PyTorch call belongs to `torch-cuda` when its
`device=` argument contains `cuda`, otherwise to `torch-cpu`.

A `RandomState()` or `random.Random()` created without a seed counts as
seeded when the name or attribute it is assigned to gets a `.seed(value)`
call in the file. For SEED-006, `torch.manual_seed`,
`torch.cuda.manual_seed` and `torch.cuda.manual_seed_all` in one function
are not a reseed: together they seed every device.

A helper that lives in another module has to be named:

```
python -m seedaudit --seeding-call mypkg.util.fix_seeds=stdlib,numpy path/to/script.py
```

`torch` stands for both PyTorch families. Write the name as the file
imports it, with the leading dots of a relative import
(`.util.fix_seeds=numpy`).

### scikit-learn splitters

| Calls | Random when |
|---|---|
| `KFold`, `StratifiedKFold`, `StratifiedGroupKFold`, `GroupKFold` | `shuffle=` is present and is not the literal `False` |
| `train_test_split` | always, except with the literal `shuffle=False` |
| `ShuffleSplit`, `StratifiedShuffleSplit`, `GroupShuffleSplit`, `RepeatedKFold`, `RepeatedStratifiedKFold`, `sklearn.utils.shuffle`, `sklearn.utils.resample` | always |

### Framework coverage

`seedaudit` resolves import aliases, so `import numpy as np`,
`from numpy import random as nr`, and `from sklearn.model_selection import
train_test_split` all resolve to their canonical dotted names. The
canonical lists are maintained in `seedaudit/families.py` and are grounded
in each framework's public documentation.

## Install and run

Python 3.9 or later. No third-party dependencies.

```
python -m pip install -e .
python -m seedaudit path/to/script.py
python -m seedaudit --json path/to/project/
python -m seedaudit --include-info path/to/script.py  # surface SEED-006, SEED-007
python -m seedaudit --disable SEED-002 path/to/script.py
python -m seedaudit --only SEED-005 path/to/script.py
```

An unknown rule id is a usage error.

Passed a directory, `seedaudit` recursively scans every `*.py` file.

### Exit codes

- `0` - healthy
- `1` - needs attention (MEDIUM only, INFO findings with `--strict`, or no
  files read)
- `2` - unhealthy (any HIGH finding - typically SEED-005), input that cannot
  be read or parsed, no files read with `--strict`, a usage error, or an
  internal error (one line on stderr)

## Honest scope

**What this tool does:**
- Walks the Python AST, resolves import aliases, and flags unseeded RNG
  calls per the rule table above. A library name counts only where an
  import binds it, so a parameter called `random` is left alone.
- Treats `seed=`, `random_state=`, `generator=`, and `rng=` keyword
  arguments on a sampling call as evidence that the call is locally
  seeded, unless the value is the literal `None`. The third positional
  argument of `random_split` is its generator and counts the same way.
- Tracks seeds separately for each library, and through the functions of
  the file, as described under "What counts as seeded".

**What this tool does NOT do:**
- It does not run the code. If a seed is loaded dynamically from a YAML
  file at runtime and passed into a sampling call, we have no way to
  know. The code paths look unseeded to the analyzer.
- It does not track seeds across modules. A seed set in `conftest.py`
  that influences a sampling call in `train.py` will produce a false
  positive in `train.py`, also when the whole package is scanned. Name a
  helper from another module with `--seeding-call`.
- It does not notice that another module calls a function before anything
  has been seeded.
- Apart from `.seed(value)`, it does not check the methods of generator
  objects. A generator created without a seed is reported where it is
  created (SEED-008), not where it is used.
- It does not check whether a `random_state=42` is actually *the same*
  across runs - a shared integer constant is still origin-valid.

**Known false-positive modes:**
- Dynamic seed loading (`seed = int(os.environ["SEED"])` followed by
  `np.random.seed(seed)`) is detected only when the call appears in the
  same module.
- Methods are matched by name only: `x.reset()` counts as a call to every
  method called `reset` in the file, and `super().__init__()` as a call to
  every `__init__`. This can hide a finding as well as cause one.
- Keras also seeds PyTorch when PyTorch is its backend. That cannot be seen
  in the file and is not credited.
- `device=device` counts as the CPU, because the value of the variable is not
  followed. After `torch.cuda.manual_seed_all(0)` alone, such a call is
  reported although `device` may be `"cuda"`. Seed with `torch.manual_seed`,
  which covers both.
- A `RandomState()` or `random.Random()` that gets its seed in another way
  than `.seed(value)` on the name or attribute it was assigned to, for
  example through `setstate` or inside a function it is passed to, is still
  reported (SEED-008).
- A function put into a table or passed on before the seed counts as called
  there, and the body of a `lambda` counts as run where it is written.
- `scipy.stats.*` sampling calls are NOT in the canonical list, so they
  are not currently checked. (This is a documented limitation; scipy's
  `rvs` methods carry `random_state` of their own.)
- Fixture or test code that intentionally uses an unseeded RNG will
  trip. Use `--disable SEED-002` or restructure the test.

**Known false-negative modes:**
- Branches, loops and `try` blocks count as executed once, so a seed inside
  an `if` counts even when the branch is not taken.
- `.seed(value)` on a `RandomState` or `random.Random` counts wherever it
  stands in the file, also after the first draw. Attributes are matched by
  name only, so `a.rng.seed(1)` also counts for `b.rng`.
- Lightning 1.x picked a random seed for `seed_everything()` without a
  value. Current releases read `PL_GLOBAL_SEED` and otherwise use 0, and
  `seedaudit` assumes those.

A clean run is **origin-valid, not verified-safe**.

## Clean-room

Rules are derived from the public documentation of the Python stdlib
`random` module, NumPy `numpy.random` (Generator and legacy global API),
PyTorch `torch.manual_seed`/`torch.random`, TensorFlow `tf.random`,
scikit-learn `train_test_split` and `shuffle` (the `random_state`
parameter), the seeding helpers of transformers, accelerate, Lightning,
Keras and seedline, and the public Python `ast` module documentation.
**No reference implementation of any seed-checker, lint rule plugin
(Ruff, Flake8 extensions), or reproducibility scanner was read, vendored,
or mirrored.** This is an independent implementation and is not
affiliated with or endorsed by the authors of any such tool.

## Changes

- **0.2.1** - An internal error exits 2 with one line on stderr. It ended in
  a traceback and exit code 1 before, which means "warnings only". Building
  from source needs setuptools 77.0.3 or later, because the package states
  its licence in the current form. A folder that cannot be listed is reported
  as SEED-000 and exits 2; it was skipped silently before. If that is expected,
  name the files instead of the folder. Symbolic links to folders are not
  followed, and a folder that a Windows junction leads to is read once. An
  unexpected error in one file is reported the same way and no longer ends the
  scan of the others. The other rules and the report format are unchanged.
- **0.2.0** - Seeds are tracked separately for each library. **Scripts that
  passed before can show new findings**: seeding one library no longer
  silences calls to another. Every change in default behaviour:
  - Seeds are followed through functions, so a call that runs before the
    seed is reported, and seeds in `main()`, under the main guard or in a
    local helper count.
  - The seeding helpers of transformers, accelerate, Lightning, Keras and
    seedline are recognised. `--seeding-call` names others.
  - `KFold`, `StratifiedKFold`, `StratifiedGroupKFold` and `GroupKFold`
    without `shuffle=`, and `train_test_split(..., shuffle=False)`, are no
    longer reported.
  - New rule SEED-009 (MEDIUM): a random split that relies on the global
    NumPy seed. It was SEED-005 (HIGH) before.
  - `random_state=None`, `seed=None`, `generator=None` and `rng=None` no
    longer count as a seed.
  - SEED-008 also reports `RandomState()` and `random.Random()` without a
    seed, unless they are seeded afterwards with `.seed(value)`. It is
    limited to the calls in its table row: a `None` passed to another
    library's seeding call is reported at the sampling calls.
  - SEED-006 looks at each family separately, points at the second seeding
    call, and no longer needs a sampling call after it.
  - SEED-007 is silent when the file uses a generator that it creates, and
    speaks up when its only splitters do not shuffle.
  - More sampling functions of the standard library, NumPy and PyTorch are
    known.
  - A file that cannot be parsed is HIGH and exits 2 (it was MEDIUM and 1).
    Very deeply nested code gets the same finding instead of a traceback.
  - Files that start with a byte-order mark are read normally.
  - A local name such as a parameter called `random` is no longer taken for
    the module.
  - An unknown rule id after `--only` or `--disable` exits 2. It was ignored
    before.

## License

MIT. See [LICENSE](LICENSE).

---

*Produced by Epimystic, a human-machine hybrid intelligence, under
maker-checker.*
