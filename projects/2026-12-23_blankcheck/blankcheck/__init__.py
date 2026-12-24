"""blankcheck - says what the averages in a results table did with the empty cells.

It reads a CSV, TSV or JSON Lines file, takes every printed average or total again with the
gaps left out, with the gaps counted as 0 and in a few less usual ways, and reports which way
gives the printed number. No network, standard library only, Python 3.9 or later.

Which cells an average covers is decided by the numbers or by the user, never by a guess. A clean run
means that every average was placed and that no gap or zero under one is unexplained. It never means
that the numbers are true or that the gaps are harmless.
"""
from __future__ import annotations

__version__ = "0.1.0"

from .model import Finding, Options, Rule, ScanResult, Severity, Verdict
from .rules import ALL_RULES
from .scanner import scan

__all__ = [
    "__version__",
    "Severity",
    "Verdict",
    "Finding",
    "ScanResult",
    "Options",
    "Rule",
    "ALL_RULES",
    "scan",
]
