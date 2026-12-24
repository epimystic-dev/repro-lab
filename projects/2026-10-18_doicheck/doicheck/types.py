"""Shared datatypes for doicheck.

Severity, Verdict, Finding, ScanResult, and Options form the shape surface
the rest of the package - and the lab-wide shared contract - agrees on.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Tuple


class Severity(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    INFO = "INFO"


class Verdict(str, Enum):
    HEALTHY = "healthy"
    NEEDS_ATTENTION = "needs-attention"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Finding:
    """One rule firing against one identifier or BibTeX field at one line."""

    rule_id: str
    severity: Severity
    message: str
    subject: str
    line: int
    path: str = ""
    hint: str = ""
    citation: str = ""

    def to_dict(self) -> dict:
        return {
            "rule_id": self.rule_id,
            "severity": self.severity.value,
            "message": self.message,
            "subject": self.subject,
            "line": self.line,
            "path": self.path,
            "hint": self.hint,
            "citation": self.citation,
        }


@dataclass
class ScanResult:
    """Outcome of scanning one or more files."""

    findings: List[Finding] = field(default_factory=list)
    files_scanned: int = 0
    identifiers_scanned: int = 0
    verdict: Verdict = Verdict.UNKNOWN
    error: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "verdict": self.verdict.value,
            "files_scanned": self.files_scanned,
            "identifiers_scanned": self.identifiers_scanned,
            "findings": [f.to_dict() for f in self.findings],
            "error": self.error,
        }


def current_date(
    year: Optional[int] = None, month: Optional[int] = None
) -> Tuple[int, int]:
    """Year and month to compare with, from the system clock by default.

    A year without a month counts as December of that year.
    """
    if year is None:
        today = datetime.date.today()
        return today.year, today.month if month is None else month
    return year, 12 if month is None else month


@dataclass(frozen=True)
class Options:
    """Scan-time options surfaced by the CLI."""

    strict: bool = False
    include_info: bool = False
    disabled: Tuple[str, ...] = ()
    only: Tuple[str, ...] = ()
    current_year: Optional[int] = None
    current_month: Optional[int] = None

    def __post_init__(self) -> None:
        year, month = current_date(self.current_year, self.current_month)
        object.__setattr__(self, "current_year", year)
        object.__setattr__(self, "current_month", month)

    def rule_enabled(self, rule_id: str) -> bool:
        if self.only and rule_id not in self.only:
            return False
        if rule_id in self.disabled:
            return False
        return True


__all__ = [
    "Severity",
    "Verdict",
    "Finding",
    "ScanResult",
    "Options",
    "current_date",
]
