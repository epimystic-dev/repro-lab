"""The documents say what the code does: rule table, options, examples, metadata."""

from __future__ import annotations

import json
import os
import re
import shlex
import unittest

from tests.support import EXAMPLES, PROJECT, plain, run_cli, run_process, stripped

import blankcheck

OPTION = re.compile(r"(?<![A-Za-z0-9-])--[a-z][a-z-]+")


def read(name):
    with open(os.path.join(PROJECT, name), encoding="ascii") as f:
        return f.read()


def blocks(text):
    """The fenced blocks of a Markdown text."""
    return re.findall(r"^```[a-z]*\n(.*?)^```", text, re.M | re.S)


def commands(text):
    """(arguments, output or None, exit code or None) for every command in the fenced blocks."""
    for block in blocks(text):
        lines = block.split("\n")
        starts = [i for i, line in enumerate(lines) if re.match(r"(\$ )?python -m blankcheck\b", line)]
        for i, end in zip(starts, starts[1:] + [len(lines)]):
            line = lines[i]
            args = shlex.split(line.replace("$ ", "", 1), comments=True)[3:]
            body = "\n".join(lines[i + 1:end])
            m = re.search(r"^\(exit code ([0-9])\)", body, re.M)
            if line.startswith("$ ") and m:
                yield args, body[:m.start()], int(m.group(1))
            else:
                yield args, None, None


class RuleTable(unittest.TestCase):
    def test_the_table_equals_the_rules(self):
        rows = {}
        for line in read("README.md").split("\n"):
            cells = [c.strip().strip("`") for c in line.strip().strip("|").split("|")]
            if line.startswith("|") and re.match(r"BLK-[0-9]{3}\Z", cells[0]):
                self.assertNotIn(cells[0], rows, "two rows for one rule")
                rows[cells[0]] = cells
        self.assertEqual(list(rows), [r.id for r in blankcheck.ALL_RULES])
        for rule in blankcheck.ALL_RULES:
            cells = rows[rule.id]
            self.assertEqual(cells[1], rule.severity.value, rule.id)
            self.assertTrue(any(rule.title.lower() in c.lower() for c in cells[2:]), (rule.id, cells))

    def test_no_other_rule_is_mentioned(self):
        ids = {r.id for r in blankcheck.ALL_RULES}
        self.assertLessEqual(set(re.findall(r"BLK-[0-9]+", read("README.md") + read("DERIVATION.md"))), ids)


class Options(unittest.TestCase):
    def test_every_option_is_described_and_every_described_option_exists(self):
        known = set(OPTION.findall(run_cli("--help").out))
        self.assertIn("--claim", known)
        self.assertEqual(set(OPTION.findall(read("README.md"))) - {"--help"}, known - {"--help"})


