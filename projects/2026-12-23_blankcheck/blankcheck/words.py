"""The word lists, and how a label is compared with them. All of it is this tool's own.

A word only suggests what a line is. The numbers decide (see place.py), or the user does.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Dict, Iterable, List, Optional, Sequence, Set

from . import numerals
from .model import Cell, Refused

MEANS = {"ave", "average", "averages", "avg", "geomean", "gmean", "mean", "means", "overall"}
TOTALS = {"subtotal", "subtotals", "sum", "sums", "total", "totals"}
MEDIANS = {"median", "medians"}
QUALIFIERS = {"all", "arithmetic", "grand", "macro", "micro", "of", "simple", "sub", "the",
              "unweighted", "weighted"}
COUNTS = {"count", "n", "nobs", "obs"}
OTHER_STATS = {"95 ci", "best", "ci", "ci95", "max", "maximum", "min", "minimum", "mode", "p50",
               "p90", "p95", "p99", "q1", "q3", "range", "rank", "sd", "se", "sem",
               "standard deviation", "standard error", "std", "std dev", "stddev", "stderr",
               "stdev", "var", "variance", "worst"}

# What a cell says when there is no number: one list, in three parts.
FAILED = {"abort", "aborted", "crash", "crashed", "did not converge", "did not finish", "diverged",
          "dnf", "err", "error", "fail", "failed", "failure", "killed", "memout", "mo", "oom",
          "out of memory", "segfault", "time out", "timed out", "timeout", "tle", "to"}
UNFINISHED = {"awaiting", "coming soon", "in progress", "incomplete", "not finished",
              "not started", "not yet", "ongoing", "pending", "queued", "running", "scheduled",
              "tba", "tbd", "to be added", "to be determined", "to do", "todo", "unfinished",
              "waiting", "wip"}
NOT_RUN = UNFINISHED | {"canceled", "cancelled", "missing", "no data", "not evaluated",
                        "not measured", "not run", "not tested", "skip", "skipped"}
UNCLEAR = {"#div/0!", "#n/a", "#name?", "#null!", "#num!", "#ref!", "#value!", "-", "--", "---",
           "-inf", "-infinity", ".", "..", "...", "?", "inf", "infinity", "missing", "n.a.", "n.d.",
           "n/a", "n/r", "na", "nan", "nd", "ne", "nil", "no data", "none", "nr", "null", "x",
           "\u00d7", "\u2010", "\u2011", "\u2012", "\u2013", "\u2014", "\u2015", "\u2026", "\u2212",
           "\u2205", "\u2715", "\u2717", "\u2718"}
CLEAR = (FAILED | NOT_RUN | {"not applicable", "not available", "not estimable", "not reported",
                             "not supported", "unsupported"}) - UNCLEAR     # say what happened
KNOWN_MARKS = CLEAR | UNCLEAR

P_VALUES = {"adjusted p", "adjusted p value", "p", "p adj", "p val", "p value", "p values", "pval",
            "pvalue", "q value"}        # nobody averages these
COUNT_NAMES = {"attempts", "count", "examples", "n", "n examples", "n obs", "n samples", "n total",
               "n trials", "nobs", "num", "num examples", "num samples", "num trials", "samples",
               "trials"}
RATE_WORDS = {"acc", "accuracy", "auc", "average", "avg", "f1", "fpr", "iou", "mean", "median",
              "pct", "percent", "percentage", "precision", "rate", "ratio", "recall", "score",
              "sensitivity", "share", "tpr"}
PER_SUPPORT = {"recall", "sensitivity", "tpr"}      # a true 0 is possible for the other rates
REASON_NAMES = ("status", "outcome", "reason", "failure", "error", "exit status")

LABEL_STATS = {"average": "mean", "median": "median", "total": "total", "count": "count",
               "data": "", "other": "other"}
MAX_QUOTED = 60
_FINAL_BRACKET = re.compile(r"\([^()]*\)\Z")
_DECIMAL = re.compile(r"[0-9]\.[0-9]")
_PERCENTILE = re.compile(r"[0-9]{1,2}(?:\.[0-9]+)?%\Z")
_COUNTING = re.compile(r"(?:#|(?:n|num\.?|no\.|number)(?= )|no of) ?(?:of )?(?:[a-z]+ )?"
                       r"(?:[a-z]+s)?\Z")
_ROWS = (r"(?: (?:[a-z]+ )?(?:benchmarks|cases|cells|classes|columns|datasets|items|languages|"
         r"numbers|problems|queries|results|rows|scores|sets|sites|subjects|tasks|tests|values))")
_STATED = re.compile(r"\bn ?= ?([0-9]{1,9})\b(?! ?(?:repeats|runs|samples|seeds|trials))"
                     r"|\((?:(?:of|over) )?([0-9]{1,9})%s?\)"
                     r"|\b(?:of|over) ([0-9]{1,9})%s?\Z" % (_ROWS, _ROWS))
_LOOK_ALIKES = str.maketrans(       # Cyrillic and Greek letters that look like Latin ones
    "\u0430\u0435\u043e\u0440\u0441\u0443\u0445\u0455\u0456\u0458\u03bf\u03bd", "aeopcyxsijov")


def tidy(text: str) -> str:
    """Lower case, without characters that nobody sees, such as a soft hyphen. Full-width letters,
    and letters of another script among Latin ones, are read as the Latin letters they look like.
    """
    if text.isascii():
        return text.lower()
    t = "".join(c for c in unicodedata.normalize("NFKC", text).lower()
                if unicodedata.category(c) != "Cf")
    return t.translate(_LOOK_ALIKES) if any("a" <= c <= "z" for c in t) else t


def norm(text: str) -> str:
    """Tidy, single spaces, with _ and - read as a space."""
    return " ".join(tidy(text).replace("_", " ").replace("-", " ").split())


def letters(text: str) -> str:
    """Tidy, with everything that is no letter or digit turned into one space."""
    return " ".join("".join(c if c.isalnum() else " " for c in tidy(text)).split())


def core(label: str) -> str:
    """Tidy, and without a final bracket: "Mean (d1)" and "mean" are the same label."""
    return _FINAL_BRACKET.sub("", tidy(label.strip())).rstrip()


def clip(text: str) -> str:
    """Short enough for a message; a cell may hold a whole error report."""
    return text if len(text) <= MAX_QUOTED else text[:MAX_QUOTED - 3] + "..."


def few(texts: Sequence[str], most: int = 3) -> str:
    """The first of them, and how many more there are."""
    more = len(texts) - most
    return ", ".join(texts[:most]) + (" and %d more" % more if more > 0 else "")


def split_words(text: str) -> List[str]:
    return letters(text).split(" ")


def parse_labels(specs: Iterable[str]) -> Dict[str, str]:
    """The --label options as a map from the name in lower case to what it is."""
    labels: Dict[str, str] = {}
    for spec in specs:
        name, _, stat = spec.rpartition("=")
        if not name.strip() or stat not in LABEL_STATS:
            raise Refused('--label "%s": write NAME=WHAT, where WHAT is one of %s'
                          % (spec, ", ".join(LABEL_STATS)))
        if labels.setdefault(tidy(name.strip()), LABEL_STATS[stat]) != LABEL_STATS[stat]:
            raise Refused('--label gives "%s" two meanings' % name.strip())
    return labels


def stat_of(label: str, whole: bool = False) -> str:
    """What a label suggests: mean, median, total, count, other, or nothing.

    A summary word anywhere in it is enough. whole: only if the label holds nothing else.
    """
    text = core(label)
    s, parts = letters(text), set(split_words(label))
    if s in OTHER_STATS or _PERCENTILE.match(text):
        return "other"
    if s in COUNTS or _COUNTING.match(text.replace("_", " ")):
        return "count"
    if whole and set(s.split(" ")) - MEANS - TOTALS - MEDIANS - QUALIFIERS:
        return ""
    return ("median" if parts & MEDIANS else "total" if parts & TOTALS else
            "mean" if parts & MEANS or is_all(label) else "")


def is_all(label: str) -> bool:
    """All, All tasks or Overall: the mean of the others, or their total."""
    parts = split_words(core(label))
    return parts[0] == "all" and len(parts) < 3 or parts == ["overall"]


def count_in(label: str) -> Optional[int]:
    """The count that a label states: 7 for "mean (n=7)" and "Avg of 7 tasks", none for BLEU-4."""
    m = _STATED.search(tidy(label.strip()).replace("_", " "))
    return int(next(filter(None, m.groups()))) if m else None


def says(text: str, phrases: Set[str]) -> bool:
    """Is this one of the phrases, or does it begin with one? [TBD], **TBD** and Running... too."""
    t = letters(numerals.bare(text))
    return t in phrases or any(len(p) > 2 and t.startswith(p + " ") for p in phrases)


def is_mark(text: str) -> bool:
    """Is this a usual way to say that there is no number?"""
    return text.lower() in KNOWN_MARKS or numerals.is_limit(text) or says(text, CLEAR)


def explains_itself(mark: str) -> bool:
    """Does the mark say in words what happened: a known one, or any word such as "withdrawn"?"""
    return says(mark, CLEAR) or (mark.lower() not in UNCLEAR and mark[:1] != "<" and any(
        len(w) > 3 and w.isalpha() for w in letters(mark).split()))


def is_usual(mark: str) -> bool:
    """One of the marks above, a name such as <blank>, or one that only looks like a mark."""
    return is_mark(mark) or mark[:1] == "<" or not mark.isascii()


def is_failed(c: Cell) -> bool:
    """Does the mark or the reason of this gap say that something went wrong?"""
    return c.kind == "gap" and (says(c.mark, FAILED) or says(c.reason, FAILED))


def is_open(c: Cell) -> bool:
    """Is this gap a result that is still to come?"""
    if c.kind != "gap":
        return False
    if c.state:
        return c.state == "not-yet"
    return says(c.mark, UNFINISHED) or says(c.reason, UNFINISHED)


def like_number(text: str) -> bool:
    """Does this seem to hold a number, in a form that is not read? True for ~12, [80.1], 12 ms,
    acc 80.1 and digits of any script.
    """
    first = next((c.isdigit() for c in text if c.isalnum()), False)
    return first or bool(_DECIMAL.search(text))
