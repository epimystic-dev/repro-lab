"""An optional file that says what each mark means. An unknown word in it is an error."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List

from . import numerals
from .model import Model, Refused
from .tables import decode, is_one, parse_json, read_bytes
from .words import clip

MEANINGS = ("does-not-apply", "not-yet", "not-measured", "measured", "counts-as-zero", "ended",
            "unknown")
FIELDS = ("blankcheck", "marks", "reasons", "columns", "series")
MAX_BYTES = 1_000_000


@dataclass(frozen=True)
class Codebook:
    marks: Dict[str, str]
    reasons: Dict[str, str]
    columns: Dict[str, Dict[str, str]]
    series: List[str]


def load(path: str) -> Codebook:
    book = parse_json(decode(read_bytes(path, MAX_BYTES)))
    if not isinstance(book, dict) or not is_one(book.get("blankcheck")):
        raise Refused('a codebook is a JSON object with "blankcheck": 1')
    for name in book:
        if name not in FIELDS:
            raise Refused('unknown field "%s"; the fields are %s' % (name, ", ".join(FIELDS)))
    columns = book.get("columns", {})
    if not isinstance(columns, dict):
        raise Refused("columns must be an object")
    series = book.get("series", [])
    if not isinstance(series, list) or not all(type(s) is str for s in series):
        raise Refused("series must be a list of column names")
    result = Codebook(_meanings(book.get("marks", {}), "marks"),
                      _meanings(book.get("reasons", {}), "reasons"),
                      {name: _meanings(marks, 'columns, "%s"' % name)
                       for name, marks in columns.items()}, series)
    if not (result.marks or result.reasons or any(result.columns.values())):
        raise Refused("no mark is declared")
    return result


def _meanings(value: Any, where: str) -> Dict[str, str]:
    if not isinstance(value, dict):
        raise Refused("%s must be an object" % where)
    for text, meaning in value.items():
        if not text.strip():
            raise Refused('%s: a mark without a text; an empty cell is written "<blank>"' % where)
        if type(meaning) is not str or meaning not in MEANINGS:
            raise Refused('%s: "%s" is given the meaning "%s", which is not one of %s'
                          % (where, text, meaning, ", ".join(MEANINGS)))
        if meaning == "measured" and (where == "reasons" or not _is_number(text)):
            raise Refused('%s: only a number can be "measured", and "%s" is none' % (where, text))
    return value


def _is_number(text: str) -> bool:
    return numerals.parse(text) is not None or numerals.parse(text, True) is not None


def apply(book: Codebook, m: Model) -> None:
    """Give every gap its meaning, and turn numbers that are declared marks into gaps."""
    for name in [*book.columns, *book.series]:
        if name not in m.table.headers:
            raise Refused('the codebook names the column "%s", which this table does not have'
                          % name)
    if book.reasons and m.reason is None:
        m.table.notes.append("the codebook explains reasons, but no column of this table gives any")
    seen = {text for r in m.data for c in m.numbers + m.bools
            for text in (r.cells[c].mark, r.cells[c].reason, r.cells[c].text)}
    unmet = [text for group in (book.marks, book.reasons, *book.columns.values())
             for text in group if text not in seen]
    if unmet:
        m.table.notes.append("the codebook explains %s%s, which this table does not hold" % (
            '"%s"' % clip(unmet[0]), " and %d more" % (len(unmet) - 1) if len(unmet) > 1 else ""))
    for name in book.columns:
        if m.table.headers.index(name) not in m.numbers + m.bools:
            m.table.notes.append("the codebook explains marks of the column %s, which is not read "
                                 "as numbers" % name)
    for c in m.numbers + m.bools:
        own = book.columns.get(m.table.headers[c], {})
        for r in m.rows:
            x = r.cells[c]
            if x.kind == "gap":
                x.state = (own.get(x.mark) or book.reasons.get(x.reason)
                           or book.marks.get(x.mark, ""))
            elif x.kind == "number" and not r.is_candidate and not m.columns[c].is_candidate:
                x.state = own.get(x.text) or book.marks.get(x.text, "")
                if x.state not in ("", "measured"):
                    x.kind, x.mark, x.reason = "gap", x.text, ""
