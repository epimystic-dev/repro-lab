"""Behavioural tests for each NBX-* rule."""

from __future__ import annotations

import unittest

from tests.support import (
    code_cell, make_notebook, rule_ids, scan_string,
)

from nbexport.types import Options, Severity
from nbexport.rules import REGISTRY


class HealthyBaseline(unittest.TestCase):
    def test_healthy_notebook_fires_no_rules(self):
        nb = make_notebook(cells=[
            code_cell("import math\n", execution_count=1),
            code_cell("x = math.pi\n", execution_count=2),
            code_cell("print(x)\n", execution_count=3),
        ])
        ids = rule_ids(scan_string(nb, Options(include_info=True)))
        self.assertEqual(list(ids), [])


class Nbx001NullBetweenExecuted(unittest.TestCase):
    def test_null_cell_between_executed(self):
        nb = make_notebook(cells=[
            code_cell("import math\n", execution_count=1),
            code_cell("y = 1\n", execution_count=None),
            code_cell("print(math.pi)\n", execution_count=2),
        ])
        self.assertIn("NBX-001", rule_ids(scan_string(nb)))

    def test_trailing_null_is_fine(self):
        nb = make_notebook(cells=[
            code_cell("import math\n", execution_count=1),
            code_cell("print(math.pi)\n", execution_count=2),
            code_cell("# work in progress\n", execution_count=None),
        ])
        self.assertNotIn("NBX-001", rule_ids(scan_string(nb)))


class Nbx002NonMonotonicExecution(unittest.TestCase):
    def test_out_of_order_executions(self):
        nb = make_notebook(cells=[
            code_cell("a = 1\n", execution_count=3),
            code_cell("b = 2\n", execution_count=1),
            code_cell("c = 3\n", execution_count=2),
        ])
        self.assertIn("NBX-002", rule_ids(scan_string(nb)))

    def test_monotonic_passes(self):
        nb = make_notebook(cells=[
            code_cell("a = 1\n", execution_count=1),
            code_cell("b = 2\n", execution_count=2),
            code_cell("c = 3\n", execution_count=3),
        ])
        self.assertNotIn("NBX-002", rule_ids(scan_string(nb)))


class Nbx003DuplicateExecutionCount(unittest.TestCase):
    def test_duplicate_ec_fires(self):
        nb = make_notebook(cells=[
            code_cell("a = 1\n", execution_count=1),
            code_cell("b = 2\n", execution_count=2),
            code_cell("c = 3\n", execution_count=2),
        ])
        self.assertIn("NBX-003", rule_ids(scan_string(nb)))


class Nbx004ExecutionCountGaps(unittest.TestCase):
    def test_gap_fires_info(self):
        nb = make_notebook(cells=[
            code_cell("a = 1\n", execution_count=1),
            code_cell("c = 3\n", execution_count=3),
        ])
        ids = rule_ids(scan_string(nb, Options(include_info=True)))
        self.assertIn("NBX-004", ids)

    def test_message_names_the_first_missing_numbers(self):
        # The last gap is too wide for a list of all its numbers.
        for counts, missing in (
            ((1, 3), "2"),
            ((9, 2, 4, 6), "3,5,7,8"),
            ((1, 3, 5, 10), "2,4,6,7,8..."),
            ((1, 7), "2,3,4,5,6"),
            ((1, 8), "2,3,4,5,6..."),
            ((1, 10 ** 30), "2,3,4,5,6..."),
        ):
            nb = make_notebook(cells=[
                code_cell("a = 1\n", execution_count=n) for n in counts])
            with self.subTest(counts):
                found = [f.message for f in scan_string(nb)
                         if f.rule_id == "NBX-004"]
                self.assertEqual(found, [
                    "gap(s) in execution_count sequence: " + missing])

    def test_no_gap_passes(self):
        nb = make_notebook(cells=[
            code_cell("a = 1\n", execution_count=1),
            code_cell("b = 2\n", execution_count=2),
            code_cell("c = 3\n", execution_count=3),
        ])
        self.assertNotIn("NBX-004",
                         rule_ids(scan_string(nb, Options(include_info=True))))


