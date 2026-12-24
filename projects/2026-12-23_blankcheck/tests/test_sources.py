"""Rules for the files of this project: plain ASCII, LF, no clock, no network, safe patterns."""

from __future__ import annotations

import ast
import os
import re
import unittest

from tests.support import PACKAGE, PROJECT

SKIPPED = {"__pycache__", ".git", "build", "dist"}


def files():
    for root, folders, names in os.walk(PROJECT):
        folders[:] = sorted(f for f in folders if f not in SKIPPED and not f.endswith(".egg-info"))
        for name in sorted(names):
            if not name.endswith((".pyc", ".pyo")):
                yield os.path.join(root, name)


def modules():
    for path in files():
        if path.startswith(PACKAGE + os.sep) and path.endswith(".py"):
            with open(path, encoding="ascii") as f:
                text = f.read()
            yield os.path.basename(path), text, ast.parse(text)


class Files(unittest.TestCase):
    def test_every_file_is_plain_ascii_with_unix_line_ends(self):
        seen = 0
        for path in files():
            with self.subTest(os.path.relpath(path, PROJECT)):
                with open(path, "rb") as f:
                    data = f.read()
                bad = [i for i, b in enumerate(data) if b > 126 or (b < 32 and b not in (9, 10))]
                self.assertEqual(bad[:5], [], "bytes at these places")
                self.assertTrue(not data or data.endswith(b"\n"))
                seen += 1
        self.assertGreater(seen, 20)

    def test_the_expected_files_are_there(self):
        for name in ("README.md", "DERIVATION.md", "LICENSE", "project.json", "pyproject.toml", ".gitignore",
                     "blankcheck/__init__.py", "blankcheck/__main__.py", "examples/results.csv",
                     "examples/healthy.csv", "examples/leaderboard.csv", "examples/report.csv",
                     "examples/runs.jsonl", "examples/codebook.json"):
            self.assertTrue(os.path.isfile(os.path.join(PROJECT, *name.split("/"))), name)


class Code(unittest.TestCase):
    def test_no_clock_no_network_no_chance_no_other_program(self):
        banned = {"time", "datetime", "calendar", "random", "secrets", "socket", "ssl", "urllib", "http",
                  "ftplib", "smtplib", "subprocess", "multiprocessing", "ctypes", "pickle", "importlib"}
        count = 0
        for name, _, tree in modules():
            count += 1
            for node in ast.walk(tree):
                roots = []
                if isinstance(node, ast.Import):
                    roots = [a.name.split(".")[0] for a in node.names]
                elif isinstance(node, ast.ImportFrom) and not node.level:
                    roots = [(node.module or "").split(".")[0]]
                self.assertFalse(banned & set(roots), (name, roots))
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, ("eval", "exec", "compile", "__import__"), name)
        self.assertGreater(count, 5)

    def test_only_the_standard_library(self):
        import sys
        known = getattr(sys, "stdlib_module_names", None)       # from Python 3.10 on
        if known is None:
            self.skipTest("this Python does not list its standard modules")
        for name, _, tree in modules():
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    roots = {a.name.split(".")[0] for a in node.names}
                elif isinstance(node, ast.ImportFrom) and not node.level:
                    roots = {(node.module or "").split(".")[0]}
                else:
                    continue
                self.assertLessEqual(roots, set(known) | {"blankcheck"}, name)

    def test_patterns(self):
        """[0-9] and not the class of all digits, and \\Z and not the dollar sign at the end."""
        for name, text, tree in modules():
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and isinstance(node.func.value, ast.Name) and node.func.value.id == "re"
                        and node.args):
                    continue
                for part in ast.walk(node.args[0]):
                    if isinstance(part, ast.Constant) and isinstance(part.value, str):
                        with self.subTest((name, part.value)):
                            self.assertNotIn("\\d", part.value)
                            self.assertFalse(part.value.endswith("$"))

    def test_no_year_in_the_code(self):
        # Escapes such as \\u2014 are characters and no years.
        year = re.compile(r"(?<![0-9A-Fa-fxuU+])(?:19|20|21)[0-9]{2}(?![0-9A-Fa-f])")
        for name, text, _ in modules():
            self.assertEqual(year.findall(text), [], name)

    def test_no_module_hides_a_standard_one(self):
        names = {name for name, _, _ in modules()}
        self.assertFalse(names & {"types.py", "numbers.py", "statistics.py", "json.py", "csv.py", "re.py"})


if __name__ == "__main__":
    unittest.main()
