"""Command-line entry for seedaudit."""

from __future__ import annotations

import argparse
import sys
from typing import Dict, FrozenSet, Optional, Sequence, TextIO, Tuple

from . import __version__
from .families import FAMILY_NAMES
from .report import write_json, write_text
from .rules import REGISTRY
from .scanner import scan_paths
from .types import Options
from .verdict import exit_code


def _seeding_call(text: str) -> Tuple[str, FrozenSet[str]]:
    """Parse one DOTTED=FAMILY[,FAMILY...] argument."""
    dotted, _, names = text.partition("=")
    dotted = dotted.strip()
    if not all(p.isidentifier() for p in dotted.lstrip(".").split(".")):
        raise argparse.ArgumentTypeError(
            "expected DOTTED=FAMILY[,FAMILY...], got " + ascii(text))
    families = set()
    for name in names.split(","):
        if name.strip() not in FAMILY_NAMES:
            raise argparse.ArgumentTypeError(
                "unknown family " + ascii(name.strip())
                + " (choose from " + ", ".join(FAMILY_NAMES) + ")")
        families.update(FAMILY_NAMES[name.strip()])
    return dotted, frozenset(families)


def _parse_argv(argv: Sequence[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="seedaudit",
        description=(
            "AST-based linter: flags Python random-number-generator"
            " calls that run before their library has been seeded."
            " Reads code; never runs it. Zero third-party dependencies."
        ),
    )
    p.add_argument(
        "--version", action="version", version="seedaudit " + __version__,
    )
    p.add_argument(
        "paths", nargs="+",
        help="Python file(s) or director(y|ies) to scan",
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
        "--seeding-call", action="append", default=[], type=_seeding_call,
        metavar="DOTTED=FAMILY[,FAMILY...]",
        help="name a function of another module that seeds these families"
             " (repeatable); families: " + ", ".join(FAMILY_NAMES),
    )
    args = p.parse_args(list(argv))
    known = [r.id for r in REGISTRY]
    for rule_id in args.disable + args.only:
        if rule_id not in known:
            p.error("unknown rule id " + ascii(rule_id)
                    + " (choose from " + ", ".join(known) + ")")
    return args


def _main(
    argv: Optional[Sequence[str]] = None,
    stdout: Optional[TextIO] = None,
) -> int:
    stdout = stdout if stdout is not None else sys.stdout
    args = _parse_argv(argv if argv is not None else sys.argv[1:])
    declared: Dict[str, FrozenSet[str]] = {}
    for dotted, families in args.seeding_call:
        declared[dotted] = declared.get(dotted, frozenset()) | families
    options = Options(
        strict=args.strict,
        include_info=args.include_info,
        disabled=tuple(args.disable),
        only=tuple(args.only),
        seeding_calls=tuple(declared.items()),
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
        return _main(argv, stdout)
    except Exception as exc:
        try:
            text = ascii(str(exc))[1:-1]
        except Exception:
            text = "(no message)"
        err = stderr if stderr is not None else sys.stderr
        try:
            err.write("seedaudit: internal error: %s: %s\n" % (type(exc).__name__, text))
        except Exception:
            # stderr is closed or full; the exit code still counts. Python would
            # flush sys.stderr again at exit and end with 120.
            if err is sys.stderr:
                sys.stderr = None
        return 2


__all__ = ["main"]
