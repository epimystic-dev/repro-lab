"""Tests for the script-export subcommand."""

from __future__ import annotations

import os
import unittest

from tests.support import (
    code_cell, make_notebook, run_cli, write_temp,
)

from nbexport.export import emit_script, render_cell
from nbexport.notebook import parse_notebook


class ScriptEmission(unittest.TestCase):
    def test_linear_mode_preserves_file_order(self):
        nb = parse_notebook(make_notebook(cells=[
            code_cell("a = 1\n", execution_count=3),
            code_cell("b = 2\n", execution_count=1),
            code_cell("c = 3\n", execution_count=2),
        ]))
        script = emit_script(nb, "linear")
        self.assertLess(script.index("a = 1"), script.index("b = 2"))
        self.assertLess(script.index("b = 2"), script.index("c = 3"))

    def test_executed_mode_sorts_by_execution_count(self):
        nb = parse_notebook(make_notebook(cells=[
            code_cell("a = 1\n", execution_count=3),
            code_cell("b = 2\n", execution_count=1),
            code_cell("c = 3\n", execution_count=2),
        ]))
        script = emit_script(nb, "executed")
        # Order should be b, c, a (ec 1, 2, 3).
        self.assertLess(script.index("b = 2"), script.index("c = 3"))
        self.assertLess(script.index("c = 3"), script.index("a = 1"))

    def test_executed_mode_appends_never_run_cells_last(self):
        nb = parse_notebook(make_notebook(cells=[
            code_cell("a = 1\n", execution_count=1),
            code_cell("b = 2\n", execution_count=None),
            code_cell("c = 3\n", execution_count=2),
        ]))
        script = emit_script(nb, "executed")
        self.assertLess(script.index("a = 1"), script.index("b = 2"))
        self.assertLess(script.index("c = 3"), script.index("b = 2"))

    def test_magic_lines_are_commented_out(self):
        nb = parse_notebook(make_notebook(cells=[
            code_cell("%matplotlib inline\nx = 1\n", execution_count=1),
            code_cell("!pip install numpy\n", execution_count=2),
        ]))
        script = emit_script(nb, "linear")
        self.assertIn("# nbexport: %matplotlib inline", script)
        self.assertIn("# nbexport: !pip install numpy", script)
        # Non-magic code stays uncommented.
        self.assertIn("\nx = 1\n", script)

    def test_ipython_help_lines_are_commented_out(self):
        # `?open` and `??print` are SyntaxErrors under plain Python;
        # the emitted script must not carry them through verbatim.
        nb = parse_notebook(make_notebook(cells=[
            code_cell("?open\nx = 1\n", execution_count=1),
            code_cell("??print\n", execution_count=2),
        ]))
        script = emit_script(nb, "linear")
        self.assertIn("# nbexport: ?open", script)
        self.assertIn("# nbexport: ??print", script)
        self.assertIn("\nx = 1\n", script)
        # Guard: the emitted script compiles under plain Python.
        compile(script, "<emitted>", "exec")

    def test_trailing_help_lines_are_commented_out(self):
        # `len?` and `obj.method??` are suffix forms of the IPython
        # help operator and are also SyntaxErrors under plain Python;
        # the emitted script must not carry them through verbatim.
        nb = parse_notebook(make_notebook(cells=[
            code_cell("len?\nx = 1\n", execution_count=1),
            code_cell("obj.method??\n", execution_count=2),
        ]))
        script = emit_script(nb, "linear")
        self.assertIn("# nbexport: len?", script)
        self.assertIn("# nbexport: obj.method??", script)
        self.assertIn("\nx = 1\n", script)
        # Guard: the emitted script compiles under plain Python.
        compile(script, "<emitted>", "exec")

    def test_trailing_help_in_string_is_preserved(self):
        # A `?` suffix on a string literal is not a help operator; the
        # exporter must NOT comment such a line out. Keeps parity with
        # the rule-side guard.
        nb = parse_notebook(make_notebook(cells=[
            code_cell("x = 'what?'\n", execution_count=1),
        ]))
        script = emit_script(nb, "linear")
        self.assertIn("x = 'what?'", script)
        self.assertNotIn("# nbexport: x = 'what?'", script)
        compile(script, "<emitted>", "exec")


