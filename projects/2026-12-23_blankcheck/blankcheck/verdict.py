"""From findings to a verdict, and from a verdict to an exit code."""
from __future__ import annotations

from typing import Sequence

from .model import Finding, ScanResult, Severity, Verdict

OPEN = "BLK-012"            # a question: the verdict is unknown until it is settled

_WORST_FIRST = (Verdict.UNHEALTHY, Verdict.UNKNOWN, Verdict.NEEDS_ATTENTION, Verdict.HEALTHY)


def verdict_of(findings: Sequence[Finding], strict: bool) -> Verdict:
    severities = {f.severity for f in findings}
    if Severity.HIGH in severities:
        return Verdict.UNHEALTHY
    if any(f.rule_id == OPEN for f in findings):
        return Verdict.UNKNOWN
    if Severity.MEDIUM in severities or (strict and Severity.INFO in severities):
        return Verdict.NEEDS_ATTENTION
    return Verdict.HEALTHY


def combine(verdicts: Sequence[Verdict]) -> Verdict:
    """The worst of them; unknown if there is none."""
    return min(verdicts, key=_WORST_FIRST.index, default=Verdict.UNKNOWN)


def exit_code(result: ScanResult) -> int:
    """2 for a HIGH finding, which includes every file that was not read; 1 for anything else that
    needs a look, an open question included; 0 only for healthy.
    """
    if result.verdict is Verdict.HEALTHY:
        return 0
    severe = any(f.severity is Severity.HIGH for f in result.findings)
    return 2 if severe or not result.findings else 1
