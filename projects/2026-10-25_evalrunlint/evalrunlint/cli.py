"""Command-line entry for evalrunlint.

Invokable as ``python -m evalrunlint`` (via __main__.py). argparse owns
``--help`` and unknown-flag handling, which keeps the exit-code contract
in repro-lab/docs/CONVENTIONS.md intact.
"""

from __future__ import annotations

import argparse
import sys
from typing import Optional, Sequence, TextIO

from . import __version__
from .report import write_json, write_text
from .scanner import scan_paths
from .types import Options, end_of_year, one_day_ahead, this_year
from .verdict import exit_code


def _parse_argv(argv: Sequence[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="evalrunlint",
        description=(
            "Offline linter for evaluation-harness result files"
            " (lm-eval-harness, EvalPlus, LightEval and the like)."
            " Zero network, zero third-party dependencies."
        ),
    )
    p.add_argument(
        "--version", action="version",
        version="evalrunlint " + __version__,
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
    p.add_argument(
        "--current-year", type=int, default=None, metavar="YEAR",
        help="treat YEAR as 'current year' for future-date rules"
             " (default: the current year, from the system clock)",
    )
    from . import ALL_RULES

    args = p.parse_args(list(argv))
    unknown = sorted((set(args.only) | set(args.disable))
                     - {rule.id for rule in ALL_RULES})
    if unknown:
        p.error("unknown rule id: " + ", ".join(unknown))
    return args


def _main(
    argv: Optional[Sequence[str]] = None,
    stdout: Optional[TextIO] = None,
    stderr: Optional[TextIO] = None,
) -> int:
    stdout = stdout if stdout is not None else sys.stdout
    stderr = stderr if stderr is not None else sys.stderr
    args = _parse_argv(argv if argv is not None else sys.argv[1:])
    options = Options(
        strict=args.strict,
        include_info=args.include_info,
        disabled=tuple(args.disable),
        only=tuple(args.only),
        current_year=(this_year() if args.current_year is None
                      else args.current_year),
        latest_time=(one_day_ahead() if args.current_year is None
                     else end_of_year(args.current_year)),
    )
    result = scan_paths(args.paths, options)
    if args.json:
        write_json(result, stdout)
    else:
        write_text(result, stdout)
    return exit_code(result.verdict, options)


def main(
    argv: Optional[Sequence[str]] = None,
    stdout: Optional[TextIO] = None,
    stderr: Optional[TextIO] = None,
) -> int:
    """Run the command. A crash exits with 2, because 1 means "warnings only"."""
    try:
        return _main(argv, stdout, stderr)
    except Exception as exc:
        try:
            text = ascii(str(exc))[1:-1]
        except Exception:
            text = "(no message)"
        err = stderr if stderr is not None else sys.stderr
        try:
            err.write("evalrunlint: internal error: %s: %s\n" % (type(exc).__name__, text))
        except Exception:
            # stderr is closed or full; the exit code still counts. Python would
            # flush sys.stderr again at exit and end with 120.
            if err is sys.stderr:
                sys.stderr = None
        return 2


__all__ = ["main"]
