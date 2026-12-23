"""Library helpers, splitters, generators and --seeding-call."""

from __future__ import annotations

import contextlib
import io
import os
import unittest

from seedaudit.families import (
    ALL_RNG,
    FAMILIES,
    GENERATOR_CALLS,
    SCOPED_SEEDING,
    SEEDED_FAMILIES,
)
from seedaudit.types import Options

from tests.support import rule_ids, run_cli, scan_string, write_temp


# One sampling call per family, and the rule that reports it.
SAMPLES = {
    "stdlib": ("random.random()", "SEED-001"),
    "numpy": ("numpy.random.rand()", "SEED-002"),
    "torch-cpu": ("torch.rand(2)", "SEED-003"),
    "torch-cuda": ("torch.rand(2, device='cuda')", "SEED-003"),
    "tensorflow": ("tensorflow.random.uniform([2])", "SEED-004"),
}
IMPORTS = (
    "import random, numpy, torch, tensorflow, transformers, accelerate\n"
    "import lightning, pytorch_lightning, keras, seedline, jax\n"
)
ALL_TORCH = {"torch-cpu", "torch-cuda"}
GENERAL = {"stdlib", "numpy"} | ALL_TORCH
EXPECTED = {
    "random.seed": {"stdlib"},
    "numpy.random.seed": {"numpy"},
    "torch.manual_seed": ALL_TORCH,
    "torch.random.manual_seed": ALL_TORCH,
    "torch.cuda.manual_seed": {"torch-cuda"},
    "torch.cuda.manual_seed_all": {"torch-cuda"},
    "tensorflow.random.set_seed": {"tensorflow"},
    "tensorflow.set_random_seed": {"tensorflow"},
    "transformers.set_seed": GENERAL,
    "transformers.trainer_utils.set_seed": GENERAL,
    "accelerate.utils.set_seed": GENERAL,
    "lightning.seed_everything": GENERAL,
    "lightning.pytorch.seed_everything": GENERAL,
    "lightning.fabric.seed_everything": GENERAL,
    "pytorch_lightning.seed_everything": GENERAL,
    "keras.utils.set_random_seed": {"stdlib", "numpy", "tensorflow"},
    "tensorflow.keras.utils.set_random_seed":
        {"stdlib", "numpy", "tensorflow"},
    "seedline.seed_all": GENERAL,
}


def _ids(source, **options):
    return rule_ids(scan_string(source, options=Options(**options)))


class SeededFamiliesTests(unittest.TestCase):
    def _unseeded_after(self, first_lines, indent=""):
        """The families whose sampling call is reported."""
        out = set()
        for family, (call, rule_id) in SAMPLES.items():
            ids = _ids(IMPORTS + first_lines + indent + call + "\n",
                       disabled=("SEED-008",))
            self.assertIn(ids, ((), (rule_id,)), call)
            if ids:
                out.add(family)
        return out

    def test_the_expectations_cover_the_table(self):
        self.assertEqual(set(EXPECTED), set(SEEDED_FAMILIES))

    def test_each_helper_seeds_exactly_its_families(self):
        for helper, families in EXPECTED.items():
            with self.subTest(helper):
                self.assertEqual(
                    self._unseeded_after(helper + "(0)\n"),
                    set(FAMILIES) - families)

    def test_no_helper_counts_with_none(self):
        for helper in EXPECTED:
            if helper.endswith("seed_everything"):
                continue
            with self.subTest(helper):
                self.assertEqual(
                    self._unseeded_after(helper + "(None)\n"),
                    set(FAMILIES))

    def test_seed_everything_without_a_value(self):
        # Lightning then reads PL_GLOBAL_SEED, and otherwise uses 0. None
        # is the documented default of the parameter.
        for call in ("lightning.seed_everything()",
                     "pytorch_lightning.seed_everything(None)",
                     "lightning.pytorch.seed_everything(workers=True)"):
            with self.subTest(call):
                self.assertEqual(
                    self._unseeded_after(call + "\n"), {"tensorflow"})

    def test_seeded_block(self):
        self.assertEqual(set(SCOPED_SEEDING), {"seedline.seeded"})
        self.assertEqual(
            self._unseeded_after("with seedline.seeded(0):\n", "    "),
            {"tensorflow"})

    def test_generators_and_keys_seed_no_family(self):
        for maker in GENERATOR_CALLS:
            with self.subTest(maker):
                self.assertEqual(
                    self._unseeded_after("g = " + maker + "(0)\n"),
                    set(FAMILIES))


