"""Shared helpers. Everything is written to a temporary folder outside the checkout."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from typing import Any, Dict, List, NamedTuple, Optional, Set, Union

sys.dont_write_bytecode = True

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGE = os.path.join(PROJECT, "blankcheck")
EXAMPLES = os.path.join(PROJECT, "examples")
if PROJECT not in sys.path:
    sys.path.insert(0, PROJECT)

from blankcheck.cli import main as cli_main  # noqa: E402


class Result(NamedTuple):
    code: int
    out: str
    err: str


def run_cli(*args: str) -> Result:
    """Run the command in this process. argparse ends with SystemExit, everything else returns."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli_main(list(args), stdout=out, stderr=err)
        except SystemExit as stop:
            code = 0 if stop.code is None else stop.code
    if not isinstance(code, int) or isinstance(code, bool):
        raise AssertionError("the exit code is %r, not a whole number" % (code,))
    return Result(int(code), out.getvalue(), err.getvalue())


def run_process(*args: str, cwd: Optional[str] = None, **extra: str) -> "subprocess.CompletedProcess[bytes]":
    """Run ``python -m blankcheck`` as a user does, and return the raw bytes."""
    env = dict(os.environ)
    env.pop("PYTHONIOENCODING", None)
    env["PYTHONPATH"] = PROJECT
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.update(extra)
    return subprocess.run([sys.executable, "-m", "blankcheck", *args], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, cwd=cwd or PROJECT, env=env, timeout=120)


def plain(data: bytes) -> str:
    """Decode as ASCII (anything else is a failure) with the line ends of this platform undone."""
    return data.decode("ascii").replace("\r\n", "\n")


def stripped(text: str) -> List[str]:
    """Lines without trailing spaces, and without empty lines at the end."""
    return "\n".join(line.rstrip() for line in text.split("\n")).rstrip("\n").split("\n")


def _no_repeats(pairs: Any) -> Dict[str, Any]:
    names = [k for k, _ in pairs]
    if len(names) != len(set(names)):
        raise AssertionError("repeated key in the JSON report: %r" % names)
    return dict(pairs)


def _no_constants(word: str) -> None:
    raise AssertionError("%s in the JSON report" % word)


def read_json(text: str) -> Dict[str, Any]:
    return json.loads(text, object_pairs_hook=_no_repeats, parse_constant=_no_constants)


class Report:
    """One run with --json, for one or more files."""

    def __init__(self, result: Result) -> None:
        self.code = result.code
        self.err = result.err
        self.text = result.out
        self.doc = read_json(result.out)
        self.findings: List[Dict[str, Any]] = self.doc["findings"]
        self.summary: Dict[str, Any] = self.doc["summary"]
        self.files: List[Dict[str, Any]] = self.summary["files"]

    @property
    def file(self) -> Dict[str, Any]:
        return self.files[0]

    @property
    def rules(self) -> Set[str]:
        return {f["rule_id"] for f in self.findings}

    def messages(self, rule: str) -> List[str]:
        return [f["message"] for f in self.findings if f["rule_id"] == rule]

    def average(self, of: str, label: str = "") -> Dict[str, Any]:
        hits = [a for a in self.file["averages"]
                if a["of"] == of and (not label or a["label"].lower() == label.lower())]
        if len(hits) != 1:
            raise AssertionError("%d averages for %r in %r" % (len(hits), of, self.file["averages"]))
        return hits[0]

    def readings(self, of: str) -> Dict[str, Any]:
        """Name of the reading to (value, how many cells it uses)."""
        return {r["name"]: (r["value"], r["used"]) for r in self.average(of)["readings"]}

    def series(self, name: str) -> Dict[str, Any]:
        hits = [s for s in self.file["series"] if s["name"] == name]
        if len(hits) != 1:
            raise AssertionError("%d series named %r in %r" % (len(hits), name, self.file["series"]))
        return hits[0]


def lines(text: str) -> str:
    """'a,1 / b,2' to two lines. The short form keeps small tables readable."""
    return text.replace(" / ", "\n") + "\n"


def with_ref(text: str) -> str:
    """The same small table with one more column, ref, that has no gap and a right average. It shows
    which rows a mean, median or total covers, as another column does in most real tables.
    """
    rows, out, block = text.split(" / "), [], []
    for i, line in enumerate(rows):
        word = line.split(",")[0].lower().split(" (")[0]
        if not i:
            value = "ref"
        elif not line.strip():
            block, value = [], None
        elif word in ("mean", "average", "median"):         # the values are evenly spaced
            value = "%.4f" % (sum(block) / len(block) / 1000)
        elif word == "total":
            value = "%.3f" % (sum(block) / 1000)
        elif word == "n":
            value = str(len(block))
        else:
            block.append(11 + len(block))
            value = "%.3f" % (block[-1] / 1000)
        out.append(line if value is None else line + "," + value)
    return " / ".join(out)


