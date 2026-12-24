"""Scanner: open notebook(s), run rules, roll up verdict."""

from __future__ import annotations

import os
from typing import Iterable

from ._walk import walk
from .notebook import parse_notebook, read_text
from .rules import run_all
from .types import Finding, Options, ScanResult, Severity, Verdict
from .verdict import compute_verdict


_PLAUSIBLE_EXTS = (".ipynb",)


def _plausible(name: str) -> bool:
    base = os.path.basename(name).lower()
    return any(base.endswith(ext) for ext in _PLAUSIBLE_EXTS)


def scan_text(content: str, path: str, options: Options) -> ScanResult:
    findings = run_all(content, path, options)
    nb = parse_notebook(content)
    r = ScanResult(
        findings=findings,
        files_scanned=1,
        code_cells_scanned=len(nb.code_cells),
    )
    r.verdict = compute_verdict(findings, r.files_scanned, options)
    return r


def describe(exc: Exception) -> str:
    """The type and the message of an error that nobody expected."""
    try:
        return type(exc).__name__ + ": " + str(exc)
    except Exception:
        return type(exc).__name__ + ": (no message)"


def _unreadable(path: str, message: str, reason: str) -> ScanResult:
    return ScanResult(
        findings=[Finding(
            rule_id="NBX-000",
            severity=Severity.HIGH,
            message=message + reason,
            subject="",
            line=0,
            path=path,
            hint="",
            citation="",
        )],
        files_scanned=0,
        code_cells_scanned=0,
        verdict=Verdict.UNHEALTHY,
        error=reason,
    )


def scan_file(path: str, options: Options) -> ScanResult:
    try:
        return scan_text(read_text(path), path, options)
    except (OSError, UnicodeDecodeError) as e:
        return _unreadable(path, "cannot read file: ", str(e))
    except Exception as e:
        # Whatever goes wrong with one file, the others are still scanned.
        return _unreadable(path, "cannot check file: ", describe(e))


def scan_paths(paths: Iterable[str], options: Options) -> ScanResult:
    merged = ScanResult()

    def locked(e: OSError) -> None:
        # os.walk() skips a folder that it cannot list without a word.
        merged.findings.extend(_unreadable(
            e.filename, "cannot read folder: ", str(e)).findings)

    for p in paths:
        if os.path.isdir(p):
            for root, _dirs, files in walk(p, locked):
                for name in files:
                    full = os.path.join(root, name)
                    if _plausible(full):
                        r = scan_file(full, options)
                        merged.findings.extend(r.findings)
                        merged.files_scanned += r.files_scanned
                        merged.code_cells_scanned += r.code_cells_scanned
        else:
            r = scan_file(p, options)
            merged.findings.extend(r.findings)
            merged.files_scanned += r.files_scanned
            merged.code_cells_scanned += r.code_cells_scanned
    merged.verdict = compute_verdict(
        merged.findings, merged.files_scanned, options,
    )
    merged.findings.sort(key=lambda f: (f.path, f.line, f.rule_id))
    return merged


__all__ = ["scan_text", "scan_file", "scan_paths"]
