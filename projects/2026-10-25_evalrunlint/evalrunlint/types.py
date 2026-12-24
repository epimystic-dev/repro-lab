"""Shared datatypes for evalrunlint.

Severity, Verdict, Finding, ScanResult, and Options form the shape surface
the rest of the package - and the lab-wide shared contract - agrees on.
"""

from __future__ import annotations

import datetime
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Tuple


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
    """One rule firing against one record in one result file."""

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
    """Outcome of scanning one or more result files.

    ``records_scanned`` counts the result records that the rules judged.
    ``files_skipped`` counts files in no known layout that a folder scan
    came across; ``layouts`` maps each file that was read to its layout.
    """

    findings: List[Finding] = field(default_factory=list)
    files_scanned: int = 0
    records_scanned: int = 0
    files_skipped: int = 0
    layouts: Dict[str, str] = field(default_factory=dict)
    verdict: Verdict = Verdict.UNKNOWN
    error: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "verdict": self.verdict.value,
            "files_scanned": self.files_scanned,
            "records_scanned": self.records_scanned,
            "files_skipped": self.files_skipped,
            "layouts": dict(self.layouts),
            "findings": [f.to_dict() for f in self.findings],
            "error": self.error,
        }


def this_year() -> int:
    """The year on the clock of the machine running the scan."""
    return datetime.date.today().year


# Clocks and time zones differ, so a day of grace is given.
_DAY = 86400.0


def one_day_ahead() -> float:
    """The latest numeric timestamp that is not in the future."""
    return time.time() + _DAY


def end_of_year(year: int) -> float:
    """The same limit for a run that treats ``year`` as the current one."""
    days = 365 * year + year // 4 - year // 100 + year // 400
    return (days - 719162) * _DAY + _DAY


@dataclass(frozen=True)
class Options:
    """Scan-time options surfaced by the CLI."""

    strict: bool = False
    include_info: bool = False
    disabled: Tuple[str, ...] = ()
    only: Tuple[str, ...] = ()
    current_year: int = field(default_factory=this_year)
    latest_time: float = field(default_factory=one_day_ahead)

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
    "this_year",
    "one_day_ahead",
    "end_of_year",
]
