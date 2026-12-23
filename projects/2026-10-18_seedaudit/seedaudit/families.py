"""Which library calls seed, sample from or create a random generator.

A family is one independent source of random numbers. Seeding one family
says nothing about the others: ``random.seed(0)`` leaves NumPy's global
generator unseeded. The tables below follow each library's public
documentation; ``analyzer.py`` lists the sources.
"""

from __future__ import annotations

from typing import Dict, FrozenSet, List, Set, Tuple


STDLIB = "stdlib"
NUMPY = "numpy"            # NumPy's legacy global generator
TORCH_CPU = "torch-cpu"
TORCH_CUDA = "torch-cuda"
TENSORFLOW = "tensorflow"

FAMILIES: Tuple[str, ...] = (
    STDLIB, NUMPY, TORCH_CPU, TORCH_CUDA, TENSORFLOW,
)

# Names accepted by --seeding-call. "torch" stands for both families.
FAMILY_NAMES: Dict[str, Tuple[str, ...]] = {
    **{f: (f,) for f in FAMILIES},
    "torch": (TORCH_CPU, TORCH_CUDA),
}

_TORCH = frozenset({TORCH_CPU, TORCH_CUDA})
_STDLIB_NUMPY_TORCH = frozenset({STDLIB, NUMPY}) | _TORCH
_KERAS = frozenset({STDLIB, NUMPY, TENSORFLOW})

# Lightning documents that seed_everything() without a value reads
# PL_GLOBAL_SEED and otherwise uses 0; None is that parameter's default.
SEEDS_WITHOUT_VALUE: Set[str] = {
    "lightning.seed_everything",
    "lightning.pytorch.seed_everything",
    "lightning.fabric.seed_everything",
    "pytorch_lightning.seed_everything",
}

# Calls that seed global generators, and the families they seed.
SEEDED_FAMILIES: Dict[str, FrozenSet[str]] = {
    "random.seed": frozenset({STDLIB}),
    "numpy.random.seed": frozenset({NUMPY}),
    "torch.manual_seed": _TORCH,
    "torch.random.manual_seed": _TORCH,
    "torch.cuda.manual_seed": frozenset({TORCH_CUDA}),
    "torch.cuda.manual_seed_all": frozenset({TORCH_CUDA}),
    "tensorflow.random.set_seed": frozenset({TENSORFLOW}),
    "tensorflow.set_random_seed": frozenset({TENSORFLOW}),
    "transformers.set_seed": _STDLIB_NUMPY_TORCH,
    "transformers.trainer_utils.set_seed": _STDLIB_NUMPY_TORCH,
    "accelerate.utils.set_seed": _STDLIB_NUMPY_TORCH,
    "keras.utils.set_random_seed": _KERAS,
    "tensorflow.keras.utils.set_random_seed": _KERAS,
    "seedline.seed_all": _STDLIB_NUMPY_TORCH,
    **{name: _STDLIB_NUMPY_TORCH for name in SEEDS_WITHOUT_VALUE},
}

# Context managers that seed for the body of their ``with`` block and
# restore the earlier state on exit.
SCOPED_SEEDING: Dict[str, FrozenSet[str]] = {
    "seedline.seeded": _STDLIB_NUMPY_TORCH,
}

# Calls that create a separate generator or key and seed no family.
GENERATOR_CALLS: Set[str] = {
    "numpy.random.default_rng",
    "numpy.random.RandomState",
    "random.Random",
    "jax.random.PRNGKey",
    "jax.random.key",
}

# Generators that can be seeded after they are created, through their own
# ``seed`` method. NumPy's ``Generator`` has no such method.
RESEEDABLE_GENERATORS: Set[str] = {
    "numpy.random.RandomState",
    "random.Random",
}

SEEDING_CALLS: Set[str] = (
    set(SEEDED_FAMILIES) | set(SCOPED_SEEDING) | GENERATOR_CALLS
)

# Calls that fall back to fresh system entropy when they get no seed or
# the literal ``None``.
ENTROPY_WITHOUT_SEED: Set[str] = {
    "random.seed",
    "numpy.random.seed",
    "numpy.random.default_rng",
    "numpy.random.RandomState",
    "random.Random",
}

# Keyword that carries the seed value, where it is not ``seed``. Every
# seeding call also accepts the seed as its first positional argument.
SEEDING_CALL_SEED_PARAM: Dict[str, str] = {
    **{name: "seed" for name in SEEDING_CALLS},
    "random.seed": "a",
    "random.Random": "x",
}

# Canonical RNG sampling calls grouped by framework. Framework key names
# are used in rule messages.
STDLIB_RNG: Set[str] = {
    "random.random",
    "random.uniform",
    "random.randint",
    "random.randrange",
    "random.getrandbits",
    "random.randbytes",
    "random.choice",
    "random.choices",
    "random.sample",
    "random.shuffle",
    "random.gauss",
    "random.normalvariate",
    "random.triangular",
    "random.betavariate",
    "random.binomialvariate",
    "random.expovariate",
    "random.gammavariate",
    "random.lognormvariate",
    "random.vonmisesvariate",
    "random.paretovariate",
    "random.weibullvariate",
}

