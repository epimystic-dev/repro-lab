"""The command line: python -m blankcheck FILE..."""
from __future__ import annotations

import argparse
import re
import sys
from typing import Any, NoReturn, Optional, Sequence, TextIO

from . import __version__, codebook
from .model import Options, Refused
from .report import as_json, text, visible
from .rules import ALL_RULES
from .scanner import ENCODINGS, scan
from .verdict import exit_code

_WHOLE = re.compile(r"[0-9]{1,15}\Z")


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        super().error(visible(message))

    def _print_message(self, message: str, file: Any = None) -> None:
        if message:
            _say(file, message)


class _Once(argparse.Action):
    """An option with one value. A second one would silently replace the first."""

    def __call__(self, parser: argparse.ArgumentParser, namespace: argparse.Namespace,
                 values: Any, option_string: Optional[str] = None) -> None:
        given = namespace.__dict__.setdefault("_given", set())
        if self.dest in given:
            parser.error("%s can be given only once" % option_string)
        given.add(self.dest)
        setattr(namespace, self.dest, values)


def _positive(value: str) -> int:
    if not _WHOLE.match(value) or not int(value):
        raise argparse.ArgumentTypeError("a whole number above 0 is needed")
    return int(value)


def _parser() -> argparse.ArgumentParser:
    p = _Parser(prog="blankcheck", allow_abbrev=False, description=(
        "Says what the averages in a results table did with the empty cells and the zeros."))
    p.add_argument("paths", nargs="*", metavar="FILE",
                   help="a .csv, .tsv, .tab, .jsonl or .ndjson file")
    p.add_argument("--claim", action="append", default=[], metavar="STAT:COLUMN=NUMBER",
                   help="test a published number; STAT is mean (default), median, total, rate or "
                        "count (repeatable)")
    p.add_argument("--where", action="append", default=[], metavar="COLUMN=TEXT",
                   help="keep only the rows whose cell has exactly this text (repeatable)")
    p.add_argument("--codebook", action=_Once, metavar="FILE",
                   help="a JSON file that says what each mark means")
    p.add_argument("--average", action="append", default=[], metavar="NAME=CELLS",
                   help="the row or column NAME averages FIRST..LAST, or A,B,C (repeatable)")
    p.add_argument("--label", action="append", default=[], metavar="NAME=WHAT",
                   help="read rows and columns called NAME as average, median, total, count, data "
                        "or other (repeatable)")
    p.add_argument("--delimiter", action=_Once, choices=("comma", "semicolon", "tab"), default="",
                   help="what separates the cells (default: decided from the file)")
    p.add_argument("--decimal", action=_Once, choices=("auto", "point", "comma"), default="auto",
                   help="the decimal sign (default: auto)")
    p.add_argument("--encoding", action=_Once, choices=ENCODINGS, default="",
                   help="the encoding (default: UTF-8, or UTF-16 with a byte-order mark)")
    p.add_argument("--header-line", action=_Once, type=_positive, metavar="N",
                   help="the line that holds the column names (default: 1)")
    p.add_argument("--units", action="store_true", help="the line under the names gives units")
    p.add_argument("--max-bytes", action=_Once, type=_positive, metavar="N",
                   default=Options.max_bytes, help="refuse a larger file (default: %(default)s)")
    p.add_argument("--json", action="store_true", help="write one JSON document")
    p.add_argument("--strict", action="store_true", help="show INFO findings and let them count")
    p.add_argument("--include-info", action="store_true", help="show INFO findings")
    p.add_argument("--disable", action="append", default=[], metavar="RULE",
                   help="switch a rule off (repeatable)")
    p.add_argument("--list-rules", action="store_true", help="list the rules and stop")
    p.add_argument("--version", action="version", version="blankcheck " + __version__)
    return p


def main(argv: Optional[Sequence[str]] = None, stdout: Optional[TextIO] = None,
         stderr: Optional[TextIO] = None) -> int:
    out, err = stdout or sys.stdout, stderr or sys.stderr
    args = _parser().parse_args(argv)
    try:
        if out is None:
            raise Refused("there is no standard output to write to")
        return _run(args, out, err)
    except Refused as e:
        problem = str(e)
    except OSError as e:
        problem = "the result could not be written: %s" % (e.strerror or e)
        _give_up(out)
    except Exception as e:
        problem = "internal error: %s: %s" % (type(e).__name__, e)
    _say(err, "blankcheck: %s\n" % visible(problem))
    return 2


def _say(stream: Optional[TextIO], message: str) -> None:
    """Write a message. If its stream is closed, the exit code has to say it."""
    try:
        if stream is not None:
            stream.write(message)
            stream.flush()
    except (OSError, ValueError):
        pass


def _give_up(out: TextIO) -> None:
    """Close a broken output, so that Python does not fail on it again when it exits."""
    try:
        out.close()
    except OSError:
        pass


def _run(args: argparse.Namespace, out: TextIO, err: Optional[TextIO]) -> int:
    if args.list_rules:
        for r in ALL_RULES:
            out.write("%s %-6s %s\n    %s\n" % (r.id, r.severity.value, r.title, r.description))
        return 0
    if not args.paths:
        raise Refused("name at least one file")
    options = Options(
        strict=args.strict, include_info=args.include_info, disabled=tuple(args.disable),
        claims=tuple(args.claim), where=tuple(args.where), labels=tuple(args.label),
        averages=tuple(args.average),
        delimiter=args.delimiter, decimal=args.decimal, encoding=args.encoding,
        header_line=args.header_line, units=args.units, max_bytes=args.max_bytes)
    result = scan(args.paths, options, _codebook(args.codebook))
    for r in result.files:
        if r.error is not None:
            _say(err, "blankcheck: %s: %s\n" % (visible(r.path), visible(r.error)))
    out.write(as_json(result, options) if args.json else text(result, options))
    out.flush()
    return exit_code(result)


def _codebook(path: Optional[str]) -> Optional[codebook.Codebook]:
    if path is None:
        return None
    try:
        return codebook.load(path)
    except Refused as e:
        raise Refused("%s: %s" % (path, e))
