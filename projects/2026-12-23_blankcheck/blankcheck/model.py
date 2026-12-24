"""The data types that the other modules share."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from fractions import Fraction
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple


class Severity(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    INFO = "INFO"


class Verdict(str, Enum):
    HEALTHY = "healthy"
    NEEDS_ATTENTION = "needs-attention"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"


class Refused(Exception):
    """The input or an option cannot be used. The text says why and what to do.

    hint: what to do if the reason lies outside the format of the file.
    """

    def __init__(self, text: str, hint: str = "") -> None:
        super().__init__(text)
        self.hint = hint


@dataclass(frozen=True)
class Rule:
    id: str
    severity: Severity
    title: str
    description: str
    citation: str
    hint: str


@dataclass(frozen=True)
class Options:
    """What the command line sets. claims, where, labels and averages hold the texts as typed."""
    strict: bool = False
    include_info: bool = False
    disabled: Tuple[str, ...] = ()
    claims: Tuple[str, ...] = ()
    where: Tuple[str, ...] = ()
    labels: Tuple[str, ...] = ()
    averages: Tuple[str, ...] = ()
    delimiter: str = ""             # comma | semicolon | tab, or empty: decided from the file
    decimal: str = "auto"           # auto | point | comma
    encoding: str = ""              # empty: UTF-8, or UTF-16 with a byte-order mark
    header_line: Optional[int] = None       # None: line 1, if it looks like names
    units: bool = False
    max_bytes: int = 50_000_000


# ------------------------------------------------------------------ a table as read

class Number(NamedTuple):
    """A number exactly as written: digits / 10**decimals."""
    digits: int
    decimals: int
    percent: bool = False

    @property
    def value(self) -> Fraction:
        return Fraction(self.digits, 10 ** self.decimals)


@dataclass
class Cell:
    text: str                       # as written, without outer spaces
    kind: str                       # number | gap | bool | text | odd: a number not written as one
    number: Optional[Number] = None
    mark: str = ""                  # for a gap: its text, or a name such as <blank>
    code: bool = False              # an all-nines number far outside the others
    reason: str = ""                # what the reason column says on this row
    state: str = ""                 # the meaning given by the codebook


@dataclass
class Row:
    line: int
    cells: List[Cell]               # empty for a blank line


@dataclass
class Table:
    path: str
    headers: List[str]
    rows: List[Row]
    notes: List[str] = field(default_factory=list)
    records: bool = False           # JSON Lines
    comma: bool = False             # numbers are read with a decimal comma


@dataclass
class Strip:
    """A row, or a column of numbers: something that is averaged, or an average itself."""
    axis: str                       # row | column
    index: int                      # its place in the table
    line: int                       # of a row; 0 for a column
    label: str                      # the text that says what it is, or its name
    cells: List[Cell]               # of a row: under every name; of a column: in every row
    names: Tuple[str, ...]          # texts by which an option can name it
    stat: str = ""                  # what label or option suggest: mean median total count other
    role: str = "data"              # data | average | beside | aside | open
    ruled: bool = False             # --label says so
    group: str = ""                 # the text in the first column of a row

    @property
    def is_candidate(self) -> bool:
        return self.stat in ("mean", "median", "total")


@dataclass
class Model:
    """A table whose rows and columns have been given their roles."""
    table: Table
    rows: List[Strip]
    columns: Dict[int, Strip] = field(default_factory=dict)     # those that hold numbers or gaps
    texts: List[int] = field(default_factory=list)
    bools: List[int] = field(default_factory=list)
    empty: List[int] = field(default_factory=list)      # of columns: no row has a number there
    reason: Optional[int] = None
    unread: Dict[int, "Unread"] = field(default_factory=dict)

    @property
    def numbers(self) -> List[int]:
        return list(self.columns)

    @property
    def data(self) -> List[Strip]:
        return [r for r in self.rows if r.role == "data"]

    @property
    def plain(self) -> List[int]:
        """The columns whose names do not say that they sum up others."""
        return [c for c, s in self.columns.items() if s.role == "data"]


class Unread(NamedTuple):
    """Why a column that seems to hold numbers was not read."""
    why: str
    cells: List[Tuple[int, str]]    # line and text
    results: bool = True            # may well hold results, and not sizes, times or labels


# ------------------------------------------------------------------ averages

class Reading(NamedTuple):
    """What an average would be if the gaps and zeros were treated in one way."""
    name: str
    value: Fraction
    used: int                       # how many values went into it
    zeroed: Tuple[str, ...] = ()    # the kinds of gap that count as 0


@dataclass
class Entry:
    """One printed number and the cells it covers."""
    name: str
    text: str
    printed: Number
    cells: List[Cell]
    line: int
    at: int = -1                    # its place along the average: a column, or a row
    readings: List[Reading] = field(default_factory=list)
    fits: List[Reading] = field(default_factory=list)
    clean: bool = False             # no gap, no zero, no code: only one reading is possible
    lowest: Optional[Fraction] = None       # the smallest and the largest number among the cells
    highest: Optional[Fraction] = None
    scale: int = 1                  # 100 if shares are compared with a percentage
    target: Fraction = Fraction(0)  # the printed number on the scale of the readings
    slack: Fraction = Fraction(0)   # how far rounding can move it


@dataclass
class Line:
    """A summary row, a summary column or a claim, with all its printed numbers."""
    axis: str                       # row | column | claim
    label: str
    stat: str                       # mean | median | total | rate
    scope: str
    items: Sequence[str]            # names of the covered rows or columns
    entries: List[Entry]
    line: int = 0
    index: int = -1                 # its place in the table
    covers: Sequence[int] = ()      # the places of the rows or columns it covers
    stated: bool = False            # --average says so
    judged: bool = True


class Open(NamedTuple):
    """Lines with one label that could not be placed, and what would settle them."""
    label: str
    lines: List[int]
    why: str
    hint: str
    unread: List[int]               # columns with numbers that could not be read stand in the way


# ------------------------------------------------------------------ results

@dataclass(frozen=True)
class Finding:
    rule_id: str
    severity: Severity
    message: str
    subject: str = ""
    line: int = 0
    path: str = ""
    hint: str = ""
    citation: str = ""

    def to_dict(self) -> dict:
        return {"rule_id": self.rule_id, "severity": self.severity.value,
                "message": self.message, "subject": self.subject, "line": self.line,
                "path": self.path, "hint": self.hint, "citation": self.citation}


@dataclass
class Series:
    """The gaps of one column, or of one row under an average column."""
    name: str
    numbers: int
    cells: int
    gaps: str
    codes: int
    zeros: int
    left_out: Optional[Fraction]
    as_zero: Optional[Fraction]
    decimals: int                   # for the text report
    follows: str                    # the category that the gaps follow exactly, if any
    line: int = 0                   # of a row under an average column


@dataclass
class FileReport:
    path: str
    verdict: Verdict = Verdict.UNKNOWN
    error: Optional[str] = None
    rows: int = 0
    summary_rows: int = 0
    columns: List[str] = field(default_factory=list)
    number_columns: List[str] = field(default_factory=list)
    flag_columns: int = 0           # columns of true and false
    across: bool = False            # series lists rows, because an average column was found
    series: List[Series] = field(default_factory=list)
    lines: List[Line] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    gaps_elsewhere: bool = False    # some number column has gaps, whether averaged or not
    empty: bool = False             # a column without any number was set aside


@dataclass
class ScanResult:
    findings: List[Finding] = field(default_factory=list)
    files: List[FileReport] = field(default_factory=list)
    verdict: Verdict = Verdict.UNKNOWN