class RenderedCells(unittest.TestCase):
    def check(self, source, expected):
        rendered = render_cell(source)
        self.assertEqual(rendered.text, expected)
        self.assertTrue(rendered.parses, rendered.error)
        compile(rendered.text, "<cell>", "exec")
        return rendered

    def test_python_is_copied(self):
        for source in (
            "",
            "x = 1",
            'q = """\nVALUES (\n    %(seed)s\n)\n"""\nprint(q)\n',
            'print("value: %d"\n% value)\n',
            "x = 7 \\\n% 3\n",
            "s = '''\n!ls\n?open\nlen?\n%%bash\n'''\n",
            "s = 'a" + chr(0x2028) + "b" + chr(0x0C) + "c'\n",
        ):
            self.assertEqual(self.check(source, source).ipython_lines, ())

    def test_only_the_command_changes_in_a_mixed_cell(self):
        sql = 'q = """\nVALUES (\n    %(seed)s\n)\n"""\n'
        self.check(sql + "!pip install x\n",
                   sql + "# nbexport: !pip install x\n")
        for code in ('print("value: %d"\n% 3)\n', "x = 7 \\\n% 3\n",
                     "s = 'a \\\n!b'\n", "x = {'(': 1}\n",
                     "x = '#('  # ( [\n", "y = '\\'('\n"):
            self.check("!ls\n" + code + "!ls\n",
                       "# nbexport: !ls\n" + code + "# nbexport: !ls\n")

    def test_line_endings_do_not_matter(self):
        self.check("x = 1\r\n!ls\r\ny = 2\r",
                   "x = 1\n# nbexport: !ls\ny = 2\n")

    def test_indented_command_keeps_its_block(self):
        self.check("if True:\n    !pip install y\n",
                   "if True:\n    pass  # nbexport: !pip install y\n")
        self.check("%%capture\nfor i in range(3):\n\t!echo {i}\n",
                   "# nbexport: %%capture\nfor i in range(3):\n"
                   "\tpass  # nbexport: !echo {i}\n")

    def test_help(self):
        self.check("?open\nlen?\n",
                   "# nbexport: ?open\n# nbexport: len?\n")

    def test_brackets_and_quotes_in_a_command(self):
        self.check('!echo "("\nx = 1\n', '# nbexport: !echo "("\nx = 1\n')
        self.check("x = !echo '(\ny = 1\n",
                   "x = None  # nbexport: x = !echo '(\ny = 1\n")

    def test_continued_command(self):
        self.check("!pip install a \\\n    b \\\n  c\nx = 1\n",
                   "# nbexport: !pip install a \\\n# nbexport:     b \\\n"
                   "# nbexport:   c\nx = 1\n")
        self.check("x = !ls \\\n -l\nx\n",
                   "x = None  # nbexport: x = !ls \\\n# nbexport:  -l\nx\n")

    def test_assignment_from_a_command(self):
        for left, right in (("files", "files"), ("a, b", "a = b"),
                            ("(a, [b, *c])", "a = b = c"),
                            ("self.x", "self.x"), ("d['=!']", "d['=!']"),
                            ("x: list", "x")):
            for command in ("!ls", "%sql SELECT 1"):
                line = left + " = " + command
                self.check(line + "\n",
                           right + " = None  # nbexport: " + line + "\n")
        self.check("if True:\n    files = !ls\n",
                   "if True:\n    files = None  # nbexport: files = !ls\n")
        # The names can be used one by one, not only parsed.
        scope = {}
        exec(render_cell("a, b = !ls\n").text, scope)
        self.assertEqual((scope["a"], scope["b"]), (None, None))

    def test_cell_magics_with_a_python_body(self):
        self.check("%%time\nx = 1\n!ls\n",
                   "# nbexport: %%time\nx = 1\n# nbexport: !ls\n")
        self.check("\n%%capture out\n%%timeit -n 3\nx = 1 % 2\n",
                   "\n# nbexport: %%capture out\n"
                   "# nbexport: %%timeit -n 3\nx = 1 % 2\n")

    def test_comments_may_stand_above_a_cell_magic(self):
        self.check("#@title Keep it open\n\n%%html\n<b>13MB of data</b>\n",
                   "#@title Keep it open\n\n# nbexport[%%html]: %%html\n"
                   "# nbexport[%%html]: <b>13MB of data</b>\n")
        self.check("# note\n%%time\nx = 1\n!ls\n",
                   "# note\n# nbexport: %%time\nx = 1\n# nbexport: !ls\n")
        self.check("# %%\nx = 1\n", "# %%\nx = 1\n")
        # The magic may be indented although the comment is not.
        self.check("#@title x\n  %%time\n  x = 1\n",
                   "#@title x\n# nbexport: %%time\nx = 1\n")
        self.check("#c\n %%html\n <b>",
                   "#c\n# nbexport[%%html]: %%html\n# nbexport[%%html]:  <b>")

    def test_every_other_cell_magic_is_a_comment(self):
        for name in ("bash", "writefile a.py", "python3", "html", "unknown"):
            first = name.split()[0]
            self.check("%%" + name + "\nx = (\n\ny",
                       "# nbexport[%%" + first + "]: %%" + name + "\n"
                       "# nbexport[%%" + first + "]: x = (\n"
                       "# nbexport[%%" + first + "]: \n"
                       "# nbexport[%%" + first + "]: y")

    def test_indentation_of_the_first_line_is_taken_away(self):
        # The notebook does the same, so such a cell runs there.
        self.check(" !pip install x", "# nbexport: !pip install x")
        self.check(" %matplotlib inline\nimport os\n",
                   "# nbexport: %matplotlib inline\nimport os\n")
        self.check("\n  x = 1\n  if x:\n      !ls\n  y = 2\n",
                   "\nx = 1\nif x:\n    pass  # nbexport: !ls\ny = 2\n")
        self.check("\tx = 1\n\ty = 2", "x = 1\ny = 2")
        self.check(" %%time\n x = 1\n", "# nbexport: %%time\nx = 1\n")
        self.check("%%time\n  x = 1\n  y = 2\n",
                   "# nbexport: %%time\nx = 1\ny = 2\n")
        self.check("  %%bash\n  ls\n   -l\n",
                   "# nbexport[%%bash]: %%bash\n# nbexport[%%bash]: ls\n"
                   "# nbexport[%%bash]:  -l\n")
        line, = render_cell("\n  !ls\n").ipython_lines
        self.assertEqual((line.lineno, line.text), (2, "!ls"))

    def test_plain_python_keeps_an_indented_comment(self):
        for source in ("    # start\nif True:\n    x = 1\n",
                       "  # start\ns = \"\"\"\n  a\n\"\"\"\n"):
            self.check(source, source)

    def test_error_of_the_author_is_kept_and_named(self):
        for source in ("def f(:\n", "!ls\nprint((\n", "x = = 1\n",
                       "a = b = !ls\n", "%%bash\n\x00\n",
                       "  x = 1\n    y = 2\n", "x = 1\n  !ls\n  y = 2\n",
                       "x = '" + chr(0xD800) + "'\n"):
            rendered = render_cell(source)
            self.assertFalse(rendered.parses, source)
            self.assertTrue(rendered.error)
            self.assertEqual(rendered.text, source)

    def test_pasted_prompt_does_not_parse(self):
        # Python accepts most of these as annotations.
        for source in ("In [1]: x = 1\n", "In [1]: df.head()\n",
                       "In[23]: print(x)\n", "Out[1]: 42\n",
                       "In [1]: import os\n", "x = 1\nOut[1]: x\n",
                       "if True:\n    In [1]: x = 1\n",
                       "%%time\nIn [1]: x = 1\n",
                       "!ls\nIn [1]: x = 1\n"):
            rendered = render_cell(source)
            self.assertFalse(rendered.parses, source)
            self.assertTrue(rendered.error, source)
            self.assertEqual(rendered.text, source)

    def test_command_after_a_pasted_prompt_is_still_found(self):
        source = "In [1]: files = !ls\n"
        rendered = render_cell(source)
        self.assertFalse(rendered.parses)
        self.assertEqual(rendered.text, source)
        self.assertEqual([line.marker for line in rendered.ipython_lines],
                         ["!"])

    def test_text_that_only_looks_like_a_prompt(self):
        for source in ('s = """\nIn [1]: x = 1\n"""\n', "# In [1]: x = 1\n",
                       "print(In[1], Out[1])\n", "x = {\nIn [1]: 2}\n",
                       "if x in Out: y = Out[1]\n", "In: list = []\n",
                       "In[k]: int = 1\n", "d[1]: int = 1\n",
                       "self.Out[1]: int = 1\n"):
            self.check(source, source)

    def test_long_lines_and_many_magics_stay_fast(self):
        self.check("%%time\n" * 3000, "# nbexport: %%time\n" * 3000)
        line = "x " + "=! " * 20000
        self.check(line + "\n", "x = None  # nbexport: " + line + "\n")