class SamplingListTests(unittest.TestCase):
    ADDED = {
        "numpy.random": (
            "bytes chisquare dirichlet f geometric gumbel hypergeometric"
            " laplace logistic lognormal logseries multivariate_normal"
            " negative_binomial noncentral_chisquare noncentral_f pareto"
            " power random_integers ranf rayleigh sample standard_cauchy"
            " standard_exponential standard_gamma standard_t triangular"
            " vonmises wald weibull zipf"),
        "random": "getrandbits randbytes binomialvariate",
        "torch": "rand_like randn_like randint_like",
        "torch.utils.data": "random_split",
    }

    def test_added_calls_are_reported(self):
        rule = {"numpy.random": "SEED-002", "random": "SEED-001"}
        for module, names in self.ADDED.items():
            for name in names.split():
                dotted = module + "." + name
                self.assertIn(dotted, ALL_RNG)
                self.assertEqual(
                    _ids("import " + module + "\n" + dotted + "(3)\n"),
                    (rule.get(module, "SEED-003"),), dotted)


class PositionalGeneratorTests(unittest.TestCase):
    def test_random_split(self):
        for last, expected in (
            (", torch.Generator().manual_seed(42)", ()),
            (", g", ()),
            (", None", ("SEED-003",)),
            ("", ("SEED-003",)),
        ):
            self.assertEqual(
                _ids("import torch\n"
                     "from torch.utils.data import random_split\n"
                     "a, b = random_split(ds, [8, 2]" + last + ")\n"),
                expected, last)


class SplitterTests(unittest.TestCase):
    IMPORTS = (
        "import numpy as np\n"
        "from sklearn.model_selection import (\n"
        "    KFold, StratifiedKFold, StratifiedGroupKFold, GroupKFold,\n"
        "    train_test_split, ShuffleSplit)\n"
        "from sklearn.utils import resample\n"
    )

    def _check(self, call, before, after):
        self.assertEqual(_ids(self.IMPORTS + call + "\n"), before, call)
        self.assertEqual(
            _ids(self.IMPORTS + "np.random.seed(0)\n" + call + "\n"),
            after, call)

    def test_no_randomness(self):
        for call in (
            "KFold(n_splits=5)",
            "StratifiedKFold(5)",
            "StratifiedGroupKFold(5, shuffle=False)",
            "GroupKFold(5)",
            "train_test_split(x, shuffle=False)",
        ):
            self._check(call, (), ())

    def test_random_without_random_state(self):
        for call in (
            "KFold(5, shuffle=True)",
            "GroupKFold(5, shuffle=flag)",
            "KFold(5, shuffle=True, random_state=None)",
            "train_test_split(x)",
            "train_test_split(x, random_state=None)",
            "ShuffleSplit(5)",
            "resample(x)",
        ):
            self._check(call, ("SEED-005",), ("SEED-009",))

    def test_random_state_given(self):
        self._check("KFold(5, shuffle=True, random_state=0)", (), ())
        self._check("train_test_split(x, random_state=seed)", (), ())

    def test_only_a_numpy_seed_counts(self):
        self.assertEqual(
            _ids(self.IMPORTS + "import random\nrandom.seed(0)\n"
                 "train_test_split(x)\n"), ("SEED-005",))

    def test_hint_does_not_lead_to_a_scikit_learn_error(self):
        def hint(call):
            return scan_string(self.IMPORTS + call + "\n")[0].hint
        self.assertIn("together with shuffle=True",
                      hint("KFold(5, shuffle=True)"))
        self.assertNotIn("1.6", hint("KFold(5, shuffle=True)"))
        self.assertIn("1.6", hint("GroupKFold(5, shuffle=True)"))
        self.assertNotIn("shuffle=True", hint("train_test_split(x)"))


