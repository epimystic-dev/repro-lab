"""Rule registry for seedaudit.

Nine rules on the Python-source call surface, each citing the public
documentation it is grounded in. Rule IDs use the ``SEED-`` prefix; the
lab-wide shared surface exposes this list as ``ALL_RULES``.

A clean run means every known RNG call either runs after its own library
was seeded with a non-None value, or carries an explicit ``seed`` /
``random_state`` / ``generator`` keyword. It never means the run itself
will be bit-identical across hardware or software versions.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, List

from .analyzer import AnalysisResult, CallSite
from .families import (
    ALL_RNG,
    ENTROPY_WITHOUT_SEED,
    NUMPY_RNG,
    SKLEARN_KFOLD,
    SKLEARN_SPLIT,
    STDLIB_RNG,
    TF_RNG,
    TORCH_RNG,
    framework_of,
    splitter_is_random,
)
from .types import Finding, Options, Severity


Check = Callable[[AnalysisResult, str, Options], List[Finding]]


@dataclass(frozen=True)
class Rule:
    id: str
    severity: Severity
    title: str
    description: str
    citation: str
    check: Check


# ---------------------------------------------------------------------------
# Framework-specific unseeded-call rules. The severity is HIGH for the
# scikit-learn split family (data-plumbing non-determinism breaks every
# downstream metric), MEDIUM for the general sampling families.
# ---------------------------------------------------------------------------

def _unseeded_calls_from(
    result: AnalysisResult,
    path: str,
    options: Options,
    accept: set,
    rule_id: str,
    severity: Severity,
    citation: str,
    hint: str,
) -> List[Finding]:
    findings: List[Finding] = []
    for call in result.calls:
        if call.dotted not in accept:
            continue
        if call.has_seeding_kwarg:
            continue
        if call.scope_seeded:
            continue
        findings.append(Finding(
            rule_id=rule_id,
            severity=severity,
            message=(
                framework_of(call.dotted)
                + " call '" + call.dotted
                + "' in scope '" + call.scope_name
                + "' runs while " + call.family
                + " is not seeded, and has no seed/random_state kwarg"
            ),
            subject=call.dotted,
            line=call.line,
            path=path,
            hint=hint,
            citation=citation,
        ))
    return findings


def _check_stdlib_unseeded(
    result: AnalysisResult, path: str, options: Options,
) -> List[Finding]:
    return _unseeded_calls_from(
        result, path, options,
        STDLIB_RNG,
        "SEED-001", Severity.MEDIUM,
        "Python stdlib random module docs",
        "Call random.seed(...) at module import or pass seed= explicitly.",
    )


def _check_numpy_unseeded(
    result: AnalysisResult, path: str, options: Options,
) -> List[Finding]:
    return _unseeded_calls_from(
        result, path, options,
        NUMPY_RNG,
        "SEED-002", Severity.MEDIUM,
        "NumPy numpy.random docs",
        "Call numpy.random.seed(...) or switch to numpy.random.default_rng(seed)"
        " and pass the Generator in explicitly.",
    )


def _check_torch_unseeded(
    result: AnalysisResult, path: str, options: Options,
) -> List[Finding]:
    return _unseeded_calls_from(
        result, path, options,
        TORCH_RNG,
        "SEED-003", Severity.MEDIUM,
        "PyTorch reproducibility notes",
        "Call torch.manual_seed(...) before any sampling (also"
        " torch.cuda.manual_seed_all on multi-GPU).",
    )


def _check_tf_unseeded(
    result: AnalysisResult, path: str, options: Options,
) -> List[Finding]:
    return _unseeded_calls_from(
        result, path, options,
        TF_RNG,
        "SEED-004", Severity.MEDIUM,
        "TensorFlow tf.random docs",
        "Call tf.random.set_seed(...) before any sampling, or pass"
        " seed=... to the sampling call.",
    )


def _splits_without_random_state(result: AnalysisResult) -> List[CallSite]:
    return [
        c for c in result.calls
        if c.dotted in SKLEARN_SPLIT
        and splitter_is_random(c.dotted, c.shuffle)
        and not c.has_seeding_kwarg
    ]


def _split_hint(call: CallSite) -> str:
    if call.dotted not in SKLEARN_KFOLD:
        return "Pass random_state=<int> explicitly."
    hint = (
        "Pass random_state=<int> together with shuffle=True; without"
        " shuffling scikit-learn raises an error for random_state."
    )
    if call.dotted.endswith(".GroupKFold"):
        hint += " For GroupKFold both need scikit-learn 1.6 or later."
    return hint


def _check_sklearn_split_unseeded(
    result: AnalysisResult, path: str, options: Options,
) -> List[Finding]:
    # Overriding severity: a train/test split without random_state is
    # the single most common reproducibility defect in the wild.
    findings: List[Finding] = []
    for call in _splits_without_random_state(result):
        # Without random_state scikit-learn draws from NumPy's global
        # generator. SEED-009 covers the case where that is seeded.
        if call.scope_seeded:
            continue
        findings.append(Finding(
            rule_id="SEED-005",
            severity=Severity.HIGH,
            message=(
                "scikit-learn call '" + call.dotted
                + "' in scope '" + call.scope_name
                + "' has no random_state and numpy is not seeded - the"
                " result will differ between runs"
            ),
            subject=call.dotted,
            line=call.line,
            path=path,
            hint=_split_hint(call),
            citation="scikit-learn train_test_split / shuffle docs",
        ))
    return findings


def _check_sklearn_split_global_seed(
    result: AnalysisResult, path: str, options: Options,
) -> List[Finding]:
    """SEED-009: a random split without random_state after NumPy's global
    generator was seeded. The split repeats only as long as the code
    before it draws the same amount from NumPy.
    """
    findings: List[Finding] = []
    for call in _splits_without_random_state(result):
        if not call.scope_seeded:
            continue
        findings.append(Finding(
            rule_id="SEED-009",
            severity=Severity.MEDIUM,
            message=(
                "scikit-learn call '" + call.dotted
                + "' in scope '" + call.scope_name
                + "' has no random_state and relies on the global numpy"
                " seed - the result changes if any other code draws from"
                " numpy first"
            ),
            subject=call.dotted,
            line=call.line,
            path=path,
            hint=_split_hint(call),
            citation="scikit-learn glossary, random_state",
        ))
    return findings


def _check_reseed_mid_function(
    result: AnalysisResult, path: str, options: Options,
) -> List[Finding]:
    """SEED-006: seeding the same family again inside a function is almost
    always a smell - it masks the entropy of the outer run or injects a
    per-call constant that defeats sampling diversity.
    """
    findings: List[Finding] = []
    for site in result.seeding_sites:
        if not site.reseeds:
            continue
        findings.append(Finding(
            rule_id="SEED-006",
            severity=Severity.INFO,
            message=(
                "seeding call '" + site.dotted
                + "' reseeds random numbers that function '"
                + site.scope_name
                + "' had already seeded - repeated per-call reseeding is"
                " almost always a smell"
            ),
            subject=site.scope_name,
            line=site.line,
            path=path,
            hint="Seed once per run at module import, not per call.",
            citation="Reproducibility practice; see NumPy new RNG guide",
        ))
    return findings


def _check_seeding_without_value(
    result: AnalysisResult, path: str, options: Options,
) -> List[Finding]:
    """SEED-008: a known seeding call was invoked with no seed value (no
    argument, or an explicit ``None`` literal). The Python stdlib
    ``random.seed(a=None)``, NumPy ``numpy.random.seed(seed=None)``, and
    ``numpy.random.default_rng(seed=None)`` all draw from fresh system
    entropy in that case, as do ``numpy.random.RandomState()`` and
    ``random.Random()``, so nothing is seeded and every subsequent RNG
    call is non-reproducible. The defect is particularly
    insidious because the file LOOKS seeded. The last two are left alone
    when the file seeds the new generator through its own ``seed`` method.
    """
    findings: List[Finding] = []
    for site in result.seeding_sites:
        if site.establishes_seed or site.dotted not in ENTROPY_WITHOUT_SEED:
            continue
        findings.append(Finding(
            rule_id="SEED-008",
            severity=Severity.HIGH,
            message=(
                "seeding call '" + site.dotted
                + "' in scope '" + site.scope_name
                + "' was invoked with no seed value (no argument, or"
                " seed=None) - the RNG state is drawn from fresh system"
                " entropy, not a reproducible seed"
            ),
            subject=site.dotted,
            line=site.line,
            path=path,
            hint="Pass an integer seed: e.g. random.seed(42),"
                 " np.random.seed(42), np.random.default_rng(42).",
            citation="Python stdlib random.seed docs; NumPy numpy.random"
                     " and default_rng docs",
        ))
    return findings


def _check_seed_defined_but_unused(
    result: AnalysisResult, path: str, options: Options,
) -> List[Finding]:
    """SEED-007: a seeding call appeared in the module, but nothing in it
    samples or uses a generator that it creates. Usually a left-over from
    refactoring - the config declares a seed, nothing samples with it.
    """
    findings: List[Finding] = []
    seeds = [s for s in result.seeding_sites if s.establishes_seed]
    if not seeds or result.uses_generator:
        return findings
    rng_calls_in_file = [
        c for c in result.calls
        if c.dotted in ALL_RNG and splitter_is_random(c.dotted, c.shuffle)
    ]
    if rng_calls_in_file:
        return findings
    seed = seeds[0]
    findings.append(Finding(
        rule_id="SEED-007",
        severity=Severity.INFO,
        message=(
            "seeding call '" + seed.dotted
            + "' is present but nothing in this module samples or uses"
            " a generator"
        ),
        subject=seed.dotted,
        line=seed.line,
        path=path,
        hint="If this is a config file or test harness, ignore. If this"
             " is production code, the seed is dead.",
        citation="Reproducibility practice",
    ))
    return findings


# ---------------------------------------------------------------------------
# Registry.
# ---------------------------------------------------------------------------

REGISTRY: List[Rule] = [
    Rule("SEED-001", Severity.MEDIUM,
         "Unseeded stdlib random call",
         "A call to random.<fn> runs while the stdlib generator is not"
         " seeded, without a seed= kwarg.",
         "Python stdlib random docs",
         _check_stdlib_unseeded),
    Rule("SEED-002", Severity.MEDIUM,
         "Unseeded numpy.random call",
         "A call to numpy.random.<fn> runs while NumPy's global generator"
         " is not seeded, without a seed= kwarg.",
         "NumPy numpy.random docs",
         _check_numpy_unseeded),
    Rule("SEED-003", Severity.MEDIUM,
         "Unseeded torch sampling call",
         "A call to torch.<fn> runs while the generator of its device is"
         " not seeded, without a generator= kwarg.",
         "PyTorch reproducibility notes",
         _check_torch_unseeded),
    Rule("SEED-004", Severity.MEDIUM,
         "Unseeded tf.random call",
         "A call to tf.random.<fn> runs while TensorFlow is not seeded,"
         " without a seed= kwarg.",
         "TensorFlow tf.random docs",
         _check_tf_unseeded),
    Rule("SEED-005", Severity.HIGH,
         "scikit-learn split without random_state",
         "A random split, shuffle or resample has no random_state, and"
         " NumPy's global generator is not seeded.",
         "scikit-learn train_test_split / shuffle docs",
         _check_sklearn_split_unseeded),
    Rule("SEED-006", Severity.INFO,
         "Reseed inside a function",
         "The same source of random numbers is seeded more than once in"
         " one function; repeated per-call reseeding is almost always a"
         " smell.",
         "Reproducibility practice",
         _check_reseed_mid_function),
    Rule("SEED-007", Severity.INFO,
         "Seed declared but never consumed",
         "A seeding call is present, but nothing in this module samples"
         " or uses a generator that it creates.",
         "Reproducibility practice",
         _check_seed_defined_but_unused),
    Rule("SEED-008", Severity.HIGH,
         "Seeding call has no seed value",
         "random.seed, numpy.random.seed, numpy.random.default_rng,"
         " numpy.random.RandomState or random.Random was invoked with no"
         " argument or an explicit None - the RNG state draws from system"
         " entropy and is NOT reproducible.",
         "Python stdlib random.seed docs; NumPy numpy.random and"
         " default_rng docs",
         _check_seeding_without_value),
    Rule("SEED-009", Severity.MEDIUM,
         "scikit-learn split relies on the global NumPy seed",
         "A random split, shuffle or resample has no random_state while"
         " NumPy's global generator is seeded; the result changes if any"
         " other code draws from NumPy first.",
         "scikit-learn glossary, random_state",
         _check_sklearn_split_global_seed),
]


def _run_check_once(
    check: Check,
    result: AnalysisResult,
    path: str,
    options: Options,
) -> List[Finding]:
    out: List[Finding] = []
    for f in check(result, path, options):
        if not options.rule_enabled(f.rule_id):
            continue
        if f.severity is Severity.INFO and not (
            options.include_info or options.strict
        ):
            continue
        out.append(f)
    return out


def run_all(
    result: AnalysisResult, path: str, options: Options,
) -> List[Finding]:
    seen: set = set()
    findings: List[Finding] = []
    for rule in REGISTRY:
        if rule.check in seen:
            continue
        seen.add(rule.check)
        findings.extend(_run_check_once(rule.check, result, path, options))
    return findings


__all__ = [
    "Check",
    "Rule",
    "REGISTRY",
    "run_all",
]
