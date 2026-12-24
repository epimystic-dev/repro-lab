"""Scanner: open file(s), run rules, roll up verdict."""

from __future__ import annotations

import os
from typing import Callable, Iterable, Iterator, List, Tuple

from ._walk import walk
from .layouts import ParsedFile, parse_file
from .parser import has_result
from .rules import run_across, run_file
from .types import Finding, Options, ScanResult, Severity
from .verdict import compute_verdict


_PLAUSIBLE_EXTS = (".json", ".jsonl")


def _plausible(name: str) -> bool:
    base = os.path.basename(name).lower()
    return any(base.endswith(ext) for ext in _PLAUSIBLE_EXTS)


def _scan(files: Iterable[Tuple[ParsedFile, bool]], options: Options
          ) -> ScanResult:
    """Judge parsed files; the flag says that the user named the file."""
    result = ScanResult()
    parsed = []
    for f, named in files:
        try:
            findings = run_file(f, options, named)
            records = sum(has_result(rec) for rec in f.records)
        except Exception as e:
            # Whatever goes wrong with one file, the others are still judged.
            result.findings.append(
                _unreadable(f.path, "cannot check file: " + _reason(e)))
            continue
        parsed.append(f)
        result.findings.extend(findings)
        result.records_scanned += records
        if f.foreign and not named:
            result.files_skipped += 1
        else:
            result.files_scanned += 1
        if f.layout is not None:
            result.layouts[f.path] = f.layout
    try:
        result.findings.extend(run_across(parsed, options))
    except Exception as e:
        result.findings.append(_unreadable(
            "(all files)", "cannot compare the files: " + _reason(e)))
    return result


def _finish(result: ScanResult, options: Options) -> ScanResult:
    result.findings.sort(key=lambda f: (f.path, f.line, f.rule_id))
    result.verdict = compute_verdict(
        result.findings, result.records_scanned, options)
    return result


def scan_text(content: str, path: str, options: Options) -> ScanResult:
    return _finish(_scan([(parse_file(content, path), True)], options),
                   options)


def _read(path: str) -> ParsedFile:
    """Read and parse one file. May raise OSError."""
    with open(path, "rb") as f:
        raw = f.read()
    try:
        return parse_file(raw.decode("utf-8-sig"), path)
    except UnicodeDecodeError as e:
        line = raw[:e.start].count(b"\n") + 1
    parsed = parse_file(raw.decode("utf-8-sig", errors="replace"), path)
    if not parsed.foreign:
        parsed.problems.append(
            (line, "the file is not valid UTF-8, first at line %d" % line))
    return parsed


def _reason(e: Exception) -> str:
    try:
        text = str(e)
    except Exception:
        text = "(no message)"
    return text if isinstance(e, OSError) else type(e).__name__ + ": " + text


def _unreadable(path: str, message: str, hint: str = "") -> Finding:
    return Finding(
        rule_id="EVAL-000",
        severity=Severity.HIGH,
        message=message,
        subject="",
        line=0,
        path=path,
        hint=hint,
        citation="",
    )


def _candidates(paths: Iterable[str], locked: Callable[[OSError], None]
                ) -> Iterator[Tuple[str, bool]]:
    """Every file to read, and whether the user named it.

    ``locked`` gets the error of each folder that cannot be listed.
    """
    for p in paths:
        if not os.path.isdir(p):
            yield p, True
            continue
        for root, dirs, files in walk(p, locked):
            # The order decides which of two scores is called the first.
            dirs.sort()
            for name in sorted(files):
                if _plausible(name):
                    yield os.path.join(root, name), False


def scan_file(path: str, options: Options) -> ScanResult:
    try:
        parsed = _read(path)
    except Exception as e:
        result = ScanResult(
            findings=[_unreadable(path, "cannot read file: " + _reason(e))],
            error=_reason(e))
        return _finish(result, options)
    return _finish(_scan([(parsed, True)], options), options)


def scan_paths(paths: Iterable[str], options: Options) -> ScanResult:
    """Read all files first, because some rules compare records of several."""
    files = []
    unreadable: List[Finding] = []

    def locked(e: OSError) -> None:
        unreadable.append(_unreadable(
            e.filename, "cannot read folder: " + _reason(e),
            "if this is expected, name the files instead of the folder"))

    for path, named in _candidates(paths, locked):
        try:
            files.append((_read(path), named))
        except Exception as e:
            unreadable.append(
                _unreadable(path, "cannot read file: " + _reason(e)))
    result = _scan(files, options)
    result.findings.extend(unreadable)
    return _finish(result, options)


__all__ = ["scan_text", "scan_file", "scan_paths"]