class GeneratorTests(unittest.TestCase):
    NP = "import numpy as np\nimport random\n"

    def _info(self, source):
        return _ids(self.NP + source, include_info=True)

    def test_used_generator_is_silent(self):
        for source in (
            "rng = np.random.default_rng(42)\nrng.normal()\n",
            "rs = np.random.RandomState(1)\ntrain(rs)\n",
            "r = random.Random(1)\nr.random()\n",
            "def make():\n    r = random.Random(1)\n    return r\n",
            "def make():\n    return np.random.default_rng(1)\n",
            "np.random.default_rng(1).normal()\n",
            "rng = np.random.default_rng(1)\n"
            "def f():\n    return rng.normal()\n",
            "class A:\n    def __init__(self):\n"
            "        self.rng = np.random.default_rng(1)\n"
            "    def f(self):\n        return self.rng.normal()\n",
            "class A:\n    rng = np.random.default_rng(1)\n"
            "    def f(self):\n        return self.rng.normal()\n",
            "import jax\nkey = jax.random.PRNGKey(0)\n"
            "jax.random.normal(key)\n",
        ):
            self.assertEqual(self._info(source), (), source)

    def test_unused_generator_is_a_dead_seed(self):
        for source in (
            "rng = np.random.default_rng(42)\n",
            "np.random.default_rng(42)\n",
            # Another function's parameter of the same name.
            "rng = np.random.default_rng(42)\n"
            "def f(rng):\n    return rng.normal()\n",
        ):
            self.assertEqual(self._info(source), ("SEED-007",), source)

    def test_generator_without_a_seed(self):
        for call in ("np.random.RandomState()", "random.Random()",
                     "np.random.RandomState(None)", "random.Random(x=None)",
                     "np.random.RandomState(seed=None)"):
            self.assertEqual(
                self._info("g = " + call + "\ng.random()\n"),
                ("SEED-008",), call)

    def test_generator_seeded_through_its_own_method(self):
        for source in (
            "rng = random.Random()\nrng.seed(42)\nrng.random()\n",
            "rng = random.Random(None)\nrng.seed(a=42)\nrng.random()\n",
            "rs = np.random.RandomState()\nrs.seed(seed=42)\nrs.normal()\n",
            "a = b = random.Random()\nb.seed(42)\na.random()\n",
            "class A:\n    def __init__(self, seed):\n"
            "        self.rng = random.Random()\n"
            "        self.rng.seed(seed)\n"
            "    def f(self):\n        return self.rng.random()\n",
            "class A:\n    rng = random.Random()\n"
            "    def reset(self, seed):\n        self.rng.seed(seed)\n",
            "rng = random.Random()\n"
            "def fix(seed):\n    rng.seed(seed)\n",
        ):
            self.assertEqual(self._info(source), (), source)

    def test_generator_still_without_a_seed(self):
        for source in (
            "rng = random.Random()\nrng.seed()\n",
            "rng = random.Random()\nrng.seed(None)\n",
            "rng = random.Random()\nrng.seed(a=None)\n",
            "rng = random.Random()\nrng.seed(version=2)\n",
            # NumPy's Generator has no seed method.
            "rng = np.random.default_rng()\nrng.seed(42)\n",
            # Another generator, a parameter of the same name, and a
            # library module that is called like the attribute.
            "a = random.Random()\nb = random.Random(1)\n"
            "b.seed(42)\na.random()\n",
            "rng = random.Random()\n"
            "def fix(rng):\n    rng.seed(42)\n",
            "class A:\n    def __init__(self):\n"
            "        self.random = random.Random()\n"
            "np.random.seed(42)\nnp.random.rand()\n",
            "import cupy\nclass A:\n    def __init__(self):\n"
            "        self.random = random.Random()\n"
            "cupy.random.seed(42)\n",
        ):
            self.assertEqual(
                _ids(self.NP + source), ("SEED-008",), source)

    def test_several_generators_are_not_a_reseed(self):
        self.assertEqual(self._info(
            "def f():\n"
            "    a = np.random.default_rng(1)\n"
            "    b = np.random.default_rng(2)\n"
            "    return a.normal() + b.normal()\n"), ())


class ReseedAndDeadSeedTests(unittest.TestCase):
    def _info(self, source):
        return _ids(IMPORTS + source, include_info=True)

    def test_seeding_every_library_once_is_not_a_reseed(self):
        self.assertEqual(self._info(
            "def fix(s):\n"
            "    random.seed(s)\n"
            "    numpy.random.seed(s)\n"
            "    torch.manual_seed(s)\n"
            "    torch.cuda.manual_seed_all(s)\n"
            "    tensorflow.random.set_seed(s)\n"
            "    return numpy.random.rand()\n"), ())

    def test_seeding_every_torch_device_is_not_a_reseed(self):
        one, every = "torch.cuda.manual_seed", "torch.cuda.manual_seed_all"
        for calls, expected in (
            (("torch.manual_seed", one, every), ()),
            (("torch.manual_seed", every, one), ()),
            ((one, every, "torch.manual_seed"), ()),
            (("transformers.set_seed", one, every), ()),
            ((one, every, one), ("SEED-006",)),
            (("torch.manual_seed", every, every), ("SEED-006",)),
            (("torch.manual_seed", one, every, "torch.manual_seed"),
             ("SEED-006",)),
        ):
            self.assertEqual(self._info(
                "def fix(s):\n"
                + "".join("    " + call + "(s)\n" for call in calls)
                + "    return torch.rand(2, device='cuda')\n"),
                expected, calls)

    def test_same_family_twice_is_one_finding_per_function(self):
        self.assertEqual(self._info(
            "def f():\n"
            "    numpy.random.seed(1)\n"
            "    random.seed(1)\n"
            "    numpy.random.seed(2)\n"
            "    numpy.random.seed(3)\n"
            "    return numpy.random.rand()\n"), ("SEED-006",))

    def test_helper_and_library_seed_the_same_family(self):
        self.assertEqual(self._info(
            "def f():\n"
            "    transformers.set_seed(1)\n"
            "    numpy.random.seed(1)\n"
            "    return numpy.random.rand()\n"), ("SEED-006",))

    def test_a_splitter_that_does_not_shuffle_leaves_the_seed_dead(self):
        self.assertEqual(self._info(
            "from sklearn.model_selection import KFold\n"
            "numpy.random.seed(0)\nKFold(5)\n"), ("SEED-007",))


