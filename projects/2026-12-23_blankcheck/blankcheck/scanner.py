"""Check files: read each one, place its averages, run the rules."""
from __future__ import annotations

import os
from typing import Dict, List, Optional, Sequence, Set, Tuple

from . import codebook, layout, place, rules, tables
from .model import (Cell, FileReport, Finding, Line, Model, Options, Refused, ScanResult, Series,
                    Table)
from .readings import AS_ZERO, LEFT_OUT, study
from .verdict import OPEN, combine, verdict_of

ENCODINGS = ("utf-8", "utf-16", "cp1252", "latin-1")
_UNREAD = "BLK-000"
_NEVER_OFF = (_UNREAD, OPEN)


class _Asked:
    """What the options say about rows and columns; over all files, each has to do something."""

    def __init__(self, options: Options, book: Optional[codebook.Codebook]) -> None:
        self.labels, self.spans = layout.Labels(options.labels), place.Spans(options.averages)
        self.book = book
        self.needed = {place.split_claim(spec).column for spec in options.claims} | set(
            book.columns if book else ())

    def check_use(self) -> None:
        for option, given, met, changed in (
                ("--label", self.labels.stats, self.labels.met, self.labels.changed),
                ("--average", self.spans.specs, self.spans.met, self.spans.changed)):
            for name in given:
                if name not in met:
                    raise Refused('%s "%s": no row and no column has this name' % (option, name))
                if name not in changed:
                    raise Refused('%s "%s" changes nothing: it is read like that without the '
                                  "option; leave it out" % (option, name))


def scan(paths: Sequence[str], options: Options = Options(),
         book: Optional[codebook.Codebook] = None) -> ScanResult:
    """Check every file. Raises Refused if an option is wrong, before any file is read."""
    check_options(options, book is not None)
    result, asked = ScanResult(), _Asked(options, book)
    for path in map(os.fspath, paths):
        report, findings = _scan_file(path, options, asked)
        result.files.append(report)
        result.findings += findings
    if not any(r.error for r in result.files):      # a file that was not read might have had it
        asked.check_use()
    result.findings.sort(key=rules.severity_first)
    result.verdict = combine([r.verdict for r in result.files])
    return result


def check_options(options: Options, with_book: bool = False) -> None:
    unknown = [d for d in options.disabled if d not in rules.BY_ID]
    if unknown:
        raise Refused("unknown rule %s; --list-rules shows them all" % ", ".join(unknown))
    for rule_id in _NEVER_OFF:
        if rule_id in options.disabled:
            raise Refused("%s cannot be disabled" % rule_id)
    active = {r.id for r in rules.ALL_RULES} - {*_NEVER_OFF, *options.disabled}
    if not with_book:
        active.discard("BLK-011")
    if not options.strict:
        active.discard("BLK-010")
    if not active:
        raise Refused("no rule that could change the verdict is left on, so nothing would be "
                      "checked")
    for value, allowed, name in (
            (options.delimiter, ("", *tables.DELIMITERS), "delimiter"),
            (options.decimal, ("auto", "point", "comma"), "decimal"),
            (options.encoding, ("", *ENCODINGS), "encoding")):
        if value not in allowed:
            raise Refused('%s "%s": use one of %s'
                          % (name, value, ", ".join(filter(None, allowed))))
    for number, name in ((options.header_line, "header_line"), (options.max_bytes, "max_bytes")):
        if (type(number) is not int or number < 1) and (number, name) != (None, "header_line"):
            raise Refused("%s: a whole number above 0 is needed" % name)
    for texts, name in ((options.claims, "claims"), (options.where, "where"),
                        (options.labels, "labels"), (options.averages, "averages")):
        if isinstance(texts, str) or not all(isinstance(t, str) for t in texts):
            raise Refused("%s: a list of texts is needed" % name)
    layout.Labels(options.labels)
    place.Spans(options.averages)
    for spec in options.claims:
        place.split_claim(spec)
    for spec in options.where:
        layout.split_where(spec)


def _scan_file(path: str, options: Options, asked: _Asked) -> Tuple[FileReport, List[Finding]]:
    try:
        return scan_table(tables.load(path, options), options, asked)
    except Refused as e:
        error, hint = str(e), e.hint
    except Exception as e:                  # a fault of this tool must not pass for a clean file
        error = "internal error, nothing was checked: %s: %s" % (type(e).__name__, e)
        hint = "report this as a fault of the tool"
    return FileReport(path, error=error), [rules.finding(_UNREAD, error + ".", path, hint=hint)]


