"""Where in a file is each family seeded? Reported and silent cases."""

from __future__ import annotations

import unittest

from seedaudit.analyzer import analyze
from seedaudit.types import Options

from tests.support import rule_ids, scan_string


NP = "import numpy as np\n"
RAND = "np.random.rand(3)\n"
SAMPLE = "def sample():\n    return np.random.rand(3)\n"


class _FlowCase(unittest.TestCase):
    def assert_ids(self, source, *expected, **options):
        found = rule_ids(scan_string(source, options=Options(**options)))
        self.assertEqual(sorted(found), sorted(expected), source)


class NumpyIsNotSeededTests(_FlowCase):
    def test_stdlib_seed(self):
        self.assert_ids(
            "import random\n" + NP + "random.seed(0)\n" + RAND, "SEED-002")

    def test_default_rng(self):
        self.assert_ids(
            NP + "rng = np.random.default_rng(42)\n"
            "np.random.permutation(3)\n", "SEED-002")

    def test_jax_key(self):
        self.assert_ids(
            "import jax\n" + NP + "key = jax.random.PRNGKey(0)\n"
            "np.random.normal()\n", "SEED-002")

    def test_torch_seed(self):
        self.assert_ids(
            "import torch\n" + NP + "torch.manual_seed(0)\n" + RAND,
            "SEED-002")

    def test_call_before_the_main_guard_that_seeds(self):
        self.assert_ids(
            NP + SAMPLE + "sample()\n"
            "if __name__ == '__main__':\n    np.random.seed(0)\n",
            "SEED-002")

    def test_local_helper_called_with_none(self):
        helper = NP + "def set_seed(seed):\n    np.random.seed(seed)\n"
        self.assert_ids(helper + "set_seed(None)\n" + RAND, "SEED-002")
        self.assert_ids(helper + "set_seed(seed=None)\n" + RAND, "SEED-002")
        self.assert_ids(helper + "set_seed(seed=0)\n" + RAND)

    def test_after_a_seeded_block(self):
        self.assert_ids(
            NP + "from seedline import seeded\n"
            "with seeded(0):\n    pass\n" + RAND, "SEED-002")

    def test_seeded_outside_a_with_statement(self):
        self.assert_ids(
            NP + "from seedline import seeded\nseeded(0)\n" + RAND,
            "SEED-002")

    def test_call_through_another_function_before_the_seed(self):
        self.assert_ids(
            NP + SAMPLE + "def a():\n    sample()\n"
            "a()\nnp.random.seed(0)\n", "SEED-002")

    def test_only_one_of_two_callers_seeds(self):
        self.assert_ids(
            NP + SAMPLE
            + "def a():\n    np.random.seed(0)\n    sample()\n"
            "def b():\n    sample()\n", "SEED-002")

    def test_function_passed_on_before_the_seed(self):
        self.assert_ids(
            NP + SAMPLE + "map(sample, xs)\nnp.random.seed(0)\n",
            "SEED-002")

    def test_functions_that_only_call_each_other(self):
        group = (
            NP + "def a():\n    b()\n"
            "def b():\n    np.random.rand()\n    a()\n")
        self.assert_ids(group, "SEED-002")
        self.assert_ids(group + "np.random.seed(0)\n")

    def test_a_group_member_starts_with_the_seeds_of_the_file_only(self):
        # Neither function is called from outside the pair, so either one
        # may be the first to run.
        self.assert_ids(
            NP + "def a():\n    np.random.seed(0)\n    b()\n"
            "def b():\n    np.random.rand()\n    a()\n", "SEED-002")

    def test_arguments_are_evaluated_before_the_call(self):
        self.assert_ids(
            NP + "np.random.seed(np.random.randint(9))\n", "SEED-002")
        self.assert_ids(
            NP + SAMPLE + "def fix(x):\n    np.random.seed(0)\n"
            "fix(sample())\n", "SEED-002")

    def test_earlier_state_returns_after_a_seeded_block(self):
        self.assert_ids(
            NP + "from seedline import seeded\n"
            "with seeded(0):\n    np.random.seed(1)\n" + RAND, "SEED-002")
        self.assert_ids(
            NP + "from seedline import seeded\nnp.random.seed(1)\n"
            "with seeded(0):\n    pass\n" + RAND)

    def test_relative_import_is_not_a_library(self):
        self.assert_ids(
            NP + "from .random import seed\nseed(0)\n" + RAND, "SEED-002")


class TorchIsNotSeededTests(_FlowCase):
    def test_cuda_seed_then_cpu_sample(self):
        self.assert_ids(
            "import torch\ntorch.cuda.manual_seed(0)\ntorch.randn(3)\n",
            "SEED-003")

    def test_keras_helper(self):
        self.assert_ids(
            "import keras\nimport torch\nkeras.utils.set_random_seed(0)\n"
            "torch.randn(3)\n", "SEED-003")

    def test_generator_none(self):
        self.assert_ids(
            "import torch\ntorch.randn(3, generator=None)\n", "SEED-003")
        self.assert_ids("import torch\ntorch.randn(3, generator=g)\n")