class TempCase(unittest.TestCase):
    """A test case with a temporary folder of its own."""

    maxDiff = None

    def setUp(self) -> None:
        self._folder = tempfile.TemporaryDirectory(prefix="blankcheck-")
        self.addCleanup(self._folder.cleanup)
        self.tmp = os.path.realpath(self._folder.name)
        inside = os.path.realpath(PROJECT) + os.sep
        self.assertFalse((self.tmp + os.sep).startswith(inside), "temporary files inside the checkout")

    def write(self, body: Union[str, bytes], name: str = "t.csv") -> str:
        path = os.path.join(self.tmp, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        data = body.encode("utf-8") if isinstance(body, str) else body
        with open(path, "wb") as f:
            f.write(data)
        return path

    def book(self, content: Any) -> List[str]:
        body = content if isinstance(content, (str, bytes)) else json.dumps(content)
        return ["--codebook", self.write(body, "codebook.json")]

    def check(self, body: Union[str, bytes], *args: str, name: str = "t.csv",
              book: Any = None) -> Report:
        """Write a table (short form allowed), run with --json and check what holds for every run."""
        if isinstance(body, str):
            body = lines(body)
        extra = self.book(book) if book is not None else []
        result = run_cli(self.write(body, name), "--json", *extra, *args)
        self.assertNotIn("Traceback", result.err)
        self.assertTrue(result.out, "no JSON report: " + result.err)
        report = Report(result)
        self.consistent(report, "--strict" in args)
        return report

    def proven(self, body: str, *args: str, **more: Any) -> Report:
        """check, for a table with the column ref added."""
        return self.check(with_ref(body), *args, **more)

    def consistent(self, r: Report, strict: bool = False) -> None:
        """Exit code, verdict and counts follow from the findings and refused files."""
        s = r.summary
        self.assertEqual(s["exit_code"], r.code)
        # INFO that is not shown is still counted, so that it cannot vanish unnoticed.
        self.assertEqual(s["total_findings"], len(r.findings) + s["hidden_info"])
        self.assertEqual(s["total_findings"], sum(s["by_severity"].values()))
        levels = [f["severity"] for f in r.findings]
        if any(f["severity"] == "HIGH" and f["rule_id"] != "BLK-000" for f in r.findings):
            self.assertEqual((s["verdict"], r.code), ("unhealthy", 2))
        elif "HIGH" in levels:
            self.assertIn(s["verdict"], ("unhealthy", "unknown"))
            self.assertEqual(r.code, 2)
        elif "BLK-012" in r.rules:
            self.assertEqual((s["verdict"], r.code), ("unknown", 1))
        elif "MEDIUM" in levels or (strict and "INFO" in levels):
            self.assertEqual((s["verdict"], r.code), ("needs-attention", 1))
        else:
            self.assertEqual((s["verdict"], r.code), ("healthy", 0))

    def expect(self, report: Report, code: int, *rules: str) -> Report:
        """The exact set of rules and the exit code."""
        told = [(f["rule_id"], f["message"]) for f in report.findings]
        self.assertEqual((sorted(report.rules), report.code), (sorted(rules), code), told)
        return report

    def refuse(self, path: str, *args: str) -> Result:
        """A file that cannot be judged: exit 2, one line on stderr, unknown, with and without --json."""
        r = run_cli(path, *args)
        self.assertEqual(r.code, 2, r)
        self.assertNotIn("Traceback", r.err + r.out)
        told = r.err.strip().split("\n")
        self.assertEqual(len(told), 1, r.err)
        self.assertTrue(told[0].startswith("blankcheck: "), r.err)
        self.assertGreater(len(told[0]), len("blankcheck: "))
        self.assertIn("BLK-000", r.out)
        self.assertIn("blankcheck: unknown;", r.out)
        j = Report(run_cli(path, "--json", *args))
        self.assertEqual((j.code, j.summary["verdict"], j.summary["exit_code"]), (2, "unknown", 2))
        self.assertEqual(j.rules, {"BLK-000"})
        self.assertEqual(j.file["verdict"], "unknown")
        self.assertTrue(j.file["error"])
        self.assertTrue(j.err.strip())
        return r

    def usage_error(self, *args: str) -> Result:
        """A run that must not start: exit 2, no report, a message on stderr."""
        r = run_cli(*args)
        self.assertEqual(r.code, 2, (args, r))
        self.assertEqual(r.out, "", args)
        self.assertTrue(r.err.strip(), args)
        self.assertNotIn("Traceback", r.err)
        return r