def scan_table(table: Table, options: Options, asked: _Asked) -> Tuple[FileReport, List[Finding]]:
    m = layout.read(table, asked.labels, options.where, asked.needed, asked.book,
                    asked.spans.averages())
    lines, questions = place.find(m, asked.spans)
    counts = place.add_claims(m, options.claims, lines)
    checker = rules.Checker(m, lines, questions, counts, asked.book, asked.needed)
    findings = [f for f in checker.run() if f.rule_id not in options.disabled]
    across = sorted((ln for ln in lines if ln.axis == "column" and ln.stat == "mean"),
                    key=lambda ln: -len(ln.items))
    for ln in across:
        checker.notes += _without_average(m, ln)
    checker.notes += _empty_averages(m) + _no_numbers(m, lines)
    report = FileReport(
        table.path, verdict_of(findings, options.strict), rows=len(m.data),
        summary_rows=sum(r.role in ("average", "open", "beside") or r.role == "aside" and r.ruled
                         for r in m.rows),
        columns=table.headers, number_columns=[table.headers[c] for c in m.columns
                                               if c not in m.empty or _is_covered(c, lines)],
        flag_columns=len(m.bools), across=bool(across), series=_series(m, across, checker),
        lines=lines, notes=m.table.notes + checker.notes,
        gaps_elsewhere=any(r.cells[c].kind == "gap" for r in m.data for c in m.numbers),
        empty=bool(m.empty))
    if report.series and not lines and not questions:
        report.notes.append("there is no average here to test; --claim COLUMN=NUMBER tests a "
                            "published one")
    return report, findings


def _is_covered(c: int, lines: Sequence[Line]) -> bool:
    return any(c in ln.covers for ln in lines if ln.axis == "column")


# ------------------------------------------------------------------ notes

def _no_numbers(m: Model, lines: Sequence[Line]) -> List[str]:
    idle = [c for c in m.empty if not _is_covered(c, lines)]
    marks = {r.cells[c].mark for r in m.data for c in idle if r.cells[c].text}
    return ["no row has a number in %s%s; no average that was placed counts it" % (
        rules.few([m.table.headers[c] for c in idle], 5),
        " (%s)" % rules.few([rules.quoted(t) for t in sorted(marks)]) if marks else "")
        ] if idle else []


def _empty_averages(m: Model) -> List[str]:
    """Average rows without a number for a column that has gaps: there is nothing to test."""
    gaps = [c for c in m.plain if any(r.cells[c].kind == "gap" for r in m.data)]
    found = [("%s in line %d" % (rules.words.clip(r.label), r.line), empty) for r in m.rows
             if r.role in ("average", "open")
             for empty in [[m.table.headers[c] for c in gaps if r.cells[c].kind == "gap"]] if empty]
    if not found:
        return []
    more = len(found) - 1
    return ["%s holds no number for %s%s, so there is no average to test there" % (
        found[0][0], rules.few(found[0][1]),
        " (and %s like it)" % rules.plural(more, "more line") if more else "")]


def _without_average(m: Model, across: Line) -> List[str]:
    """Rows with gaps in which the average column is empty: there is nothing to test."""
    names = [layout.row_name(m, r) for r in m.data if r.cells[across.index].kind == "gap"
             and any(r.cells[c].kind == "gap" for c in across.covers)]
    return ["%s is empty for %s, so there is no average to test there"
            % (across.label, rules.few(names))] if names else []


# ------------------------------------------------------------------ the small table of gaps

def _series(m: Model, across: Sequence[Line], checker: rules.Checker) -> List[Series]:
    """Every column with gaps, or every row with gaps under the average columns."""
    found: List[Series] = []
    told: List[Set[int]] = []
    for ln in across:                       # the widest first
        if any(set(ln.covers) <= columns for columns in told):
            continue
        for r in m.data:
            cells = [r.cells[c] for c in ln.covers]
            if _has_gaps(cells):
                name = layout.row_name(m, r)
                found.append(_one_series("%s, %s" % (name, rules.words.clip(ln.label)) if told
                                         else name, cells, "", r.line))
        told.append(set(ln.covers))
    if across:
        return found
    # Averages of groups, and totals along the rows: a mean of the whole column is none of them.
    rows = [(e.at, len(ln.items) < len(m.data)) for ln in checker.lines if ln.axis == "row"
            for e in ln.entries]
    grouped = {c for c, part in rows if part} - {c for c, part in rows if not part}
    unlike = any(ln.axis == "column" for ln in checker.lines)
    for c in m.numbers + m.bools:
        cells = [place.as_number(r.cells[c]) for r in m.data]
        if _has_gaps(cells) and c not in m.empty:
            s = _one_series(m.table.headers[c], cells, checker.follows(c), 0)
            if unlike or c in grouped:
                s.left_out = s.as_zero = None
            found.append(s)
    return found


def _has_gaps(cells: Sequence[Cell]) -> bool:
    return any(c.kind == "gap" or c.code for c in cells)


def _one_series(name: str, cells: Sequence[Cell], follows: str, line: int) -> Series:
    covered = study(cells, [True] * len(cells), "mean")
    value: Dict[str, object] = {r.name: r.value for r in covered.readings}
    small = max(-covered.lowest, covered.highest) <= 1
    return Series(name, covered.count, len(cells), rules.gaps_text(cells),
                  sum(c.code for c in cells),
                  sum(c.kind == "number" and not c.number.digits for c in cells),
                  value.get(LEFT_OUT), value.get(AS_ZERO),
                  3 if small else min(4, covered.finest + 1), follows, line)
