"""Shared datatypes for nbexport.

Severity, Verdict, Finding, ScanResult, and Options form the shape surface
the rest of the package - and the lab-wide shared contract - agrees on.
"""

from __future__ import annotations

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
    """One rule firing against one notebook cell."""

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


@dataclass(frozen=True)
class ExportError:
    """One cell that ``--emit-script`` wrote although it does not parse."""

    path: str
    cell: int
    message: str

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "cell": self.cell,
            "message": self.message,
        }


@dataclass
class ScanResult:
    """Outcome of scanning one or more notebooks."""

    findings: List[Finding] = field(default_factory=list)
    files_scanned: int = 0
    code_cells_scanned: int = 0
    verdict: Verdict = Verdict.UNKNOWN
    error: Optional[str] = None
    export_errors: List[ExportError] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "verdict": self.verdict.value,
            "files_scanned": self.files_scanned,
            "code_cells_scanned": self.code_cells_scanned,
            "findings": [f.to_dict() for f in self.findings],
            "error": self.error,
            "export_errors": [e.to_dict() for e in self.export_errors],
        }


@dataclass(frozen=True)
class Options:
    """Scan-time options surfaced by the CLI."""

    strict: bool = False
    include_info: bool = False
    disabled: Tuple[str, ...] = ()
    only: Tuple[str, ...] = ()
    emit_mode: str = "none"  # none | linear | executed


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
    "ExportError",
    "ScanResult",
    "Options",
]
