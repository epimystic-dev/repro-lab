"""Scanner: open file(s), run rules, roll up verdict."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, Iterable, Iterator, List, Optional

from ._walk import walk
from .bibtex import BibEntry, index_keys, is_bibliography, parse_bibtex
from .rules import run_all
from .types import Finding, Options, ScanResult, Severity, Verdict
from .verdict import compute_verdict


# File extensions we treat as "citations or identifiers may live here".
# Users can always pass a specific file explicitly.
_PLAUSIBLE_EXTS = (".bib", ".bibtex", ".tex", ".txt", ".md", ".rst")


def _plausible(name: str) -> bool:
    base = os.path.basename(name).lower()
    return any(base.endswith(ext) for ext in _PLAUSIBLE_EXTS)


def _count_identifiers(text: str, entries: List[BibEntry]) -> int:
    # Rough count for the status line only - DOI anchor plus one per entry.
    return (text.count("10.") + text.count("arXiv:") + text.count("ORCID")
            + len(entries))


@dataclass
class _Source:
    """One input file, read and parsed; ``failure`` if that went wrong."""

    path: str
    text: str = ""
    entries: List[BibEntry] = field(default_factory=list)
    failure: Optional[ScanResult] = None


def _not_checked(path: str, message: str, error: str) -> ScanResult:
    """DOI-000: this file was not checked."""
    return ScanResult(
        findings=[Finding(
            rule_id="DOI-000",
            severity=Severity.HIGH,
            message=message,
            subject="",
            line=0,
            path=path,
            hint="",
            citation="",
        )],
        files_scanned=0,
        identifiers_scanned=0,
        verdict=Verdict.UNHEALTHY,
        error=error,
    )


def _internal_error(path: str, exc: Exception) -> ScanResult:
    try:
        detail = type(exc).__name__ + ": " + str(exc)
    except Exception:
        detail = type(exc).__name__ + ": (no message)"
    return _not_checked(path, "internal error: " + detail, detail)


def _parse(content: str, path: str) -> _Source:
    try:
        entries = parse_bibtex(content, is_bibliography(path))
        return _Source(path, content, entries)
    except Exception as exc:
        return _Source(path, failure=_internal_error(path, exc))


def _load(path: str) -> _Source:
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
            content = f.read()
    except OSError as e:
        return _Source(path, failure=_not_checked(
            path, "cannot read file: " + str(e), str(e)))
    except Exception as exc:
        return _Source(path, failure=_internal_error(path, exc))
    return _parse(content, path)


def _check(
    source: _Source, options: Options, all_keys: Dict[str, BibEntry]
) -> ScanResult:
    if source.failure is not None:
        return source.failure
    try:
        findings = run_all(
            source.text, source.path, options, source.entries, all_keys,
        )
        r = ScanResult(
            findings=findings,
            files_scanned=1,
            identifiers_scanned=_count_identifiers(
                source.text, source.entries),
        )
        r.verdict = compute_verdict(findings, r.files_scanned, options)
        return r
    except Exception as exc:
        # One broken rule or file must not end the run for the others.
        return _internal_error(source.path, exc)


def scan_text(content: str, path: str, options: Options) -> ScanResult:
    return _check(_parse(content, path), options, {})


def scan_file(path: str, options: Options) -> ScanResult:
    return _check(_load(path), options, {})


def _load_all(paths: Iterable[str]) -> Iterator[_Source]:
    for p in paths:
        if os.path.isdir(p):
            # os.walk() skips a folder that it cannot list without a word.
            locked: List[OSError] = []
            for root, _dirs, files in walk(p, locked.append):
                for name in files:
                    full = os.path.join(root, name)
                    if _plausible(full):
                        yield _load(full)
            for e in locked:
                yield _Source(e.filename, failure=_not_checked(
                    e.filename, "cannot read folder: " + str(e), str(e)))
        else:
            yield _load(p)


def scan_paths(paths: Iterable[str], options: Options) -> ScanResult:
    # Read everything first: a crossref can point into any of the files.
    # Sorted, so that the result does not depend on the order of a folder.
    sources = sorted(_load_all(paths), key=lambda s: s.path)
    all_keys = index_keys(e for s in sources for e in s.entries)
    merged = ScanResult()
    for source in sources:
        r = _check(source, options, all_keys)
        merged.findings.extend(r.findings)
        merged.files_scanned += r.files_scanned
        merged.identifiers_scanned += r.identifiers_scanned
    merged.verdict = compute_verdict(
        merged.findings, merged.files_scanned, options,
    )
    merged.findings.sort(key=lambda f: (f.path, f.line, f.rule_id))
    return merged


__all__ = ["scan_text", "scan_file", "scan_paths"]