class Nbx005MagicOrShell(unittest.TestCase):
    def test_line_magic_fires(self):
        nb = make_notebook(cells=[
            code_cell("%matplotlib inline\nimport math\n",
                      execution_count=1),
        ])
        self.assertIn("NBX-005", rule_ids(scan_string(nb)))

    def test_shell_command_fires(self):
        nb = make_notebook(cells=[
            code_cell("!pip install numpy\n", execution_count=1),
        ])
        self.assertIn("NBX-005", rule_ids(scan_string(nb)))

    def test_ipython_help_single_question_fires(self):
        # `?open` is IPython introspection and a SyntaxError under
        # plain Python; it previously escaped NBX-005.
        nb = make_notebook(cells=[
            code_cell("?open\n", execution_count=1),
        ])
        self.assertIn("NBX-005", rule_ids(scan_string(nb)))

    def test_ipython_help_double_question_fires(self):
        # `??print` is the deeper-introspection form; same category.
        nb = make_notebook(cells=[
            code_cell("??print\n", execution_count=1),
        ])
        self.assertIn("NBX-005", rule_ids(scan_string(nb)))

    def test_message_names_the_operator_kind(self):
        # Ensures the operator category reaches the reader (and that
        # the three branches are not conflated into one label).
        nb = make_notebook(cells=[
            code_cell("?open\n", execution_count=1),
        ])
        findings = scan_string(nb)
        nbx005 = [f for f in findings if f.rule_id == "NBX-005"]
        self.assertEqual(len(nbx005), 1)
        self.assertIn("IPython help operator", nbx005[0].message)

    def test_bare_question_in_string_does_not_fire(self):
        # Guards against a naive substring check: a `?` inside a
        # string literal is not an IPython operator.
        nb = make_notebook(cells=[
            code_cell("x = 'what?'\n", execution_count=1),
        ])
        self.assertNotIn("NBX-005", rule_ids(scan_string(nb)))

    def test_trailing_single_question_fires(self):
        # `len?` is the IPython suffix help operator; a SyntaxError
        # under plain Python just like the prefix form `?len`. The
        # prior rule only caught the prefix form.
        nb = make_notebook(cells=[
            code_cell("len?\n", execution_count=1),
        ])
        self.assertIn("NBX-005", rule_ids(scan_string(nb)))

    def test_trailing_double_question_fires(self):
        # Deeper-introspection suffix form; same category.
        nb = make_notebook(cells=[
            code_cell("obj.method??\n", execution_count=1),
        ])
        self.assertIn("NBX-005", rule_ids(scan_string(nb)))

    def test_trailing_question_message_says_ends_with(self):
        # A suffix match must say "ends with" so a reviewer can locate
        # the offending position; the prior message always said
        # "starts with", which was wrong for the suffix form.
        nb = make_notebook(cells=[
            code_cell("np.array??\n", execution_count=1),
        ])
        findings = scan_string(nb)
        nbx005 = [f for f in findings if f.rule_id == "NBX-005"]
        self.assertEqual(len(nbx005), 1)
        self.assertIn("ends with", nbx005[0].message)
        self.assertIn("IPython help operator", nbx005[0].message)

    def test_trailing_question_in_string_does_not_fire(self):
        # A `?` suffix on a string literal is not an operator; must
        # not fire. Guards against a regex that matches any line
        # ending in `?`.
        nb = make_notebook(cells=[
            code_cell("x = 'what?'\n", execution_count=1),
            code_cell("print('is it?')\n", execution_count=2),
        ])
        self.assertNotIn("NBX-005", rule_ids(scan_string(nb)))

    def test_trailing_question_in_comment_does_not_fire(self):
        # Python comments may legitimately end in `?`; a line whose
        # textual `?` lies inside a `#` comment is not a help operator.
        nb = make_notebook(cells=[
            code_cell("x = 1  # did it work?\n", execution_count=1),
        ])
        self.assertNotIn("NBX-005", rule_ids(scan_string(nb)))

    def _messages(self, source):
        return [f.message for f in scan_string(make_notebook(
            cells=[code_cell(source)])) if f.rule_id == "NBX-005"]

    def test_new_kinds_are_named(self):
        message, = self._messages("%%bash\nls\n!ls\n")
        self.assertIn("starts with '%%' (cell magic)", message)
        message, = self._messages("x = 1\nfiles = !ls\n")
        self.assertIn("line 2 of cell[0]", message)
        self.assertIn("(assignment from a command)", message)

    def test_percent_inside_a_statement_does_not_fire(self):
        for source in ('q = """\n    %(seed)s\n"""\n',
                       'print("%d"\n      % 3)\n', "x = 7 \\\n% 3\n"):
            self.assertEqual(self._messages(source), [], source)


class Nbx006ImportAfterUse(unittest.TestCase):
    def test_use_before_import_fires(self):
        nb = make_notebook(cells=[
            # ec=2: uses math
            code_cell("print(math.pi)\n", execution_count=2),
            # ec=3: imports math (so EC 2 ran without this import)
            code_cell("import math\n", execution_count=3),
        ])
        self.assertIn("NBX-006", rule_ids(scan_string(nb)))

    def test_import_then_use_passes(self):
        nb = make_notebook(cells=[
            code_cell("import math\n", execution_count=1),
            code_cell("print(math.pi)\n", execution_count=2),
        ])
        self.assertNotIn("NBX-006", rule_ids(scan_string(nb)))


class Nbx007MissingKernelspec(unittest.TestCase):
    def test_no_kernelspec_fires(self):
        nb = make_notebook(cells=[
            code_cell("x = 1\n", execution_count=1),
        ], kernel_name="")
        self.assertIn("NBX-007", rule_ids(scan_string(nb)))


class Nbx008NonPythonLanguage(unittest.TestCase):
    def test_r_language_fires_info(self):
        nb = make_notebook(cells=[
            code_cell("x <- 1\n", execution_count=1),
        ], language_name="r")
        self.assertIn("NBX-008",
                      rule_ids(scan_string(nb, Options(include_info=True))))


class Nbx009ExecutedButEmpty(unittest.TestCase):
    def test_executed_empty_source_fires(self):
        nb = make_notebook(cells=[
            code_cell("", execution_count=1),
            code_cell("x = 1\n", execution_count=2),
        ])
        self.assertIn("NBX-009", rule_ids(scan_string(nb)))


class RuleRegistryShape(unittest.TestCase):
    def test_rule_ids_unique(self):
        ids = [r.id for r in REGISTRY]
        self.assertEqual(len(ids), len(set(ids)))

    def test_severity_values_valid(self):
        for r in REGISTRY:
            self.assertIn(r.severity, (Severity.HIGH, Severity.MEDIUM,
                                       Severity.INFO))


class Sources(unittest.TestCase):
    def test_order_rules_name_the_papers_on_order(self):
        for rule in REGISTRY:
            if rule.id in ("NBX-001", "NBX-002", "NBX-006"):
                self.assertIn("2605.01560", rule.citation)
                self.assertIn("2411.16795", rule.citation)


if __name__ == "__main__":
    unittest.main()
