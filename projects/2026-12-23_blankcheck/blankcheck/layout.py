"""What the cells, rows and columns hold, as far as the file itself says it. Nothing here decides
which line is an average of which cells: that is place.py.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence, Set, Tuple

from . import codebook, numerals, words
from .model import Cell, Model, Refused, Row, Strip, Table, Unread
from .tables import BLANK, LIMIT, LIST, NO_CELL, NULL, OBJECT

_NAME_WITH_NUMBER = re.compile(r"[0-9]+[A-Za-z]\Z")             # 14b: a name, not a number
_WITH_UNIT = re.compile(r"[+-]?[0-9]+(?:\.[0-9]+)?[ ]?[^\W0-9_]{1,10}\Z")
_DATE = re.compile(r"[0-9]{1,4}[-/.][0-9]{1,2}[-/.][0-9]{1,4}(?:[T ][0-9:.+Z-]*)?\Z")
_DIGITS = re.compile(r"[0-9]+(?:[.,][0-9]+)?")
SUMS = ("mean", "median", "total")
MAX_LABEL = 30              # a column with mostly longer texts holds sentences, not labels


class Labels:
    """The --label options, and whether each of them met a line and changed what it is."""

    def __init__(self, specs: Sequence[str] = ()) -> None:
        self.stats = words.parse_labels(specs)
        self.met: Set[str] = set()
        self.changed: Set[str] = set()

    def rule(self, s: Strip) -> bool:
        """Does an option speak of this line? The caller compares what it was before."""
        key = next((k for k in s.names if k in self.stats), None)
        if key is None:
            return False
        self.met.add(key)
        before = s.stat, s.role
        s.stat, s.ruled = self.stats[key], True
        s.role = "aside" if s.stat == "other" else "beside" if s.stat == "count" else (
            "open" if s.stat else "data")
        if (s.stat, s.role) != before:
            self.changed.add(key)
        return True


def read(table: Table, labels: Labels, where: Sequence[str], needed: Set[Optional[str]],
         book: Optional[codebook.Codebook], averages: Set[str]) -> Model:
    """needed: columns that a claim or the codebook names; averages: names given with --average."""
    rows = [r for r in table.rows if r.cells]
    if where:
        rows = _filter(table, rows, where)
    m = Model(table, _row_strips(table, rows, labels))
    averages = averages | {k for k, v in labels.stats.items() if v in SUMS}
    if any(words.stat_of(h) in SUMS or averages & set(names_of(h)) for h in table.headers):
        needed = needed | {None}        # beside an average, a single number makes a column count
    for c in range(len(table.headers)):
        _sort_column(m, c, labels, needed, averages)
    _set_aside(m, labels)
    m.empty = [c for c in m.columns if not any(r.cells[c].kind == "number" for r in m.data)]
    if not (m.unread or m.bools or any(r.cells[c].kind == "number" for r in m.rows
                                       for c in m.columns)):
        raise Refused("no column of numbers was found")
    if not m.data:
        raise Refused("there are no data rows, only summary rows; if a label means something else "
                      "here, pass --label NAME=data")
    _find_reasons(m)
    if book:
        codebook.apply(book, m)
    _find_codes(m)
    return m


def names_of(*texts: str) -> Tuple[str, ...]:
    """The forms in which an option may name a line, for example with or without "(n=7)"."""
    return tuple(dict.fromkeys(form for t in texts for form in (words.tidy(t), words.core(t)) if t))


def row_name(m: Model, r: Strip) -> str:
    return next((words.clip(r.cells[c].text) for c in m.texts if c != m.reason and r.cells[c].text),
                "line %d" % r.line)


# ------------------------------------------------------------------ options that name columns

def split_where(spec: str) -> Tuple[str, str]:
    name, sep, text = spec.partition("=")
    if not sep or not name:
        raise Refused('--where "%s": write COLUMN=TEXT' % spec)
    return name, text.strip()


def column_named(table: Table, name: str, option: str) -> int:
    if table.headers.count(name) != 1:
        more = len(table.headers) - 10
        raise Refused('%s: %s column is named "%s"; the names are %s%s'
                      % (option, "more than one" if name in table.headers else "no", name,
                         ", ".join(map(words.clip, table.headers[:10])),
                         " and %d more" % more if more > 0 else ""),
                      "write the name exactly as in the file")
    return table.headers.index(name)


def _filter(table: Table, rows: Sequence[Row], where: Sequence[str]) -> List[Row]:
    wanted = [(column_named(table, name, "--where"), text)
              for name, text in map(split_where, where)]
    kept = [r for r in rows if all(r.cells[c].text == text for c, text in wanted)]
    if not kept:
        raise Refused("no row satisfies --where")
    table.notes.append("%d of %d rows are kept by --where" % (len(kept), len(rows)))
    return kept


# ------------------------------------------------------------------ rows

def _row_strips(table: Table, rows: Sequence[Row], labels: Labels) -> List[Strip]:
    """Every row with what its label suggests. A row that repeats the text above it in the same
    column belongs to a group of that name, so another label in it counts first.
    """
    texts: Dict[int, List[str]] = {}
    for r in rows:
        for c, x in enumerate(r.cells):
            if x.kind == "text":
                texts.setdefault(c, []).append(x.text)
    prose = {c for c, found in texts.items()
             if 2 * sum(len(t) > MAX_LABEL for t in found) > len(found)}
    known: Dict[Tuple[str, bool], str] = {}
    out, at = [], []
    for i, r in enumerate(rows):
        above = rows[i - 1].cells if i else None
        said = []
        for c in texts:
            x = r.cells[c]
            if x.kind == "text":
                key = x.text, c in prose and (len(x.text) > MAX_LABEL or "?" in x.text)
                if key not in known:
                    known[key] = words.stat_of(*key)
                if known[key]:
                    said.append((words.is_all(x.text), bool(above) and above[c].text == x.text, c,
                                 known[key]))
        # "all" may head a group, so there another label says what the line is.
        said = [x for x in said if x[-1] not in ("other", "count") and not (x[0] and len(said) > 1)]
        _, _, c, stat = min(said, default=(False, False, 0, ""))
        first = r.cells[0]
        s = Strip("row", i, r.line, r.cells[c].text, r.cells,
                  names_of(*(x.text for j, x in enumerate(r.cells) if x.kind == "text" or not j),
                           "line %d" % r.line), stat, "open" if stat else "data",
                  group=first.text if first.kind == "text" else "")
        if labels.rule(s):
            s.label = next(x.text for x in [*r.cells, Cell("line %d" % r.line, "text")]
                           if set(names_of(x.text)) & set(labels.stats))
            c = next((j for j, x in enumerate(r.cells) if x.text == s.label), 0)
        out.append(s)
        at.append(c if s.is_candidate else -1)
    # SD, n, max and the like describe an average only where they stand next to one.
    for order in (range(1, len(out)), range(len(out) - 2, -1, -1)):
        for i in order:
            c = at[i - order.step]
            if c < 0 or at[i] >= 0 or out[i].ruled:
                continue
            text = out[i].cells[c].text
            stat = words.stat_of(text)
            if words.norm(text) == "accuracy":      # the overall row of a classification report
                stat = "other"
            if stat in ("other", "count"):
                out[i].stat, out[i].role, out[i].label, at[i] = stat, "beside", text, c
    return out


def _set_aside(m: Model, labels: Labels) -> None:
    """A row without any number, and with something else than marks in its cells, is a line of
    another kind: W-T-L with 2-0-0, Size with 7B, Venue with names. If an average counts it all
    the same, its numbers will not fit without it.
    """
    averages = [c for c, s in m.columns.items() if s.role == "open"]    # 22-81 is no lost average
    first = True
    for r in m.rows:
        cells = [r.cells[c] for c in m.columns]
        said = [x.text for x in cells if x.kind == "odd" or x.kind == "gap" and x.text
                and not words.is_mark(x.text)]
        other = (r.role == "data" and len(m.columns) > 1 and said
                 and not any(x.kind == "number" for x in cells)
                 and not any(r.cells[c].kind == "odd" and len(_DIGITS.findall(r.cells[c].text)) < 2
                             for c in averages)
                 and (any(map(words.like_number, said)) or len(set(said)) > 1
                      or first and len(said) == len(cells)))
        first = False
        if other and r.ruled:
            labels.changed |= labels.met & set(r.names)
        elif other:
            r.role = "aside"
            m.table.notes.append('line %d (%s) holds no numbers but text such as "%s"; it is left '
                                 "aside" % (r.line, row_name(m, r), words.clip(said[0])))


# ------------------------------------------------------------------ columns

def _sort_column(m: Model, i: int, labels: Labels, needed: Set[Optional[str]],
                 averages: Set[str]) -> None:
    name = m.table.headers[i]
    column = Strip("column", i, 0, name, [r.cells[i] for r in m.rows],
                   names_of(name, "column %d" % (i + 1)), words.stat_of(name))
    column.role = {"": "data", "other": "beside", "count": "beside"}.get(column.stat, "open")
    cells = [(r, r.cells[i]) for r in m.rows if r.role != "aside"]
    kinds: Dict[str, List[Tuple[Strip, Cell]]] = {}
    for r, x in cells:
        kinds.setdefault(_kind(x, m.table.records), []).append((r, x))
    numbers, flags = len(kinds.get("number", ())), len(kinds.get("bool", ()))
    odd, other = kinds.get("odd", []), kinds.get("text", [])
    printed = any(r.is_candidate for r, _ in kinds.get("number", ()))
    wanted = printed or name in needed or None in needed
    only_gaps = not (numbers or flags or odd or other)
    is_label = any(r.role in ("open", "beside") and x.text == r.label for r, x in other + odd)
    if only_gaps:
        is_column = i > 0 and words.norm(name) not in words.REASON_NAMES
    else:
        is_column = numbers > 0 and not (is_label and name not in needed) and (numbers > flags + len(odd) + len(other) or wanted)
    if is_column and odd and name not in needed and not printed and not flags and all(
            _NAME_WITH_NUMBER.match(x.text) for _, x in odd) and not any(
            x.number.decimals for _, x in kinds["number"]):
        m.table.notes.append('column %s holds whole numbers and text such as "%s"; it is read as '
                             "labels" % (name, words.clip(odd[0][1].text)))
        is_column = False
        odd, numbers = [], 0
    changed = set(labels.changed)
    ruled = labels.rule(column)
    if is_column:
        m.columns[i] = column
    elif flags and not numbers and flags > len(odd) + len(other):
        m.bools.append(i)
    elif column.role == "open" or averages & set(column.names):
        m.columns[i] = column           # an average in another form: nobody may pass it over
    else:
        m.texts.append(i)
        found = None if is_label else _hidden_numbers(m, i, numbers, [*odd, *other])
        if found and column.role != "aside":
            m.unread[i] = found
        elif ruled and not found:
            labels.changed = changed    # plain text stays what it is
        return
    for x in column.cells:
        kind = _kind(x, m.table.records)
        if kind == "bool" and i in m.bools:
            continue
        if kind in ("odd", "bool"):
            x.kind = "odd"
        elif x.kind == "text":
            x.kind, x.mark = "gap", LIMIT if numerals.is_limit(x.text) else x.text


def _kind(x: Cell, records: bool) -> str:
    """number, gap, bool, text, or odd: a number in a form that is not read."""
    if x.kind != "text":
        return x.kind
    if words.is_mark(x.text):
        return "gap"
    return "odd" if words.like_number(x.text) or records and x.text in (LIST, OBJECT) else "text"


def _hidden_numbers(m: Model, i: int, numbers: int, cells: Sequence[Tuple[Strip, Cell]]
                    ) -> Optional[Unread]:
    """Why a column of text seems to hold numbers all the same."""
    records = m.table.records
    filled = [(r.line, x.text) for r, x in cells if not r.is_candidate]
    comma = not records and not m.table.comma
    hidden = [(line, t) for line, t in filled if numerals.parse(t, comma) is not None]
    if hidden and 2 * (numbers + len(hidden)) > numbers + len(filled):
        if numbers or any(numerals.parse(t, comma).decimals or "%" in t for _, t in hidden):
            return Unread("its numbers are text in quotes" if records else "its numbers have a "
                          "decimal comma; pass --decimal comma" if comma else
                          "its cells are not written as numbers", hidden)
        return Unread("it holds whole numbers in quotes", hidden, results=False)
    if numbers:
        repeated = 2 * len({t for _, t in filled}) <= len(filled)
        return Unread("only %d of its cells %s" % (
            numbers, "is a number" if numbers == 1 else "are numbers"), filled, results=repeated)
    if filled and all(_WITH_UNIT.match(t) for _, t in filled):
        return Unread("its cells are numbers with something behind them", filled, results=False)
    if filled and all(words.like_number(t) and not _DATE.match(t) for _, t in filled):
        return Unread("its cells hold numbers, but are not written as one", filled, results=False)
    return None


# ------------------------------------------------------------------ reasons, and codes such as -999

def _find_reasons(m: Model) -> None:
    """A status column explains the gaps of a column if its words separate them from the numbers."""
    by_name = {words.norm(m.table.headers[c]): c for c in reversed(m.texts)}
    m.reason = next((by_name[name] for name in words.REASON_NAMES if name in by_name), None)
    if m.reason is None:
        return
    for k in m.numbers + m.bools:
        pairs = [(r.cells[k], r.cells[m.reason].text) for r in m.data]
        on_gaps = {text for c, text in pairs if c.kind == "gap" and text}
        on_values = {text for c, text in pairs if c.kind != "gap"}
        for c, text in pairs:
            if c.kind != "gap" or on_gaps - on_values:
                c.reason = text


def _find_codes(m: Model) -> None:
    """Mark all-nines numbers that lie outside the range of all other numbers of their column."""
    for i in m.numbers:
        cells = [r.cells[i] for r in m.data if r.cells[i].kind == "number"]
        nines = [c for c in cells if _all_nines(c) and c.state != "measured"]
        rest = [c.number.value for c in cells if not _all_nines(c)] if nines else []
        if len(rest) < 3:
            continue
        largest, none_negative = max(map(abs, rest)), min(rest) >= 0
        for c in nines:
            v = c.number.value
            c.code = (v < 0 and none_negative) or (abs(v) >= 999 and abs(v) >= 10 * largest)


def _all_nines(c: Cell) -> bool:
    if c.number.percent or c.number.digits % 9:
        return False
    v = c.number.value
    digits = str(abs(v.numerator))
    return v.denominator == 1 and len(digits) >= 2 and not digits.strip("9")


def only_label(r: Strip) -> bool:
    """Is a single cell filled? Such a row may be a heading."""
    return sum(c.mark not in (BLANK, NO_CELL, NULL) for c in r.cells) == 1
