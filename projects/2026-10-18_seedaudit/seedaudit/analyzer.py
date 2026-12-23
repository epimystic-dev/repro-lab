"""AST analyzer for seedaudit.

Parses a Python module and decides for every call site:

  * is this a known seeding call? (``random.seed``, ``np.random.seed``,
    ``torch.manual_seed``, ``tf.random.set_seed``, etc.) If so, which
    families of random numbers does it seed?
  * if a seeding call is invoked without a seed value or with an
    explicit ``None`` literal, record it as present but do NOT mark
    anything as seeded - the stdlib and NumPy docs say the RNG
    state is initialised from system entropy in that case and is
    therefore not reproducible.
  * is this a known RNG sampling call, and is its family seeded at this
    point?
  * if the sampling call carries a ``seed=`` / ``random_state=`` /
    ``generator=`` argument other than ``None``, treat it as locally
    seeded.

``families.py`` holds the tables of known calls, and ``flow.py`` works out
which families are seeded where.

The analyzer returns ``AnalysisResult`` which the rule module then
consumes. The analyzer is pure (does not emit findings itself); rules
are also pure. This separation is deliberate so a user can write a
custom rule without re-walking the tree.

Public documentation sources (paraphrased, not quoted beyond the
fifteen-word limit):

  * Python stdlib ``random`` module - names of sampling functions and
    ``random.seed``.
  * NumPy ``numpy.random`` - the legacy global API (``np.random.seed``,
    ``np.random.rand``, ``np.random.randn``, ``np.random.randint``,
    ``np.random.choice``, ``np.random.shuffle``, ``np.random.permutation``)
    and the separate generators ``default_rng`` and ``RandomState``.
  * PyTorch ``torch.manual_seed`` and sampling functions
    (``torch.rand``, ``torch.randn``, ``torch.randint``, etc.).
  * TensorFlow ``tf.random.set_seed`` and ``tf.random.*``.
  * ``set_seed`` in transformers and accelerate, ``seed_everything`` in
    Lightning, ``set_random_seed`` in Keras, ``seed_all`` and ``seeded``
    in seedline.
  * scikit-learn splitters and ``shuffle``/``resample`` carry a
    ``random_state`` parameter; K-fold splitters only use it together
    with ``shuffle=True``.
  * Python ``ast`` module.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from typing import Dict, FrozenSet, List, Mapping, Optional, Tuple

from .families import (
    ALL_RNG,
    NUMPY_RNG,
    SEEDING_CALLS,
    SEEDING_CALL_SEED_PARAM,
    SEEDING_KWARGS,
    SEEDING_POSITION,
    SKLEARN_SPLIT,
    STDLIB_RNG,
    TF_RNG,
    TORCH_RNG,
    family_of,
    framework_of,
)
from .flow import import_bindings, is_none, trace


# ---------------------------------------------------------------------------
# Shape results returned by the analyzer.
# ---------------------------------------------------------------------------

@dataclass
class CallSite:
    dotted: str
    line: int
    col: int
    # True also for a generator passed by position (SEEDING_POSITION).
    has_seeding_kwarg: bool
    scope_name: str
    # True if the family of this call is seeded at this point.
    scope_seeded: bool
    # True if a reseed happened in the SAME function before this call.
    reseeded_mid_function: bool = False
    # The source of random numbers this call draws from.
    family: str = ""
    # The ``shuffle`` keyword: "absent", "true", "false" or "other".
    shuffle: str = "absent"


@dataclass
class SeedingSite:
    dotted: str
    line: int
    col: int
    scope_name: str
    is_module_level: bool
    # True also for a generator that gets its seed later, through its own
    # ``seed`` method.
    establishes_seed: bool = True
    # The families seeded; empty for a call that creates a generator.
    families: Tuple[str, ...] = ()
    # True for the first call in a function that seeds a family which the
    # function had already seeded.
    reseeds: bool = False


@dataclass
class AnalysisResult:
    """What the AST walk produces for one source file."""
    calls: List[CallSite] = field(default_factory=list)
    seeding_sites: List[SeedingSite] = field(default_factory=list)
    aliases: Dict[str, str] = field(default_factory=dict)
    syntax_error: Optional[str] = None
    # A generator or key that this file creates is used in this file.
    uses_generator: bool = False


def _collect_aliases(tree: ast.AST) -> Dict[str, str]:
    """Walk imports once to build name->canonical-dotted-path.

    Handles:
      import numpy                       -> numpy -> numpy
      import numpy as np                 -> np -> numpy
      from numpy import random           -> random -> numpy.random
      from numpy import random as nr     -> nr -> numpy.random
      from numpy.random import default_rng -> default_rng -> numpy.random.default_rng
    """
    aliases: Dict[str, str] = {}
    for n in ast.walk(tree):
        aliases.update(import_bindings(n))
    return aliases


def _has_seeding_kwarg(call: ast.Call, dotted: str) -> bool:
    values = [kw.value for kw in call.keywords if kw.arg in SEEDING_KWARGS]
    position = SEEDING_POSITION.get(dotted)
    if position is not None:
        values.extend(call.args[position:position + 1])
    return any(not is_none(value) for value in values)


def _shuffle(call: ast.Call) -> str:
    for kw in call.keywords:
        if kw.arg == "shuffle":
            literal = getattr(kw.value, "value", None)
            if literal is True:
                return "true"
            if literal is False:
                return "false"
            return "other"
    return "absent"


def _on_cuda(call: ast.Call) -> bool:
    """True if ``cuda`` appears in the ``device=`` argument."""
    for kw in call.keywords:
        if kw.arg != "device":
            continue
        for n in ast.walk(kw.value):
            for attr in ("value", "id", "attr"):
                text = getattr(n, attr, None)
                if isinstance(text, str) and "cuda" in text:
                    return True
    return False


def analyze(
    source: str,
    path: str = "<source>",
    seeding_calls: Optional[Mapping[str, FrozenSet[str]]] = None,
) -> AnalysisResult:
    """Parse ``source`` and return the AnalysisResult.

    ``seeding_calls`` maps the dotted path of further seeding helpers to
    the families they seed (see --seeding-call).

    Source that cannot be parsed, or that is nested too deeply to walk, is
    captured in ``syntax_error``, not raised - so the caller can keep
    scanning other files in a batch.
    """
    try:
        tree = ast.parse(source)
        flow = trace(tree, dict(seeding_calls or {}))
    except (SyntaxError, ValueError, RecursionError, MemoryError) as e:
        return AnalysisResult(syntax_error=str(e) or type(e).__name__)
    result = AnalysisResult(
        aliases=_collect_aliases(tree),
        uses_generator=flow.uses_generator,
    )
    for scope in flow.scopes:
        for site in scope.sites:
            result.seeding_sites.append(SeedingSite(
                dotted=site.dotted,
                line=site.node.lineno,
                col=site.node.col_offset,
                scope_name=scope.name,
                is_module_level=scope.is_module,
                establishes_seed=site.establishes_seed,
                families=tuple(sorted(site.families)),
                reseeds=site.reseeds,
            ))
        for event in scope.events:
            if event.kind != "sample":
                continue
            family = family_of(event.dotted, _on_cuda(event.node))
            result.calls.append(CallSite(
                dotted=event.dotted,
                line=event.node.lineno,
                col=event.node.col_offset,
                has_seeding_kwarg=_has_seeding_kwarg(event.node, event.dotted),
                scope_name=scope.name,
                scope_seeded=family in event.seeded,
                reseeded_mid_function=event.after_reseed,
                family=family,
                shuffle=_shuffle(event.node),
            ))
    result.calls.sort(key=lambda c: (c.line, c.col))
    result.seeding_sites.sort(key=lambda c: (c.line, c.col))
    return result


__all__ = [
    "CallSite",
    "SeedingSite",
    "AnalysisResult",
    "analyze",
    "framework_of",
    "SEEDING_CALLS",
    "STDLIB_RNG",
    "NUMPY_RNG",
    "TORCH_RNG",
    "TF_RNG",
    "SKLEARN_SPLIT",
    "ALL_RNG",
    "SEEDING_KWARGS",
    "SEEDING_CALL_SEED_PARAM",
]
