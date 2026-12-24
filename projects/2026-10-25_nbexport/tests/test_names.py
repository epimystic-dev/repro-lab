"""NBX-006: names that a cell reads before any cell has defined them."""

from __future__ import annotations

import unittest

from tests.support import code_cell, make_notebook, scan_string


def early(*sources, counts=None):
    """The names that NBX-006 reports for cells run in this order."""
    counts = counts or range(1, len(sources) + 1)
    content = make_notebook(cells=[
        code_cell(source, execution_count=count)
        for source, count in zip(sources, counts)])
    return [f.subject for f in scan_string(content)
            if f.rule_id == "NBX-006"]


class Fires(unittest.TestCase):
    def check(self, name, *sources):
        self.assertEqual(early(*sources), [name], sources)

    def test_import_forms(self):
        self.check("np", "x = np.zeros(3)\n", "import numpy as np\n")
        self.check("pd", "pd.DataFrame()\n", "import pandas as pd\n")
        self.check("plt", "plt.show()\n",
                   "from matplotlib import pyplot as plt\n")
        self.check("math", "print(math.pi)\n", "import math\n")
        self.check("os", "print(os.sep)\n", "import os.path\n")
        self.check("b", "print(b)\n", "from a import (\n    c,\n    b,\n)\n")

    def test_other_definitions(self):
        self.check("f", "f()\n", "def f():\n    pass\n")
        self.check("f", "f()\n", "async def f():\n    pass\n")
        self.check("A", "A()\n", "class A:\n    pass\n")
        self.check("a", "print(a)\n", "a, b = 1, 2\n")
        self.check("b", "print(b)\n", "(a, [*b]) = 1, [2]\n")
        self.check("n", "print(n)\n", "print(n := 3)\n")
        self.check("i", "print(i)\n", "for i in range(3):\n    pass\n")
        self.check("f", "print(f)\n", "with open('x') as f:\n    pass\n")
        self.check("x", "print(x)\n", "try:\n    x = 1\nfinally:\n    pass\n")
        self.check("x", "print(x)\n", "x: int = 1\n")
        self.check("files", "print(files)\n", "files = !ls\n")
        self.check("x", "print(x)\n", "%%time\nx = 1\n")

    def test_ways_to_read(self):
        later = "np = 1\n"
        self.check("np", "np += 1\n", later)
        self.check("np", "np = np + 1\n", later)
        self.check("np", "print([np for x in range(3)])\n", later)
        self.check("np", "print([x for x in np])\n", later)
        self.check("np", "print({x: y for x in [] for y in np})\n", later)
        self.check("np", "def f(x=np):\n    pass\n", later)
        self.check("np", "@np.vectorize\ndef f(x):\n    pass\n", later)
        self.check("np", "f = lambda x=np: x\n", later)
        self.check("np", "class A(np.ndarray):\n    pass\n", later)
        self.check("np", "class A:\n    size = np.pi\n", later)
        self.check("np", "%%time\nprint(np)\n", later)
        self.check("np", "!pip install np\nprint(np)\n", later)
        self.check("np", "%pip install np\nprint(np)\n", later)

    def test_functions_count_where_they_are_called(self):
        plot = "def plot():\n    plt.show()\n"
        plt = "import matplotlib.pyplot as plt\n"
        self.check("plt", plot, "plot()\n", plt)
        self.check("plt", plot + "plot()\n", plt)
        self.check("plt", "if True:\n    def plot():\n        plt.show()\n"
                   "    plot()\n", plt)
        self.check("plt", plot, "@plot\ndef g():\n    pass\n", plt)
        self.check("plt", "def f():\n    def inner():\n        plt.show()\n"
                   "    return inner()\nf()\n", plt)
        self.check("total", "def f():\n    global total\n    total += 1\n"
                   "f()\n", "total = 0\n")

    def test_top_level_await_does_not_hide_a_function(self):
        # Notebooks allow it. Some versions of the symbol table do not.
        self.check("np", "async def f():\n    np.zeros(3)\nawait f()\n",
                   "import numpy as np\n")

    def test_generators_count_where_they_run(self):
        later = "import numpy as np\n"
        self.check("np", "def g():\n    yield np.pi\n",
                   "for x in g():\n    print(x)\n", later)
        self.check("np", "async def f():\n    async def g():\n"
                   "        yield np.pi\n    async for x in g():\n"
                   "        print(x)\n", "await f()\n", later)
        self.check("np", "def f():\n    def g():\n        yield np.pi\n"
                   "    for x in g():\n        print(x)\nf()\n", later)
        self.check("np", "def f():\n    def g():\n        yield 1\n"
                   "    return np.pi\nf()\n", later)

    def test_cell_that_is_indented_as_a_whole(self):
        self.check("math", "  x = math.pi\n", "import math\n")
        self.check("os", " %matplotlib inline\nprint(os.sep)\n",
                   "import os\n")

    def test_every_cell_before_the_definition_is_named(self):
        self.assertEqual(early("print(np)\n", "print(np)\n", "np = 1\n"),
                         ["np", "np"])


