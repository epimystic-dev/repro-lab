"""Command-line entry for doicheck.

Invokable as ``python -m doicheck`` (via __main__.py). argparse owns
``--help`` and unknown-flag handling, which keeps the exit-code contract
in repro-lab/docs/CONVENTIONS.md intact.
"""

from __future__ import annotations

import argparse
import re
import sys
from typing import Optional, Sequence, TextIO, Tuple

from . import __version__
from .report import write_json, write_text
from .rules import REGISTRY
from .scanner import scan_paths
from .types import Options
from .verdict import exit_code


def _year_and_month(text: str) -> Tuple[int, int]:
    """Parse the YYYY-MM argument of ``--current-date``."""
    if not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", text):
        raise argparse.ArgumentTypeError(
            "expected YYYY-MM, got " + ascii(text))
    return int(text[:4]), int(text[5:])


def _parse_argv(argv: Sequence[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="doicheck",
        description=(
            "Offline linter for scholarly identifiers (DOI, arXiv, ORCID,"
            " ISBN) and BibTeX hygiene. Zero network, zero third-party"
            " dependencies."
        ),
    )
    p.add_argument(
        "--version", action="version", version="doicheck " + __version__,
    )
    p.add_argument(
        "paths", nargs="+",
        help="file(s) or director(y|ies) to scan",
    )
    p.add_argument(
        "--json", action="store_true",
        help="emit machine-readable JSON instead of text",
    )
    p.add_argument(
        "--strict", action="store_true",
        help="surface INFO rules and treat INFO-only outcomes as"
             " needs-attention",
    )
    p.add_argument(
        "--include-info", action="store_true",
        help="surface INFO rules in output (without upgrading verdict)",
    )
    p.add_argument(
        "--disable", action="append", default=[], metavar="RULE_ID",
        help="disable a rule (repeatable)",
    )
    p.add_argument(
        "--only", action="append", default=[], metavar="RULE_ID",
        help="run only the given rule (repeatable)",
    )
    today = p.add_mutually_exclusive_group()
    today.add_argument(
        "--current-date", type=_year_and_month, default=None,
        metavar="YYYY-MM",
        help="treat YYYY-MM as the current month for future-date rules"
             " (default: the current month, from the system clock)",
    )
    today.add_argument(
        "--current-year", type=int, default=None, metavar="YEAR",
        help="the same as --current-date YEAR-12",
    )
    args = p.parse_args(list(argv))
    known = [r.id for r in REGISTRY]
    for rule_id in args.disable + args.only:
        if rule_id not in known:
            p.error("unknown rule id " + ascii(rule_id)
                    + " (choose from " + ", ".join(known) + ")")
    return args


def main(
    argv: Optional[Sequence[str]] = None,
    stdout: Optional[TextIO] = None,
    stderr: Optional[TextIO] = None,
) -> int:
    """Run the command.

    A crash exits with 2, because 1 means "warnings only".
    """
    try:
        return _main(argv, stdout, stderr)
    except Exception as exc:
        try:
            text = ascii(str(exc))[1:-1]
        except Exception:
            text = "(no message)"
        err = stderr if stderr is not None else sys.stderr
        try:
            err.write("doicheck: internal error: %s: %s\n" % (type(exc).__name__, text))
        except Exception:
            # stderr is closed or full; the exit code still counts. Python would
            # flush sys.stderr again at exit and end with 120.
            if err is sys.stderr:
                sys.stderr = None
        return 2


def _main(
    argv: Optional[Sequence[str]] = None,
    stdout: Optional[TextIO] = None,
    stderr: Optional[TextIO] = None,
) -> int:
    stdout = stdout if stdout is not None else sys.stdout
    stderr = stderr if stderr is not None else sys.stderr
    args = _parse_argv(argv if argv is not None else sys.argv[1:])
    year, month = args.current_date or (args.current_year, None)
    options = Options(
        strict=args.strict,
        include_info=args.include_info,
        disabled=tuple(args.disable),
        only=tuple(args.only),
        current_year=year,
        current_month=month,
    )
    result = scan_paths(args.paths, options)
    if args.json:
        write_json(result, stdout)
    else:
        write_text(result, stdout)
    return exit_code(result.verdict, options)


__all__ = ["main"]
