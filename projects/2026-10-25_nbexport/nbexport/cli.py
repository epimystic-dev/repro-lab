"""Command-line entry for nbexport.

Invokable as ``python -m nbexport`` (via __main__.py). argparse owns
``--help`` and unknown-flag handling, which keeps the exit-code contract
in repro-lab/docs/CONVENTIONS.md intact.

Two usage shapes:

  - Default: scan one or more notebooks and report ordering defects.
  - ``--emit-script linear|executed``: additionally write a .py file
    with the cells in the chosen order. A file that this tool did not
    write is replaced only with ``--force``, and the exit code is the
    higher of the linter's and the exporter's.
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import List, Optional, Sequence, TextIO, Tuple

from . import ALL_RULES, __version__
from .export import SCRIPT_MARK, export_script
from .notebook import parse_notebook, read_text
from .report import _visible, write_json, write_text
from .scanner import scan_paths
from .types import ExportError, Options
from .verdict import exit_code


def _parse_argv(argv: Sequence[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="nbexport",
        description=(
            "Lint Jupyter notebooks for execution-order defects, and"
            " optionally emit a .py script in linear or recorded"
            " execution order. Zero network, zero third-party"
            " dependencies."
        ),
    )
    p.add_argument(
        "--version", action="version",
        version="nbexport " + __version__,
    )
    p.add_argument(
        "paths", nargs="+",
        help="file(s) or director(y|ies) to scan",
    )
    p.add_argument(
        "--json", action="store_true",
        help="emit machine-readable JSON findings instead of text",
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
        "--emit-script", choices=("linear", "executed"), default=None,
        help="additionally write a .py script in the given order."
             " 'linear' = file order; 'executed' = recorded"
             " execution_count order",
    )
    p.add_argument(
        "-o", "--output", default=None, metavar="PATH",
        help="output path for --emit-script (defaults to <input>.py);"
             " '-' writes the script to stdout instead of the report",
    )
    p.add_argument(
        "--force", action="store_true",
        help="let --emit-script overwrite a file that nbexport did not"
             " write",
    )
    args = p.parse_args(list(argv))
    unknown = sorted((set(args.only) | set(args.disable))
                     - {rule.id for rule in ALL_RULES})
    if unknown:
        p.error("unknown rule id: " + ", ".join(map(_visible, unknown)))
    if args.output is not None and len(args.paths) > 1:
        p.error("-o takes the script of one notebook, but "
                + str(len(args.paths)) + " paths were given")
    if args.output == "-" and args.json:
        p.error("-o - and --json both write to stdout")
    return args


def _is_foreign(path: str) -> bool:
    """True for an existing file that this tool did not write.

    Devices and pipes hold nothing that could be lost.
    """
    if not os.path.isfile(path):
        return False
    mark = SCRIPT_MARK.encode("ascii")
    with open(path, "rb") as f:
        return f.read(len(mark)) != mark


def _write_stdout(script: str, stdout: TextIO) -> None:
    """Write UTF-8 with plain line feeds, whatever the console uses."""
    raw = getattr(stdout, "buffer", None)
    if raw is None:
        stdout.write(script)
        return
    stdout.flush()
    raw.write(script.encode("utf-8", "backslashreplace"))
    raw.flush()


def _is_same_file(a: str, b: str) -> bool:
    return (os.path.exists(a) and os.path.exists(b)
            and os.path.samefile(a, b))


def _written_from(path: str, out_path: str,
                  written: List[Tuple[str, str]]) -> Optional[str]:
    """Another notebook whose script this run wrote to ``out_path``."""
    if not os.path.exists(out_path):
        return None
    for source, target in written:
        if (os.path.samefile(out_path, target)
                and not os.path.samefile(path, source)):
            return source
    return None


def _emit(path: str, args: argparse.Namespace, stdout: TextIO,
          stderr: TextIO, written: List[Tuple[str, str]]
          ) -> Tuple[int, List[ExportError]]:
    """Write the script of one notebook. Returns 0, 1 when a cell does
    not parse, or 2 when no script was written. ``written`` collects the
    notebook and the target of each script of this run."""
    def fail(message: str) -> Tuple[int, List[ExportError]]:
        stderr.write("nbexport: " + _visible(message) + "\n")
        return 2, []

    # Only works on explicit file paths, not directories: a reader asked
    # for a script per notebook, and fanning out silently would be
    # surprising.
    if os.path.isdir(path):
        return fail("--emit-script requires a file path, not a"
                    " directory: " + path)
    try:
        content = read_text(path)
    except (OSError, UnicodeDecodeError) as e:
        return fail("cannot read " + path + ": " + str(e))
    nb = parse_notebook(content)
    if nb.parse_error:
        return fail("cannot parse " + path + ": " + nb.parse_error)
    script, broken = export_script(nb, args.emit_script)
    if args.output == "-":
        _write_stdout(script, stdout)
    else:
        out_path = args.output
        if out_path is None:
            out_path = os.path.splitext(path)[0] + ".py"
        try:
            if any(_is_same_file(out_path, p) for p in args.paths):
                return fail(out_path + " is one of the notebooks to read;"
                            " nothing was written for " + path
                            + ". Use -o to name another file")
            other = _written_from(path, out_path, written)
            if other is not None:
                return fail(out_path + " already holds the script of "
                            + other + "; nothing was written for " + path
                            + ". Use -o to name another file")
            if not args.force and _is_foreign(out_path):
                return fail(out_path + " exists and was not written by"
                            " nbexport; nothing was written. --force"
                            " overwrites it")
            with open(out_path, "wb") as f:
                # A lone surrogate has no UTF-8 form. Its cell does not
                # parse and is reported below.
                f.write(script.encode("utf-8", "backslashreplace"))
            written.append((path, out_path))
        except OSError as e:
            return fail("cannot write " + out_path + ": " + str(e))
    for index, message in broken:
        stderr.write("nbexport: " + _visible(path) + ": cell[" + str(index)
                     + "] does not parse: " + _visible(message) + "\n")
    return (1 if broken else 0,
            [ExportError(path, index, message) for index, message in broken])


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
        emit_mode=args.emit_script or "none",
    )
    result = scan_paths(args.paths, options)
    code = exit_code(result.verdict, options)
    if args.emit_script is not None:
        written: List[Tuple[str, str]] = []
        for path in args.paths:
            emitted, broken = _emit(path, args, stdout, stderr, written)
            code = max(code, emitted)
            result.export_errors.extend(broken)
    if args.json:
        write_json(result, stdout)
    elif args.emit_script is None or args.output != "-":
        write_text(result, stdout)
    return code


def main(*args, **kwargs):
    """Run the command. A crash exits with 2, because 1 means "warnings only"."""
    try:
        return _main(*args, **kwargs)
    except Exception as exc:
        text = ascii(str(exc))[1:-1]
        sys.stderr.write("nbexport: internal error: %s: %s\n" % (type(exc).__name__, text))
        return 2


__all__ = ["main"]
