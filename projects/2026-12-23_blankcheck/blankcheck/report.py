"""Write a result as text or as JSON. Both are plain ASCII whatever the input holds."""
from __future__ import annotations

import json
from typing import Any, Dict, List, Sequence

from . import __version__
from .model import FileReport, Finding, Line, Options, ScanResult, Series, Severity
from .numerals import MAX_SHOWN, show
from .rules import plural
from .verdict import exit_code

MAX_ROWS = 20
MAX_NOTES = 8


def visible(text: str) -> str:
    """Printable ASCII as it is, every other character as <U+XXXX>."""
    return "".join(c if " " <= c <= "~" else "<U+%04X>" % ord(c) for c in text)


def shown_findings(result: ScanResult, options: Options) -> List[Finding]:
    with_info = options.strict or options.include_info
    return [f for f in result.findings if with_info or f.severity is not Severity.INFO]


def by_severity(result: ScanResult) -> Dict[str, int]:
    return {s.value: sum(f.severity is s for f in result.findings) for s in Severity}


# ------------------------------------------------------------------ text

def text(result: ScanResult, options: Options) -> str:
    shown = shown_findings(result, options)
    out: List[str] = []
    for f, after in zip(shown, [*shown[1:], None]):
        out += _finding(f)
        if after is None or (f.rule_id, f.hint) != (after.rule_id, after.hint):
            out += ["    hint: " + f.hint, "    cite: " + f.citation]
    for r in result.files:
        if r.error is None:
            out += ["", *_file(r)]
    count, hidden = by_severity(result), len(result.findings) - len(shown)
    out += ["", "blankcheck: %s; files=%d findings=%d high=%d medium=%d info=%d%s" % (
        result.verdict.value, len(result.files), len(result.findings), count["HIGH"],
        count["MEDIUM"], count["INFO"],
        (" (%d INFO hidden; --include-info shows them)" % hidden if hidden else "")
        + (" (switched off: %s)" % ", ".join(sorted(set(options.disabled)))
           if options.disabled else ""))]
    return "\n".join(out).lstrip("\n") + "\n"


def _finding(f: Finding) -> List[str]:
    place = f.path + (":%d" % f.line if f.line else "") + (" [%s]" % f.subject if f.subject else "")
    return [visible("%s %s %s: %s" % (f.severity.value, f.rule_id, place, f.message))]


def _file(r: FileReport) -> List[str]:
    rows = plural(r.rows, "row")
    if r.summary_rows:
        rows += " and " + plural(r.summary_rows, "summary row")
    gaps = ("no gaps" + " in them" * r.empty if not r.series and not r.gaps_elsewhere else
            "no gaps in the averaged ones" if not r.series else
            "gaps in " + plural(len({s.line for s in r.series}), "row") if r.across else
            "gaps in %d of them" % len(r.series))
    columns = plural(len(r.number_columns), "number column")
    if r.flag_columns:
        columns += " and " + plural(r.flag_columns, "true/false column")
    out = ["%s: %s, %s, %s" % (r.path, rows, columns, gaps)]
    if r.series:
        out += _table(r.series[:MAX_ROWS])
        out += ["  %s: the gaps are exactly the rows with %s" % (s.name, s.follows)
                for s in r.series[:MAX_ROWS] if s.follows]
        if len(r.series) > MAX_ROWS:
            out.append("  and %d more; --json lists them all" % (len(r.series) - MAX_ROWS))
    out += ["  note: " + n for n in r.notes[:MAX_NOTES]]
    if len(r.notes) > MAX_NOTES:
        out.append("  and %s; --json lists them all"
                   % plural(len(r.notes) - MAX_NOTES, "more note"))
    return [visible(line) for line in out]


def _table(series: Sequence[Series]) -> List[str]:
    rows = [("", "numbers", "without a number", "mean, left out", "mean, as 0")]
    for s in series:
        codes = ["%d all-nines" % s.codes] if s.codes else []
        rows.append((visible(s.name), "%d of %d" % (s.numbers, s.cells),
                     visible(", ".join([s.gaps] * bool(s.gaps) + codes)),
                     *("-" if v is None else show(v, s.decimals) for v in (s.left_out, s.as_zero))))
    widths = [max(map(len, column)) for column in zip(*rows)]
    align = (str.ljust, str.rjust, str.ljust, str.rjust, str.rjust)
    return ["  " + "  ".join(a(cell, w) for a, cell, w in zip(align, row, widths)) for row in rows]


# ------------------------------------------------------------------ JSON

def as_json(result: ScanResult, options: Options) -> str:
    shown = shown_findings(result, options)
    document = {
        "tool": "blankcheck",
        "version": __version__,
        "source": ", ".join(r.path for r in result.files),
        "findings": [f.to_dict() for f in shown],
        "summary": {
            "verdict": result.verdict.value,
            "exit_code": exit_code(result),
            "total_findings": len(result.findings),
            "hidden_info": len(result.findings) - len(shown),
            "disabled": sorted(set(options.disabled)),
            "by_severity": by_severity(result),
            "files": [_file_json(r) for r in result.files],
        },
    }
    return json.dumps(document, indent=2, ensure_ascii=True) + "\n"


def _file_json(r: FileReport) -> Dict[str, Any]:
    return {"path": r.path, "verdict": r.verdict.value, "error": r.error, "rows": r.rows,
            "summary_rows": r.summary_rows, "columns": r.columns,
            "number_columns": r.number_columns, "series": [_series_json(s) for s in r.series],
            "averages": [a for ln in r.lines for a in _averages_json(ln)], "notes": r.notes}


def _series_json(s: Series) -> Dict[str, Any]:
    return {"name": s.name, "numbers": s.numbers, "cells": s.cells, "gaps": s.gaps,
            "codes": s.codes, "zeros": s.zeros,
            "mean_left_out": None if s.left_out is None else show(s.left_out, MAX_SHOWN),
            "mean_as_zero": None if s.as_zero is None else show(s.as_zero, MAX_SHOWN),
            "gaps_follow": s.follows}


def _averages_json(ln: Line) -> List[Dict[str, Any]]:
    return [{"axis": ln.axis, "label": ln.label, "stat": ln.stat, "scope": ln.scope, "of": e.name,
             "printed": e.text, "line": e.line, "judged": ln.judged,
             "fits": sorted({r.name for r in e.fits}),
             "readings": [{"name": r.name, "value": show(r.value * e.scale, MAX_SHOWN),
                           "used": r.used, "zeroed": list(r.zeroed)} for r in e.readings]}
            for e in ln.entries]