class Silent(unittest.TestCase):
    def check(self, *sources, counts=None):
        self.assertEqual(early(*sources, counts=counts), [], sources)

    def test_words_that_are_not_variables(self):
        self.check("import a\nprint(a.size)\n", "size = 10\n")
        self.check("x = 1\nprint(x, sep='')\n", "sep = 1\n")
        self.check("print('np')  # np\n", "np = 1\n")
        self.check("print(list(range(3)))\n", "list = 1\n")
        self.check("display(In)\n", "display = In = 1\n")

    def test_names_of_an_inner_scope(self):
        later = "q = 1\n"
        self.check("print([q for q in range(3)])\n", later)
        self.check("print({q: r for q, r in []})\n", later)
        self.check("def f(q):\n    return q\nf(1)\n", later)
        self.check("def f():\n    q = 1\n    return q\nf()\n", later)
        self.check("def f():\n    return [q for q in []]\nf()\n", later)
        self.check("f = lambda q: q\n", later)
        self.check("class A:\n    q = 1\n    r = q\n", later)
        self.check("try:\n    pass\nexcept OSError as q:\n    print(q)\n",
                   later)

    def test_function_that_has_not_run(self):
        plot = "def plot():\n    plt.show()\n"
        plt = "import matplotlib.pyplot as plt\n"
        self.check(plot, plt, "plot()\n")
        self.check(plot + plt + "plot()\n", plt)
        self.check("class A:\n    def m(self):\n        plt.show()\n", plt)

    def test_generator_or_coroutine_that_has_not_started(self):
        later = "import numpy as np\n"
        self.check("def g():\n    yield np.pi\n", "it = g()\n", later,
                   "next(it)\n")
        self.check("def g():\n    x = yield from np.pi\nit = g()\n", later)
        self.check("async def f():\n    return np.pi\n", "c = f()\n",
                   later, "await c\n")
        self.check("def f():\n    def g():\n        yield np.pi\n"
                   "    return g()\nit = f()\n", later)

    def test_decorator_that_only_returns_its_wrapper(self):
        self.check("def timed(f):\n    def wrapper():\n"
                   "        print(time.time())\n        f()\n"
                   "    return wrapper\n",
                   "@timed\ndef g():\n    pass\n",
                   "import time\n", "g()\n")

    def test_annotations(self):
        # Whether they are evaluated depends on the version of Python.
        self.check("def f(x: np.ndarray) -> np.ndarray:\n"
                   "    y: np.ndarray = x\n    return y\nf(1)\n",
                   "import numpy as np\n")
        self.check("print(1)\nx: int\n", "x = 1\n")

    def test_name_defined_before_it_is_read(self):
        self.check("import math\nprint(math.pi)\n", "import math\n")
        self.check("x = 1\n", "print(x)\n", "x = 2\n")
        self.check("if (n := 3) > 2:\n    print(n)\n", "n = 1\n")
        self.check("print(n := 3, n)\n", "n = 1\n")
        self.check("for i in range(3):\n    if i:\n        print(last)\n"
                   "    last = i\n", "last = 1\n")

    def test_name_set_by_a_function(self):
        self.check("def load():\n    global model\n    model = 1\nload()\n",
                   "print(model)\n", "model = 2\n")

    def test_name_that_a_command_may_have_defined(self):
        later = "df = 1\n"
        self.check("%time df = load()\n", "print(df)\n", later)
        self.check("%%capture df\nx = 1\n", "print(df)\n", later)
        self.check("%%bash --out df\nls\n", "print(df)\n", later)
        self.check("%%cython\ndef df(n):\n    return n\n", "df(1)\n", later)
        self.check("def f(:\ndf = 1\n", "print(df)\n", later)

    def test_equal_counts_have_no_order(self):
        self.check("print(x)\n", "x = 1\n", counts=(1, 1))

    def test_only_executed_cells_count(self):
        self.check("print(x)\n", "x = 1\n", counts=(1, None))
        self.check("print(x)\n", "x = 1\n", counts=(2, 1))


class TimeitNamespace(unittest.TestCase):
    def test_names_do_not_outlive_the_cell(self):
        self.assertEqual(
            early("%%timeit\nx = 1\nprint(x)\n", "print(x)\n", "x = 1\n"),
            ["x"])


class MatchStatement(unittest.TestCase):
    SOURCE = ("match [1, 2]:\n    case [first, *others]:\n"
              "        print(first, others)\n    case {'a': 1, **more}:\n"
              "        print(more)\n")

    def test_captures(self):
        # On Python 3.9 this cell does not parse and is skipped.
        self.assertEqual(
            early(self.SOURCE, "first = others = more = 1\n"), [])


if __name__ == "__main__":
    unittest.main()