class SeedingCallOptionTests(unittest.TestCase):
    SOURCE = (
        "import random\nimport numpy as np\nimport torch\n"
        "from mypkg.util import fix_seeds\n"
        "fix_seeds(%s)\n"
        "random.random()\nnp.random.rand()\ntorch.rand(2)\n"
        "torch.rand(2, device='cuda')\n"
    )

    def _run(self, value, *argv):
        _d, path = write_temp(self.SOURCE % value)
        rc, out, _err = run_cli(list(argv) + [path])
        return rc, [ln.split()[1] for ln in out.splitlines()
                    if ln.startswith("MEDIUM")]

    def test_helper_from_another_module(self):
        option = "--seeding-call"
        name = "mypkg.util.fix_seeds="
        self.assertEqual(
            self._run("1"),
            (1, ["SEED-001", "SEED-002", "SEED-003", "SEED-003"]))
        self.assertEqual(
            self._run("1", option, name + "stdlib,numpy"),
            (1, ["SEED-003", "SEED-003"]))
        self.assertEqual(
            self._run("", option, name + "stdlib,numpy,torch"), (0, []))
        self.assertEqual(
            self._run("1", option, name + "stdlib,numpy",
                      option, name + "torch-cpu"), (1, ["SEED-003"]))
        self.assertEqual(
            self._run("None", option, name + "stdlib,numpy,torch")[0], 1)

    def test_relative_import(self):
        _d, path = write_temp(
            "import random\nfrom .util import fix\nfix(1)\n"
            "random.random()\n")
        self.assertEqual(run_cli([path])[0], 1)
        self.assertEqual(
            run_cli(["--seeding-call", ".util.fix=stdlib", path])[0], 0)

    def _usage_error(self, *argv):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as caught:
                run_cli(argv)
        self.assertEqual(caught.exception.code, 2, argv)
        return err.getvalue()

    def test_usage_errors(self):
        for value in ("a.b=cupy", "a.b=", "a.b", "=numpy", "a b=numpy",
                      "a.b=numpy,"):
            self._usage_error("--seeding-call", value, "x.py")
        self.assertIn("torch-cuda", self._usage_error(
            "--seeding-call", "a.b=cupy", "x.py"))

    def test_unknown_rule_ids(self):
        for option in ("--only", "--disable"):
            for rule_id in ("SEED-999", "seed-001", "SEED-000"):
                self.assertIn("unknown rule id", self._usage_error(
                    option, rule_id, "x.py"))


class InputTests(unittest.TestCase):
    def _rc_and_ids(self, path):
        rc, out, _err = run_cli([path])
        self.assertNotIn("Traceback", out)
        return rc, "HIGH SEED-000" in out

    def test_unusable_input_exits_two(self):
        for name, content in (
            ("syntax.py", "def broken(:\n"),
            ("null.py", "x = 1\0\n"),
            ("deep.py", "x = 1" + " + 1" * 20000 + "\n"),
        ):
            with self.subTest(name):
                _d, path = write_temp(content, name)
                self.assertEqual(self._rc_and_ids(path), (2, True))

    def test_unreadable_path_exits_two(self):
        directory, _path = write_temp("")
        self.assertEqual(
            self._rc_and_ids(os.path.join(directory, "missing.py")),
            (2, True))

    def test_byte_order_mark(self):
        _d, path = write_temp(
            chr(0xFEFF) + "import random\nrandom.random()\n")
        rc, out, _err = run_cli([path])
        self.assertEqual(rc, 1)
        self.assertIn("SEED-001", out)
        self.assertNotIn("SEED-000", out)


if __name__ == "__main__":
    unittest.main()