class ReadmeExamples(unittest.TestCase):
    maxDiff = None

    def test_examples_with_output_behave_as_shown(self):
        shown = [c for c in commands(read("README.md")) if c[1] is not None]
        self.assertTrue(shown, "no example with its output in the README")
        self.assertIn(["examples/results.csv"], [c[0] for c in shown])
        for args, text, code in shown:
            with self.subTest(args):
                r = run_process(*args)
                self.assertEqual(r.returncode, code, r.stderr)
                self.assertEqual(stripped(plain(r.stdout)), stripped(text))

    def test_the_other_commands_are_accepted(self):
        for args, text, _ in commands(read("README.md")):
            if text is not None or any(a in (">", "|", "2>") or a.endswith("...") or "[" in a for a in args):
                continue
            files = [a for a in args if re.search(r"\.(csv|tsv|tab|jsonl|ndjson|json)\Z", a)]
            if files and not all(os.path.isfile(os.path.join(PROJECT, f)) for f in files):
                continue
            with self.subTest(args):
                r = run_process(*args)
                self.assertNotIn(b"Traceback", r.stderr)
                self.assertNotIn(b"usage:", r.stderr)

    def test_the_first_example_file_is_printed_as_it_is(self):
        with open(os.path.join(EXAMPLES, "results.csv"), encoding="ascii") as f:
            self.assertIn(f.read().strip(), read("README.md"))

    def test_json_blocks_are_json(self):
        for block in re.findall(r"^```json\n(.*?)^```", read("README.md"), re.M | re.S):
            if "..." not in block:
                with self.subTest(block[:40]):
                    json.loads(block)

    def test_the_codebook_in_the_readme_works(self):
        with open(os.path.join(EXAMPLES, "codebook.json"), encoding="ascii") as f:
            self.assertEqual(json.load(f), {
                "blankcheck": 1, "marks": {"<null>": "unknown"},
                "reasons": {"timeout": "counts-as-zero", "skipped": "does-not-apply"}})
        text = read("README.md")
        for meaning in ("measured", "counts-as-zero", "does-not-apply", "not-yet", "not-measured", "ended",
                        "unknown"):
            self.assertIn(meaning, text)

    def test_the_scope_is_stated(self):
        text = " ".join(read("README.md").split()).lower()
        for part in ("does not mean", "false alarm", "derivation.md"):
            self.assertIn(part, text)


class Metadata(unittest.TestCase):
    def toml(self, key):
        """One 'key = value' line; the standard library reads TOML only from Python 3.11 on."""
        hits = re.findall(r"^%s\s*=\s*(.+?)\s*$" % re.escape(key), read("pyproject.toml"), re.M)
        self.assertEqual(len(hits), 1, key)
        return hits[0]

    def test_pyproject(self):
        self.assertEqual(self.toml("name"), '"blankcheck"')
        self.assertEqual(self.toml("version"), '"%s"' % blankcheck.__version__)
        self.assertEqual(self.toml("requires-python"), '">=3.9"')
        self.assertEqual(self.toml("blankcheck"), '"blankcheck.cli:main"')
        self.assertEqual(self.toml("license-files").replace(" ", ""), '["LICENSE"]')
        self.assertRegex(self.toml("license"), r'\A"[A-Za-z0-9.-]+"\Z')
        self.assertIn("setuptools>=77", self.toml("requires"))
        text = read("pyproject.toml")
        self.assertNotIn("License ::", text)
        self.assertNotRegex(text, r"(?m)^dependencies\s*=\s*\[\s*[\"']")

    def test_project_json(self):
        data = json.loads(read("project.json"))
        self.assertEqual(
            (data["name"], data["slug"], data["kind"], data["language"], data["test_cmd"], data["deps"]),
            ("blankcheck", "2026-12-23_blankcheck", "linter", "python",
             "python -m unittest discover -s tests", []))
        self.assertEqual('"%s"' % data["license"], self.toml("license"))
        for key in ("one_liner", "problem", "build_cmd", "clean_room"):
            self.assertTrue(data[key].strip(), key)

    def test_the_licence_text_is_the_declared_one(self):
        first = {'"MIT"': "MIT License", '"Apache-2.0"': "Apache License"}[self.toml("license")]
        self.assertIn(first, read("LICENSE")[:200])


class Derivation(unittest.TestCase):
    def test_quotations_are_few_and_each_has_its_place(self):
        quotations = 0
        for line in read("DERIVATION.md").split("\n"):
            for said in re.findall(r'"([^"]+)"', line):
                if len(said.split()) < 4:
                    continue
                quotations += 1
                self.assertRegex(line, r"\b[DX][0-9]+\b", said)
                self.assertRegex(line, r"\b[0-9]+\.[0-9]+\b", said)
        self.assertGreater(quotations, 0)
        self.assertLessEqual(quotations, 12)

    def test_source_and_licence_are_named(self):
        text = " ".join(read("DERIVATION.md").split())
        self.assertIn("CC BY-NC-ND 4.0", text)
        self.assertIn("DIYAN Sciences", text)


if __name__ == "__main__":
    unittest.main()