class ExampleNotebook(unittest.TestCase):
    def test_script_of_the_magics_example_runs(self):
        path = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "examples", "magics.ipynb")
        rc, out, err = run_cli(["--emit-script", "linear", path, "-o", "-"])
        self.assertEqual((rc, err), (1, ""))
        self.assertIn("\n    %(seed)s = seed\n", out)
        scope = {"print": lambda *args: None}
        exec(compile(out, "<script>", "exec"), scope)
        self.assertIsNone(scope["files"])


class EmitScriptCliFlag(unittest.TestCase):
    def test_emit_script_writes_file(self):
        content = make_notebook(cells=[
            code_cell("x = 1\n", execution_count=1),
            code_cell("y = 2\n", execution_count=2),
        ])
        d, p = write_temp(content, "nb.ipynb")
        out_path = os.path.join(d, "nb.py")
        try:
            rc, _out, _err = run_cli([
                "--emit-script", "linear", "-o", out_path, p,
            ])
            self.assertEqual(rc, 0)
            self.assertTrue(os.path.isfile(out_path))
            with open(out_path, "r", encoding="utf-8") as f:
                body = f.read()
            self.assertIn("x = 1", body)
            self.assertIn("y = 2", body)
            self.assertIn("LINEAR", body)
        finally:
            for name in ("nb.ipynb", "nb.py"):
                fp = os.path.join(d, name)
                if os.path.isfile(fp):
                    os.remove(fp)
            try:
                os.rmdir(d)
            except OSError:
                pass


if __name__ == "__main__":
    unittest.main()