NUMPY_RNG: Set[str] = {
    "numpy.random.rand",
    "numpy.random.randn",
    "numpy.random.randint",
    "numpy.random.random_integers",
    "numpy.random.bytes",
    "numpy.random.choice",
    "numpy.random.permutation",
    "numpy.random.shuffle",
    "numpy.random.random",
    "numpy.random.random_sample",
    "numpy.random.ranf",
    "numpy.random.sample",
    "numpy.random.uniform",
    "numpy.random.normal",
    "numpy.random.standard_normal",
    "numpy.random.beta",
    "numpy.random.binomial",
    "numpy.random.chisquare",
    "numpy.random.dirichlet",
    "numpy.random.exponential",
    "numpy.random.f",
    "numpy.random.gamma",
    "numpy.random.geometric",
    "numpy.random.gumbel",
    "numpy.random.hypergeometric",
    "numpy.random.laplace",
    "numpy.random.logistic",
    "numpy.random.lognormal",
    "numpy.random.logseries",
    "numpy.random.multinomial",
    "numpy.random.multivariate_normal",
    "numpy.random.negative_binomial",
    "numpy.random.noncentral_chisquare",
    "numpy.random.noncentral_f",
    "numpy.random.pareto",
    "numpy.random.poisson",
    "numpy.random.power",
    "numpy.random.rayleigh",
    "numpy.random.standard_cauchy",
    "numpy.random.standard_exponential",
    "numpy.random.standard_gamma",
    "numpy.random.standard_t",
    "numpy.random.triangular",
    "numpy.random.vonmises",
    "numpy.random.wald",
    "numpy.random.weibull",
    "numpy.random.zipf",
}

TORCH_RNG: Set[str] = {
    "torch.rand",
    "torch.rand_like",
    "torch.randn",
    "torch.randn_like",
    "torch.randint",
    "torch.randint_like",
    "torch.randperm",
    "torch.multinomial",
    "torch.bernoulli",
    "torch.normal",
    "torch.poisson",
    "torch.utils.data.random_split",
}

TF_RNG: Set[str] = {
    "tensorflow.random.uniform",
    "tensorflow.random.normal",
    "tensorflow.random.shuffle",
    "tensorflow.random.categorical",
    "tensorflow.random.poisson",
}

# scikit-learn calls that carry an authoritative ``random_state`` kwarg.
# K-fold splitters are deterministic unless they are told to shuffle.
SKLEARN_KFOLD: Set[str] = {
    "sklearn.model_selection.KFold",
    "sklearn.model_selection.StratifiedKFold",
    "sklearn.model_selection.StratifiedGroupKFold",
    "sklearn.model_selection.GroupKFold",
}

SKLEARN_SPLIT: Set[str] = SKLEARN_KFOLD | {
    "sklearn.model_selection.train_test_split",
    "sklearn.model_selection.ShuffleSplit",
    "sklearn.model_selection.StratifiedShuffleSplit",
    "sklearn.model_selection.GroupShuffleSplit",
    "sklearn.model_selection.RepeatedKFold",
    "sklearn.model_selection.RepeatedStratifiedKFold",
    "sklearn.utils.shuffle",
    "sklearn.utils.resample",
}

ALL_RNG: Set[str] = (
    STDLIB_RNG | NUMPY_RNG | TORCH_RNG | TF_RNG | SKLEARN_SPLIT
)

# Keywords on RNG calls that locally seed the result (so the call does
# not require a global seed to be reproducible). These are the public,
# documented keyword names. The literal ``None`` does not count.
SEEDING_KWARGS: Set[str] = {
    "seed", "random_state", "generator", "rng",
}

# RNG calls that also take one of these as a positional argument, and its
# index.
SEEDING_POSITION: Dict[str, int] = {
    "torch.utils.data.random_split": 2,
}

# Framework label by dotted prefix - used in rule messages.
FRAMEWORK_OF: List[Tuple[str, str]] = [
    ("sklearn.", "scikit-learn"),
    ("numpy.", "numpy"),
    ("torch.", "torch"),
    ("tensorflow.", "tensorflow"),
    ("jax.", "jax"),
    ("random.", "stdlib random"),
]


def framework_of(dotted: str) -> str:
    for prefix, label in FRAMEWORK_OF:
        if dotted.startswith(prefix):
            return label
    return "unknown"


def family_of(dotted: str, on_cuda: bool = False) -> str:
    """The family a sampling call draws from. scikit-learn uses NumPy's
    global generator when it gets no ``random_state``.
    """
    if dotted in STDLIB_RNG:
        return STDLIB
    if dotted in TORCH_RNG:
        return TORCH_CUDA if on_cuda else TORCH_CPU
    if dotted in TF_RNG:
        return TENSORFLOW
    return NUMPY


def splitter_is_random(dotted: str, shuffle: str) -> bool:
    """Whether a scikit-learn call involves randomness, given the state of
    its ``shuffle`` keyword (see ``CallSite.shuffle``).
    """
    if dotted in SKLEARN_KFOLD:
        return shuffle not in ("absent", "false")
    if dotted == "sklearn.model_selection.train_test_split":
        return shuffle != "false"
    return True