class SilentTests(_FlowCase):
    def test_cuda_seed_then_cuda_sample(self):
        for device in ("'cuda'", "'cuda:1'", "torch.device('cuda', 0)"):
            self.assert_ids(
                "import torch\ntorch.cuda.manual_seed(0)\n"
                "torch.randn(3, device=" + device + ")\n")

    def test_seed_under_the_main_guard(self):
        self.assert_ids(
            NP + SAMPLE + "if __name__ == '__main__':\n"
            "    np.random.seed(0)\n    sample()\n")

    def test_seed_in_main(self):
        self.assert_ids(
            NP + SAMPLE
            + "def main():\n    np.random.seed(0)\n    sample()\n"
            "if __name__ == '__main__':\n    main()\n")

    def test_local_helper(self):
        self.assert_ids(
            NP + "def fix(s):\n    np.random.seed(s)\nfix(1)\n" + RAND)

    def test_helper_that_calls_a_helper(self):
        self.assert_ids(
            NP + "def outer(s):\n    inner(s)\n"
            "def inner(s):\n    np.random.seed(s)\nouter(1)\n" + RAND)

    def test_seed_after_functions_that_nobody_calls(self):
        self.assert_ids(NP + SAMPLE + "np.random.seed(0)\n")

    def test_forward_reached_through_the_instance(self):
        self.assert_ids(
            "import torch\n"
            "class Net(torch.nn.Module):\n"
            "    def forward(self, x):\n"
            "        return x + torch.randn(3)\n"
            "def main():\n"
            "    torch.manual_seed(0)\n"
            "    net = Net()\n"
            "    net(1)\n"
            "main()\n")

    def test_method_called_through_self(self):
        self.assert_ids(
            NP + "class A:\n"
            "    def run(self):\n"
            "        np.random.seed(0)\n"
            "        self.draw()\n"
            "    def draw(self):\n"
            "        np.random.rand()\n")

    def test_recursive_function_called_after_the_seed(self):
        self.assert_ids(
            NP + "def f(n):\n    np.random.rand()\n    f(n - 1)\n"
            "np.random.seed(0)\nf(3)\n")

    def test_function_passed_on_after_the_seed(self):
        self.assert_ids(NP + SAMPLE + "np.random.seed(0)\nmap(sample, xs)\n")

    def test_parameter_called_random(self):
        self.assert_ids("def f(random):\n    return random.random()\n")
        self.assert_ids(
            "import random\ndef f(random):\n    return random.random()\n")

    def test_other_local_names_called_random(self):
        for source in (
            "def f():\n    random = make()\n    random.random()\n",
            "[random.random() for random in xs]\n",
            "f = lambda random: random.random()\n",
            "for random in xs:\n    random.random()\n",
            "with make() as random:\n    random.random()\n",
            "random.random()\n",
        ):
            self.assert_ids(source)


class NamesTests(_FlowCase):
    """The import is still found wherever Python would find it."""

    def test_import_in_the_function(self):
        self.assert_ids(
            "def f():\n    import random\n    random.random()\n", "SEED-001")

    def test_import_under_a_global_statement(self):
        self.assert_ids(
            "def load():\n    global np\n    import numpy as np\n"
            "def f():\n    np.random.rand()\n", "SEED-002")

    def test_lambda_comprehension_and_nested_function(self):
        self.assert_ids(
            NP + "f = lambda: np.random.rand()\n"
            "xs = [np.random.rand() for _ in range(3)]\n"
            "def g():\n    def h():\n        np.random.rand()\n    return h\n",
            "SEED-002", "SEED-002", "SEED-002")

    def test_fallback_import_and_fallback_definition(self):
        self.assert_ids(
            NP + "try:\n    from transformers import set_seed\n"
            "except ImportError:\n    from mypkg import set_seed\n"
            "set_seed(0)\n" + RAND)
        self.assert_ids(
            NP + "try:\n    from transformers import set_seed\n"
            "except ImportError:\n    def set_seed(s):\n"
            "        np.random.seed(s)\n"
            "set_seed(0)\n" + RAND)

    def test_class_call_runs_its_init(self):
        source = (
            NP + "class A:\n    def __init__(self):\n"
            "        self.x = np.random.rand()\n"
            "%sA()\n%s")
        seed = "np.random.seed(0)\n"
        self.assert_ids(source % ("", seed), "SEED-002")
        self.assert_ids(source % (seed, ""))

    def test_library_function_is_not_a_method_of_the_same_name(self):
        self.assert_ids(
            "import random\n" + NP
            + "class A:\n    def shuffle(self):\n        np.random.rand()\n"
            "random.seed(0)\nrandom.shuffle([])\nnp.random.seed(0)\n")


class CallSiteFieldsTests(unittest.TestCase):
    def test_family_and_shuffle(self):
        r = analyze(
            "import random, torch\n"
            "from sklearn.model_selection import KFold\n"
            "random.random()\n"
            "torch.rand(2)\n"
            "torch.rand(2, device='cuda')\n"
            "KFold(5)\n"
            "KFold(5, shuffle=True)\n"
            "KFold(5, shuffle=False)\n"
            "KFold(5, shuffle=flag)\n"
        )
        self.assertEqual(
            [(c.family, c.shuffle) for c in r.calls],
            [("stdlib", "absent"), ("torch-cpu", "absent"),
             ("torch-cuda", "absent"), ("numpy", "absent"),
             ("numpy", "true"), ("numpy", "false"), ("numpy", "other")])

    def test_scope_seeded_is_about_the_family_of_the_call(self):
        r = analyze(
            "import random\n" + NP
            + "random.seed(0)\nrandom.random()\nnp.random.rand()\n")
        self.assertEqual([c.scope_seeded for c in r.calls], [True, False])


if __name__ == "__main__":
    unittest.main()
