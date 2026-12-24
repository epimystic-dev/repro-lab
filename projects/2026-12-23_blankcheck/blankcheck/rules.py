"""The rules. Each one states facts that can be recomputed from the file alone."""
from __future__ import annotations

from collections import Counter
from fractions import Fraction
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from . import readings, words
from .codebook import Codebook
from .layout import only_label, row_name
from .model import Cell, Entry, Finding, Line, Model, Open, Reading, Rule, Severity, Strip
from .numerals import aligned, show, stated_count
from .readings import (AS_ZERO, CODEBOOK, COMPLETE, LEFT_OUT, MAX_KINDS, NO_ZEROS, SOME_ZERO, STATS,
                       WITH_CODES, kind_of)
from .place import Counts, as_number, is_pooled, is_total
from .tables import BLANK, LIMIT, NO_CELL, NO_KEY, NULL
from .words import few, is_failed, is_open

MAX_ALL_PAIRS = 100         # with more averages on a line, BLK-006 compares only some pairs,
MAX_PAIR_CELLS = 50_000_000     # and with more cells than this under all pairs
MAX_EACH = 5                # findings of one rule for one line of averages
SHOWN = 3                   # examples in a message
_MARK_NAMES = {BLANK: "blank", NULL: "null", NO_KEY: "without the key", NO_CELL: "cut short",
               LIMIT: "given only as a limit"}
_FORMULA = "OpenDocument 1.3 part 4, sections 4.7 and 6.3.7"
_STATUS = "SDMX code list for observation status 2.3, "

ALL_RULES = (
    Rule("BLK-000", Severity.HIGH, "input not read",
         "The file was refused, or an average or a claim needs a number that could not be read.",
         "RFC 4180 section 2; RFC 8259 sections 4, 6 and 8.1",
         "fix the input; nothing that was not read is counted as fine"),
    Rule("BLK-001", Severity.HIGH, "empty cells counted as zero",
         "The printed average is only reached by counting cells without a number as 0.",
         _FORMULA, "if these cells should score 0, write 0 in them; if not, leave them out"),
    Rule("BLK-002", Severity.HIGH, "printed zeros left out",
         "The printed average is only reached by leaving out zeros that the table shows.",
         _FORMULA, "count the zeros, or print a mark instead of 0 where there was no result"),
    Rule("BLK-003", Severity.MEDIUM, "average over fewer cells than shown",
         "The average leaves gaps out and no count says so, or it uses only complete rows.",
         "STROBE items 12(c) and 14(b); CONSORT item 26 (numbers analysed)",
         "state the count, for example 'mean (n=7)', or in a row or column n"),
    Rule("BLK-004", Severity.MEDIUM, "no single reading explains the number",
         "Gaps or zeros are involved, and no reading of them, or more than one unusual reading, "
         "gives the printed number.",
         "consistency",
         "say how the number was made: weights, other data, or a different set of rows"),
    Rule("BLK-005", Severity.MEDIUM, "count of rows given as count of numbers",
         "A stated count equals the number of rows, but fewer of them hold a number.",
         "CONSORT item 26 (numbers analysed)", "give the number of cells that hold a number"),
    Rule("BLK-006", Severity.MEDIUM, "order changes on the shared cells",
         "One average is larger than another, but smaller on the cells that both of them have.",
         "Himmi et al., Handling Missing Scores in Benchmarks (Findings of EMNLP)",
         "compare averages over the same cells, or print the shared average as well"),
    Rule("BLK-007", Severity.MEDIUM, "average over unfinished cells",
         "A printed average covers cells marked as running, pending or not yet there.",
         _STATUS + "code P",
         "wait for the missing results, or label the number as provisional"),
    Rule("BLK-008", Severity.MEDIUM, "a number that may stand for \"no number\"",
         "A code of nines, a rate over nothing, a 0 in a row that was not run, or a 0 far from all "
         "other numbers of a column with gaps.",
         _STATUS + "codes O, M and L",
         "leave the cell empty or use a mark, and say what the mark means"),
    Rule("BLK-009", Severity.MEDIUM, "several unexplained marks",
         "The gaps of one column are written in different ways and nothing says what each means.",
         _STATUS + "codes O, M and L",
         "use one mark, or declare each one in a codebook (--codebook)"),
    Rule("BLK-010", Severity.INFO, "a zero that is a balance",
         "A printed mean or total of 0 is made of gains and losses that cancel out.",
         "consistency", "print the gains and the losses beside the net number"),
    Rule("BLK-011", Severity.HIGH, "table and codebook disagree",
         "A mark is not declared, an average ignores a declared 0, or a series that has ended goes "
         "on or never began.",
         "the codebook given with --codebook", "correct the table or the codebook"),
    Rule("BLK-012", Severity.MEDIUM, "the numbers do not settle it",
         "Nothing shows which cells an average covers, or what it did with their gaps. The verdict "
         "is unknown until the table or an option says it.",
         "consistency", "say which cells the average covers with --average"),
)
BY_ID = {r.id: r for r in ALL_RULES}
_RANK = {Severity.HIGH: 0, Severity.MEDIUM: 1, Severity.INFO: 2}


def severity_first(f: Finding) -> Tuple[int, str]:
    return _RANK[f.severity], f.rule_id


def finding(rule_id: str, message: str, path: str, subject: str = "", line: int = 0,
            hint: str = "") -> Finding:
    """hint: more exact than that of the rule."""
    r = BY_ID[rule_id]
    return Finding(r.id, r.severity, message, subject, line, path, hint or r.hint,
                   "what this tool can read" if hint and rule_id == "BLK-000" else r.citation)


# ------------------------------------------------------------------ wording

def plural(n: int, one: str, many: str = "") -> str:
    return "%d %s" % (n, one if n == 1 else many or one + "s")


def quoted(mark: str) -> str:
    return _MARK_NAMES.get(mark, '"%s"' % words.clip(mark))


def gaps_text(cells: Iterable[Cell]) -> str:
    """3 blank, 1 "NA": what the gaps among these cells say, the commonest first."""
    counts = Counter((c.reason, c.mark) for c in cells if c.kind == "gap")
    return ", ".join(
        "%d %s" % (n, "%s (%s)" % (quoted(reason), quoted(mark)) if reason else quoted(mark))
        for (reason, mark), n in sorted(counts.items(), key=lambda item: (-item[1], item[0])))


# ------------------------------------------------------------------ the checks

class Checker:
    """needed: the columns that a claim or the codebook names."""

    def __init__(self, m: Model, lines: Sequence[Line], asked: Sequence[Open], counts: Counts,
                 book: Optional[Codebook], needed: Iterable[str] = ()) -> None:
        self.m, self.lines, self.asked, self.counts, self.book = m, lines, asked, counts, book
        self.needed = set(needed)
        self.out: List[Finding] = []
        self.notes: List[str] = []
        self.judged_counts: Set[Tuple[int, int]] = set()    # column and count
        self.counted: Set[int] = set()              # cells under an average with its count
        self.unclear: Dict[Tuple[str, int], List[Tuple[Line, Entry]]] = {}
        self._followed: Dict[int, str] = {}
        self._alike: Dict[Tuple[str, int, str, str], List[Tuple[Line, Entry, str]]] = {}
        self._given: Dict[Tuple[str, int], bool] = {}

    def run(self) -> List[Finding]:
        self._unread()
        self._over: Dict[int, List[Tuple[Line, Entry]]] = {}
        for ln in self.lines:
            for e in ln.entries if ln.axis != "column" else ():
                self._over.setdefault(e.at, []).append((ln, e))
        for ln in self.lines:
            self._line(ln)
        self._tell_alike()
        self._undecided()
        self._claimed_counts()
        self._columns()
        if self.book:
            self._against_book(self.book)
        # A finding about a whole line of averages comes after those about its parts.
        self.out.sort(key=lambda f: (severity_first(f), f.line or float("inf"),
                                     " / " not in f.subject, f.subject))
        return self.out

    def _add(self, rule_id: str, message: str, subject: str, line: int = 0, hint: str = "") -> None:
        self.out.append(finding(rule_id, message, self.m.table.path, subject, line, hint))

    # -------------------------------------------------------------- what was not read or placed

    def _unread(self) -> None:
        """A cell that is no number is a finding where a tested average, a claim or the codebook
        needs it, and a question where nothing shows that the column is no result. Elsewhere a
        note is enough.
        """
        m, heads = self.m, self.m.table.headers
        in_the_way = {c for o in self.asked for c in o.unread}
        for ln in self.lines:
            bad = [e for e in ln.entries if any(c.kind == "odd" for c in e.cells)]
            for e in bad:
                in_the_way |= {e.at} if ln.axis != "column" else {
                    c for c, x in zip(ln.covers, e.cells) if x.kind == "odd"}
            lost = set(map(id, bad))
            ln.entries = [e for e in ln.entries if id(e) not in lost]
            if ln.axis != "claim":
                self._printed(ln)
        asked = [o for o in self.asked if not o.unread]
        for o in asked[:MAX_EACH]:
            self._question(o)
        if len(asked) > MAX_EACH:
            rest = asked[MAX_EACH:]
            self._add("BLK-012", "nothing shows what these cover either: %s." % ", ".join(
                words.clip(o.label) for o in rest), rest[0].label, rest[0].lines[0],
                'each needs --average "NAME=FIRST..LAST", --label "NAME=data" or '
                '--label "NAME=other"')
        for c in m.numbers:
            cells = [(r.line, r.cells[c].text) for r in m.data if r.cells[c].kind == "odd"]
            if cells and m.columns[c].role in ("data", "beside"):
                self._unread_column(c, plural(
                    len(cells), "cell can be read neither as a number nor as a mark",
                    "cells can be read neither as a number nor as a mark"), cells, True,
                    c in in_the_way or heads[c] in self.needed)
        for c, u in m.unread.items():
            sums = {r.stat for r in m.rows if r.role in ("average", "open")
                    and r.cells[c].text and r.cells[c].text != r.label
                    and (r.cells[c].kind == "number" or words.like_number(r.cells[c].text))}
            self._unread_column(c, u.why, u.cells, u.results, bool(sums - {"total"})
                                or heads[c] in self.needed,
                                "; its total was not tested" if sums else "")

    def _unread_column(self, c: int, why: str, cells: Sequence[Tuple[int, str]], results: bool,
                       needed: bool, end: str = "") -> None:
        name = self.m.table.headers[c]
        text = "column %s was not checked: %s (%s)" % (
            name, why, few(["%s in line %d" % (quoted(t), n) for n, t in cells]))
        placed = any(ln.axis != "claim" for ln in self.lines)
        others = any(r.cells[k].kind == "number" and (r.cells[k].number.decimals
                                                      or r.cells[k].number.percent)
                     for k in self.m.numbers if k != c for r in self.m.data)
        if needed:
            self._add("BLK-000", text + ".", name, cells[0][0])
        elif results and not placed and not (others and c in self.m.unread):
            self._add("BLK-012", text + ".", name, cells[0][0], "write these cells as numbers or "
                      'as marks; --label "%s=other" leaves the column aside' % name)
        else:
            self.notes.append(text + (end or "; no average here depends on it"))

    def _printed(self, ln: Line) -> None:
        """Printed averages that were not read, such as ~40.7."""
        m = self.m
        if ln.axis == "row":
            cells = [(m.table.headers[c], m.rows[ln.index].cells[c], ln.line) for c in m.numbers]
        else:
            cells = [(row_name(m, r), r.cells[ln.index], r.line) for r in m.data]
        odd = [(name, x.text, line) for name, x, line in cells
               if x.kind == "odd" or x.kind == "gap" and x.mark == LIMIT]
        if odd:
            self._add("BLK-000", "%s of %s was not checked: %s is not written as a number." % (
                ln.label, few([name for name, _, _ in odd]),
                few(["%s in line %d" % (quoted(text), n) for _, text, n in odd])),
                "%s / %s" % (ln.label, odd[0][0]), odd[0][2])

    def _question(self, o: Open) -> None:
        line = " in line %d" % o.lines[0] if o.lines[0] else ""
        more = o.lines[1:] if o.lines[0] else []
        self._add("BLK-012", "%s%s is not tested, because %s. What does it cover?%s" % (
            o.label, line, o.why, " The same is open for the line%s %s." % (
                "s" if len(more) > 1 else "", few(list(map(str, more)), 5)) if more else ""),
            o.label, o.lines[0], o.hint)

    def _claimed_counts(self) -> None:
        """--claim count:..., unless an average was judged with it."""
        m = self.m
        for c, claimed in self.counts.items():
            cells = [as_number(r.cells[c]) for r in m.data]
            have = sum(x.kind == "number" and not x.code for x in cells)
            rows = (len(cells), sum(x.state != "does-not-apply" for x in cells))
            used = {have} | {r.used for _, e in self._over.get(c, []) for r in e.fits}
            for n in claimed:
                if n in used or (c, n) in self.judged_counts:
                    continue
                name = m.table.headers[c]
                if n in rows and n > have:
                    self._add("BLK-005", _count_text(name, n, "rows", have), "claim / " + name)
                else:
                    self._add("BLK-004", "the claimed count of %s = %d is neither the number of "
                              "rows (%d) nor of those that hold a number (%d)."
                              % (name, n, len(cells), have), "claim / " + name)

    def _undecided(self) -> None:
        for (label, line), found in self.unclear.items():
            ln, e = found[0]
            count = sum(c.kind == "number" and not c.code for c in e.cells)
            self._add("BLK-012", "%s of %s: the printed digits do not show whether the gaps were "
                      "left out or counted as 0."
                      % (label, few([e.name for _, e in found])), label, line,
                      "print more digits, or say how many numbers were used: in the label, as in "
                      "'mean (n=%d)', %s" % (count, "or in a column n" if ln.axis == "column" else
                                             'in a row n, or with --claim "count:%s=%d"'
                                             % (e.name, count)))

    # -------------------------------------------------------------- one line of averages

    def _line(self, ln: Line) -> None:
        found, self.out = self.out, []
        for e in ln.entries:
            _Judge(self, ln, e).run()
        mine, self.out = self.out, found
        listed: Dict[str, int] = {}
        for f in mine:
            listed[f.rule_id] = listed.get(f.rule_id, 0) + 1
            if listed[f.rule_id] <= MAX_EACH:
                self.out.append(f)
        for rule_id, n in listed.items():
            if n > MAX_EACH:
                self._add(rule_id, "%s: the same holds for %s; --json lists every average under "
                          "summary.files.averages."
                          % (ln.label, plural(n - MAX_EACH, "more average")), ln.label, ln.line)
        if ln.stat in ("mean", "total") and ln.axis != "claim":
            self._order(ln)
        self._unfinished(ln)

    def _unfinished(self, ln: Line) -> None:
        cells = ["%s, %s: %s" % (ln.items[k], e.name, quoted(c.reason or c.mark))
                 for e in ln.entries for k, c in enumerate(e.cells) if is_open(c)]
        if cells:
            self._add("BLK-007", "%s covers %s marked as not finished (%s)."
                      % ("the claimed " + ln.stat if ln.axis == "claim" else ln.label,
                         plural(len(cells), "cell"), few(cells)), ln.label, ln.line)

    def _order(self, ln: Line) -> None:
        """Pairs of averages whose order turns around on the cells that both of them have.

        A blank under a total often means that there was nothing. So a total is compared only if
        the smaller one lacks a result that failed.
        """
        entries = [e for e in ln.entries if any(r.name == LEFT_OUT for r in e.fits)
                   and not self.pattern(ln, e)]
        entries.sort(key=lambda e: (-e.target, e.line, e.name))
        n = len(entries)
        if n <= MAX_ALL_PAIRS and n * n * len(ln.items) <= 2 * MAX_PAIR_CELLS:
            pairs = [(i, j) for i in range(n) for j in range(i + 1, n)]
        else:
            pairs = sorted([(i, i + 1) for i in range(n - 1)] + [(0, j) for j in range(2, n)])
            self.notes.append("%s has %d averages: only neighbours in the order, and the first "
                              "against all others, were compared" % (ln.label, n))
        sums = [_Sum(e) for e in entries]
        turned = []
        for i, j in pairs:
            a, b, used, other = entries[i], entries[j], sums[i].used, sums[j].used
            only_a = used - other
            shared = len(used) - len(only_a)
            if used == other or a.target == b.target or shared < 2 or (
                    ln.stat == "total" and not any(is_failed(b.cells[k]) for k in only_a)):
                continue
            on_a = sums[i].without(only_a) / shared
            on_b = sums[j].without(other - used) / shared
            if on_b - on_a > max(sums[i].unit, sums[j].unit, key=lambda u: (u > 0, -u)):
                places = max(1, a.printed.decimals)
                if ln.stat == "total":
                    on_a, on_b = on_a * shared, on_b * shared
                turned.append(
                    "%s has the larger %s (%s from %s; %s has %s from %d), but on the %d they "
                    "share %s is larger: %s to %s"
                    % (a.name, ln.stat, a.text, _items(ln, len(used)), b.name, b.text,
                       len(other), shared, b.name, show(on_b, places), show(on_a, places)))
        if turned:
            more = len(turned) - SHOWN
            self._add("BLK-006", "; ".join(turned[:SHOWN])
                      + ("; and " + plural(more, "more pair") if more > 0 else "") + ".",
                      ln.label, ln.line)

    def note_all(self, ln: Line, e: Entry, text: str, value: str = "", end: str = "") -> None:
        """A note about one number, or one note if the same holds for several under a label."""
        self._alike.setdefault((ln.label, ln.line, text, end), []).append((ln, e, value))

    def _tell_alike(self) -> None:
        for (label, _, text, end), found in self._alike.items():
            ln, e, value = found[0]
            self.notes.append("%s %s%s%s" % (
                what(ln, e) if len(found) == 1 else
                "%s of %s" % (label, few([e.name for _, e, _ in found])), text,
                " (%s)" % value if value and len(found) == 1 else "", end))

    def gives_counts(self, ln: Line) -> bool:
        """Does a column, or the row next to this one, give the count of every average here? Its
        name does not matter. One number alone may be the same by chance.
        """
        key = ln.axis, ln.index
        if key not in self._given:
            m, near = self.m, []
            if ln.axis == "column":
                near = [s for s in m.columns.values() if s.index not in ln.covers]
            for step in (-1, 1) if ln.axis == "row" else ():
                j = ln.index + step
                while 0 <= j < len(m.rows) and m.rows[j].role != "data":
                    j += step
                near += [m.rows[j]] if 0 <= j < len(m.rows) and j not in ln.covers else []
            have = [(e.at, sum(c.kind == "number" and not c.code for c in e.cells))
                    for e in ln.entries]
            self._given[key] = len(have) > 1 and any(all(
                s.cells[p].kind == "number" and s.cells[p].number.value == n for p, n in have)
                for s in near)
        return self._given[key]

    def pattern(self, ln: Line, e: Entry) -> str:
        """The category that the gaps of this average follow, if it runs down a column."""
        return self.follows(e.at) if ln.axis != "column" else ""

    def follows(self, column: int) -> str:
        """The texts of a label column whose rows are exactly the gaps of this one, if any."""
        if column not in self._followed:
            self._followed[column] = next(filter(None, (
                self._follows(column, t) for t in self.m.texts if t != self.m.reason)), "")
        return self._followed[column]

    def _follows(self, column: int, labels: int) -> str:
        rows = self.m.data
        groups: Dict[str, List[bool]] = {}
        for r in rows:
            if not r.cells[labels].text:
                return ""
            groups.setdefault(r.cells[labels].text, []).append(r.cells[column].kind == "gap")
        hit = [text for text, gaps in groups.items() if all(gaps)]
        mixed = any(any(gaps) and not all(gaps) for gaps in groups.values())
        if mixed or not 0 < len(hit) < len(groups) or len(groups) >= len(rows) or not any(
                len(groups[text]) >= 2 for text in hit):
            return ""
        return "%s = %s" % (self.m.table.headers[labels],
                            " or ".join(map(quoted, hit[:SHOWN]))
                            + (" and more" if len(hit) > SHOWN else ""))

    # -------------------------------------------------------------- columns of numbers

    def _columns(self) -> None:
        m = self.m
        self._sizes = self._size_columns()
        marks: Dict[Tuple[str, ...], List[int]] = {}
        rows_of: Dict[int, Set[int]] = {}       # for each averaged column, the rows that go in
        for ln in self.lines:
            printed = [e.at for e in ln.entries]
            for c in ln.covers if ln.axis == "column" else printed:
                rows_of.setdefault(c, set()).update(
                    printed if ln.axis == "column" else ln.covers)
        covered = set(rows_of)
        for c in m.numbers:
            if m.columns[c].role in ("average", "aside"):
                continue
            column = [(r, r.cells[c]) for r in m.data]
            numbers = [(r, x) for r, x in column if x.kind == "number" and not x.code]
            self._codes(c, [(r, x) for r, x in column if x.code], [x for _, x in numbers])
            zeros = [(r, x) for r, x in numbers if not x.number.digits and x.state != "measured"]
            explained = self._empty_rate(c, zeros) | self._not_run(c, zeros)
            self._far_zeros(c, [r for r, _ in zeros if r.line not in explained],
                            [x for _, x in numbers if x.number.digits],
                            sum(x.kind == "gap" for _, x in column))
            # Where no average is taken, a word such as "auto" may be a setting and no mark.
            # Where one is, a row outside it, such as p-values below it, does not matter.
            kinds = {x.mark for r, x in column if self._is_unexplained(r, x)
                     and (r.index in rows_of[c] if c in covered else words.is_usual(x.mark))}
            if (covered or self.asked) and c not in covered:
                continue                            # the notes or the questions name these columns
            # Marks that say what happened need no more, and the usual ones no more than a count.
            if (len(kinds) >= 2 and not all(map(words.explains_itself, kinds))
                    and not (all(map(words.is_mark, kinds)) and all(
                        id(x) in self.counted for _, x in column if x.kind == "gap"))
                    and words.norm(m.table.headers[c]) not in words.P_VALUES):
                marks.setdefault(tuple(sorted(kinds)), []).append(c)
        for kinds, columns in sorted(marks.items()):
            texts = ["%s (%s)" % (m.table.headers[c], gaps_text(
                r.cells[c] for r in m.data if self._is_unexplained(r, r.cells[c])
                and (c not in rows_of or r.index in rows_of[c])))
                     for c in columns]
            more = len(texts) - SHOWN
            self._add("BLK-009", "'no number' is written in %d ways and nothing says what each "
                      "means: %s%s." % (len(kinds), "; ".join(texts[:SHOWN]),
                                        "; and " + plural(more, "more column") if more > 0 else ""),
                      m.table.headers[columns[0]])

    def _is_unexplained(self, r: Strip, c: Cell) -> bool:
        """A gap that neither the codebook nor a reason explains. A limit such as <0.05 explains
        itself, and a row that holds nothing but a label may be a heading.
        """
        return (c.kind == "gap" and not c.state and not c.reason and c.mark != LIMIT
                and not (len(self.m.numbers) > 1 and only_label(r)))

    def _codes(self, c: int, hits: List[Tuple[Strip, Cell]], others: List[Cell]) -> None:
        if not hits:
            return
        name = self.m.table.headers[c]
        values, places = aligned([x.number for x in others])
        use = next((" %s counts it as a number; without it the %s is %s."
                    % (what(ln, e), ln.stat, value_of(e, LEFT_OUT))
                    for ln, e in self._over.get(c, [])
                    if {r.name for r in e.fits} == {WITH_CODES}), "")
        self._add("BLK-008", "%s holds %s in %s, while its other numbers run from %s to %s. It "
                  "looks like a mark for 'no number'.%s"
                  % (name, " and ".join(sorted({x.text for _, x in hits})),
                     plural(len(hits), "cell"),
                     show(Fraction(min(values), 10 ** places), places),
                     show(Fraction(max(values), 10 ** places), places), use), name, hits[0][0].line)

    def _size_columns(self) -> List[Tuple[int, Set[str]]]:
        """The columns that say how many cases a row stands for, and the rates taken over them."""
        heads = [(k, words.norm(self.m.table.headers[k])) for k in self.m.numbers]
        return [(k, words.PER_SUPPORT if head == "support" else words.RATE_WORDS)
                for k, head in heads if head == "support" or head in words.COUNT_NAMES]

    def _empty_rate(self, c: int, zeros: List[Tuple[Strip, Cell]]) -> Set[int]:
        """Zeros of a rate on rows whose count is 0. Returns the lines spoken of."""
        m, explained = self.m, set()
        name = m.table.headers[c]
        parts = set(words.split_words(name))
        for k, rates in self._sizes if zeros else ():
            if k == c or not parts & rates:
                continue
            hit = [r for r, _ in zeros if r.line not in explained
                   and r.cells[k].kind == "number" and not r.cells[k].number.digits]
            if hit:
                self._add("BLK-008", "%s is 0 in %s where %s is 0 (%s): a rate over nothing has no "
                          "value, so this 0 is not a result.%s"
                          % (name, plural(len(hit), "row"), m.table.headers[k],
                             few([row_name(m, r) for r in hit]), self._counted(c, hit)),
                          name, hit[0].line)
                explained |= {r.line for r in hit}
        return explained

    def _not_run(self, c: int, zeros: List[Tuple[Strip, Cell]]) -> Set[int]:
        """Zeros on rows whose reason says that nothing was run. Returns their lines."""
        by_reason: Dict[str, List[Strip]] = {}
        for r, x in zeros:
            if words.says(x.reason, words.NOT_RUN):
                by_reason.setdefault(x.reason, []).append(r)
        name = self.m.table.headers[c]
        for reason, rows in by_reason.items():
            self._add("BLK-008", '%s is 0 in %s whose %s says %s: nothing was measured there.%s'
                      % (name, plural(len(rows), "row"), self.m.table.headers[self.m.reason],
                         quoted(reason), self._counted(c, rows)), name, rows[0].line)
        return {r.line for rows in by_reason.values() for r in rows}

    def _counted(self, c: int, rows: List[Strip]) -> str:
        """Does a printed average count the zeros in these rows, and what is it without them?"""
        drop = {id(r.cells[c]) for r in rows}
        for ln, e in self._over.get(c, []):
            names = {r.name for r in e.fits}
            if ln.stat == "total" or LEFT_OUT not in names or NO_ZEROS in names:
                continue
            values, places = aligned([x.number for x in e.cells if x.kind == "number"
                                      and not x.code and id(x) not in drop])
            if 0 < len(values) < sum(x.kind == "number" for x in e.cells):
                return " %s counts it; without it the %s is %s." % (
                    what(ln, e), ln.stat, written(e, STATS[ln.stat](values, 10 ** places)))
        return ""

    def _far_zeros(self, c: int, zeros: List[Strip], others: List[Cell], gaps: int) -> None:
        values, places = aligned([x.number for x in others])
        if not (zeros and gaps and len(zeros) < len(values) and len(set(values)) >= 3
                and min(values) > 0 and min(values) > max(values) - min(values)):
            return
        name, unit = self.m.table.headers[c], 10 ** places
        self._add("BLK-008", "%s has %s and %s, and every other number lies between %s and %s. A "
                  "zero may stand for 'no number' here. Without zeros the mean is %s, with them %s."
                  % (name, plural(len(zeros), "zero"), plural(gaps, "gap"),
                     show(Fraction(min(values), unit), places),
                     show(Fraction(max(values), unit), places),
                     show(Fraction(sum(values), len(values) * unit), max(1, places)),
                     show(Fraction(sum(values), (len(values) + len(zeros)) * unit),
                          max(1, places))), name, zeros[0].line)

    # -------------------------------------------------------------- the codebook

    def _against_book(self, book: Codebook) -> None:
        m = self.m
        keys = [m.table.headers.index(name) for name in book.series]
        series: Dict[Tuple[str, ...], List[Strip]] = {}
        for r in m.data:
            series.setdefault(tuple(r.cells[k].text for k in keys), []).append(r)
        for c in m.numbers + m.bools:
            if c in m.columns and m.columns[c].role in ("average", "aside"):
                continue
            name = m.table.headers[c]
            missing: Dict[str, int] = {}
            for r in m.data:
                if r.cells[c].kind == "gap" and not r.cells[c].state:
                    missing.setdefault(kind_of(r.cells[c]), r.line)
            for mark, line in missing.items():
                self._add("BLK-011", "the mark %s in %s is not in the codebook.%s"
                          % (quoted(mark), name, ' There it is written "%s".' % mark
                             if mark in _MARK_NAMES else ""), name, line)
            for rows in series.values():
                self._ended(c, name, rows)

    def _ended(self, c: int, name: str, rows: List[Strip]) -> None:
        at = next((i for i, r in enumerate(rows) if r.cells[c].state == "ended"), None)
        if at is None:
            return
        after = next((r for r in rows[at + 1:] if r.cells[c].kind != "gap"), None)
        if after is not None:
            wrong = "a number follows in line %d" % after.line
        elif all(r.cells[c].kind == "gap" for r in rows[:at]):
            wrong = "no number comes before it"
        else:
            return
        self._add("BLK-011", "%s is marked %s (ended) in line %d, but %s."
                  % (name, quoted(kind_of(rows[at].cells[c])), rows[at].line, wrong), name,
                  rows[at].line)


def what(ln: Line, e: Entry) -> str:
    label = "the claimed " + ln.stat if ln.axis == "claim" else ln.label
    return "%s of %s = %s" % (label, e.name, e.text)


def _items(ln: Line, n: int) -> str:
    return plural(n, "column" if ln.axis == "column" else "row")


def written(e: Entry, value: Fraction) -> str:
    """A value on the scale of the readings, written like the printed number."""
    return show(value * e.scale, max(1, e.printed.decimals)) + ("%" if e.printed.percent else "")


def value_of(e: Entry, name: str) -> str:
    """The value of a reading, or nothing if there is none."""
    values = [r.value for r in e.readings if r.name == name]
    return written(e, values[-1]) if values else ""


def _count_text(name: str, n: int, items: str, have: int) -> str:
    return "the count given for %s is %d, the number of %s; only %d %s a number." % (
        name, n, items, have, "holds" if have == 1 else "hold")


class _Sum:
    """The numbers under one average, ready to be added up again without some of them."""

    def __init__(self, e: Entry) -> None:
        shown = [k for k, c in enumerate(e.cells) if c.kind == "number" and not c.code]
        values, places = aligned([e.cells[k].number for k in shown])
        self.used = frozenset(shown)
        self.unit = Fraction(e.scale, 10 ** places) if places else Fraction(0)
        self._value = dict(zip(shown, values))
        self._total, self._share = sum(values), Fraction(e.scale, 10 ** places)

    def without(self, some: Iterable[int]) -> Fraction:
        return (self._total - sum(map(self._value.__getitem__, some))) * self._share


class _Judge:
    """BLK-001 to 005, 010 and one case of 011 for one printed number."""

    def __init__(self, checker: Checker, ln: Line, e: Entry) -> None:
        self.checker, self.ln, self.e = checker, ln, e
        self.what = what(ln, e)
        self.names = {r.name for r in e.fits}
        self.gaps = [c for c in e.cells if c.kind == "gap"]
        self.shown = [c for c in e.cells if c.kind == "number" and not c.code]
        self.expected = CODEBOOK if any(r.name == CODEBOOK for r in e.readings) else LEFT_OUT
        self.plain = value_of(e, self.expected)

    def add(self, rule_id: str, message: str) -> None:
        self.checker._add(rule_id, message, "%s / %s" % (self.ln.label, self.e.name), self.e.line)

    def run(self) -> None:
        if not self.shown and self.ln.stat == "total" and not self.e.target:
            return                                  # the sum of nothing is 0
        stated = self._stated()
        miscounted = self._count_of_rows(stated)
        if len(self.shown) in stated:
            self.checker.counted |= set(map(id, self.gaps))
        self._balance()
        if self.expected in self.names:
            if not miscounted:
                self._fewer_cells(stated)
        elif self._is_average_of_its_row():
            return
        elif LEFT_OUT in self.names:
            self._ignores_codebook()
        elif AS_ZERO in self.names and (self.names <= {AS_ZERO, SOME_ZERO} or not self.shown):
            self._gaps_as_zero()
        elif self.names == {SOME_ZERO}:
            self._some_as_zero()
        elif self.names == {NO_ZEROS} or self.names == {NO_ZEROS, COMPLETE} and self._skips_zeros():
            zeros = sum(not c.number.digits for c in self.shown)
            self.add("BLK-002", "%s leaves out %s that the table shows. Counting %s, it would be "
                     "%s." % (self.what, plural(zeros, "zero"), "it" if zeros == 1 else "them",
                              self.plain))
        elif self.names == {COMPLETE}:
            used = self.e.fits[0].used
            self.add("BLK-003", "%s uses only the %s without any gap; %d that do have a number "
                     "here are not in it. With all %d numbers it would be %s."
                     % (self.what, _items(self.ln, used), len(self.shown) - used, len(self.shown),
                        self.plain))
        elif self.names == {WITH_CODES}:
            pass                                    # BLK-008 says so
        elif self.names:
            self.add("BLK-004", "%s is not the plain %s (%s), and more than one other reading "
                     "gives it: %s." % (self.what, self.ln.stat, self.plain,
                                        ", ".join(sorted(self.names))))
        else:
            self._nothing_fits()

    def _is_average_of_its_row(self) -> bool:
        """Where a line of totals crosses a column of averages, the number may be the average of
        the totals: a spreadsheet gives that if the formula is filled down.
        """
        across = next((ln for ln in self.checker.lines if ln.axis == "column"
                       and ln.index == self.e.at), None)
        if across is None or self.ln.axis != "row":
            return False
        row = self.checker.m.rows[self.ln.index]
        cells = [row.cells[c] for c in across.covers]
        e = readings.explain(Entry(self.e.name, self.e.text, self.e.printed, cells, 0),
                             [True] * len(cells), across.stat)
        return any(r.name == LEFT_OUT for r in e.fits)

    def _skips_zeros(self) -> bool:
        """The rows without any gap are just those without a 0 here. That zeros were left out is
        then what the table shows, unless another number of this line needs the complete rows.
        """
        used = {r.used for r in self.e.fits}
        return len(used) == 1 and not any({r.name for r in e.fits} == {COMPLETE}
                                          for e in self.ln.entries)

    # -------------------------------------------------------------- counts

    def _stated(self) -> List[int]:
        """Numbers near this average that can be its count."""
        ln, e, m = self.ln, self.e, self.checker.m
        claimed = [] if ln.axis == "column" else self.checker.counts.get(e.at, [])
        if ln.axis == "claim":
            return claimed
        found = [n for n in (stated_count(e.text), words.count_in(ln.label)) if n is not None]
        lines: List[Strip] = []
        if ln.axis == "column":
            lines = [s for s in m.columns.values() if s.stat == "count" and s.role == "beside"]
        else:
            for step in (-1, 1):
                j = ln.index + step
                while 0 <= j < len(m.rows) and m.rows[j].role != "data":
                    lines += [m.rows[j]] * (m.rows[j].stat == "count")
                    j += step
        cells = [s.cells[e.at] for s in lines]
        if self.checker.gives_counts(ln):
            found.append(len(self.shown))
        return claimed + found + [int(c.number.value) for c in cells if c.kind == "number"
                                  and c.number.value.denominator == 1]

    def _size(self) -> int:
        """How many cells were expected to hold a number."""
        return sum(c.state != "does-not-apply" for c in self.e.cells)

    def _count_of_rows(self, stated: List[int]) -> bool:
        have = len(self.shown)
        wrong = [n for n in stated if n in (len(self.e.cells), self._size()) and n > have]
        if not wrong or have in stated:
            return False
        self.add("BLK-005", _count_text(self.e.name, wrong[0], "columns" if self.ln.axis == "column"
                                        else "rows", have))
        self.checker.judged_counts.add((self.e.at, wrong[0]))
        return True

    # -------------------------------------------------------------- the plain reading fits

    def _balance(self) -> None:
        if self.e.target or not self.names or self.ln.stat not in ("mean", "total"):
            return
        values, places = aligned([c.number for c in self.shown])
        up, down = [v for v in values if v > 0], [-v for v in values if v < 0]
        if up and down:
            sums = [show(Fraction(sum(v), 10 ** places), places) for v in (up, down)]
            self.add("BLK-010", "%s is a balance: %s %s %s and %s %s %s. It does not mean that "
                     "nothing changed."
                     % (self.what, _items(self.ln, len(up)), "adds" if len(up) == 1 else "add",
                        sums[0], _items(self.ln, len(down)),
                        "takes away" if len(down) == 1 else "take away", sums[1]))

    def _fewer_cells(self, stated: List[int]) -> None:
        e, ln = self.e, self.ln
        plain = next(r for r in e.fits if r.name == self.expected)
        if ln.stat == "total":
            self._under_a_total(stated)
            return
        others = [r for r in e.fits if r is not plain
                  and not (r.value == plain.value and (r.name == SOME_ZERO
                                                       or self.expected == CODEBOOK))]
        if any(r.zeroed for r in others) and self.gaps:
            if self.expected == CODEBOOK:
                self.checker.note_all(ln, e, ": the printed digits do not show whether it follows "
                                      "the codebook")
            elif plain.used not in stated:
                self.checker.unclear.setdefault((ln.label, ln.line), []).append((ln, e))
            return
        unsaid = [c for c in self.gaps if c.state not in ("does-not-apply", "counts-as-zero")]
        if (not unsaid or all(map(is_open, self.gaps))
                or any(r.used in stated for r in [plain, *others])):
            return
        claimed = self.checker.counts.get(e.at, [])
        self.checker.judged_counts.update((e.at, n) for n in claimed)
        self.add("BLK-003", "%s uses %d of %s, and %s (%s). With the gaps as 0 it would be %s.%s"
                 % (self.what, plain.used, _items(ln, self._size()),
                    "the count given with it is %d" % claimed[0] if claimed else
                    "no count was given with it" if ln.axis == "claim" else
                    "no count says so", gaps_text(unsaid), value_of(e, AS_ZERO),
                    self._about_gaps()))

    def _under_a_total(self, stated: List[int]) -> None:
        """A total without its gaps is no finding. Two things are worth a note."""
        failed, values = [c for c in self.gaps if is_failed(c)], [c.number for c in self.shown]
        if failed and len(self.shown) not in stated:
            self.checker.notes.append("%s leaves out %s" % (self.what, gaps_text(failed)))
        digits, places = aligned(values)
        more = self.e.target - Fraction(sum(digits), 10 ** places)
        if self.gaps and abs(more) > Fraction(1, 2 * 10 ** self.e.printed.decimals):
            places = max(places, self.e.printed.decimals)
            self.checker.notes.append("%s is not exactly the sum of the numbers shown (%s); "
                                      "rounding may explain it" % (
                                          self.what, show(self.e.target - more, places)))

    def _about_gaps(self) -> str:
        pattern = self.checker.pattern(self.ln, self.e)
        return " The gaps are exactly the rows with %s." % pattern if pattern else ""

    # -------------------------------------------------------------- another reading fits

    def _ignores_codebook(self) -> None:
        ruled = next(r for r in self.e.readings if r.name == CODEBOOK)
        self.add("BLK-011", "the codebook counts %s as 0, but %s leaves it out. By the codebook it "
                 "would be %s." % (" and ".join(map(quoted, ruled.zeroed)), self.what, self.plain))

    def _gaps_as_zero(self) -> None:
        left_out = value_of(self.e, LEFT_OUT)
        self.add("BLK-001", "%s counts %s without a number as 0 (%s). %s%s"
                 % (self.what, plural(len(self.gaps), "cell"), gaps_text(self.gaps),
                    "Left out, it would be %s." % left_out if left_out else
                    "Left out, there is nothing to average.",
                    " The digits fit as well if only some of them count as 0."
                    if SOME_ZERO in self.names else ""))

    def _some_as_zero(self) -> None:
        e = self.e
        self.add("BLK-001", "%s counts the cells marked %s as 0 and leaves the other gaps out "
                 "(%s). With every gap left out it would be %s, with every gap as 0 %s."
                 % (self.what, " or ".join(" and ".join(map(quoted, r.zeroed)) for r in e.fits),
                    gaps_text(self.gaps), value_of(e, LEFT_OUT), value_of(e, AS_ZERO)))

    # -------------------------------------------------------------- no reading fits

    def _nothing_fits(self) -> None:
        ln, checker, e = self.ln, self.checker, self.e
        if ln.axis != "claim" and ln.stat == "total" and is_pooled(e):
            checker.note_all(ln, e, "is read as an overall value, not as the sum of its cells")
        elif ln.axis != "claim" and ln.stat == "mean" and is_total(e):
            checker.note_all(ln, e, "is the total of its cells, not their mean")
        elif ln.axis == "row" and checker.m.columns[e.at].role != "data":
            checker.note_all(ln, e, "is not the %s of the cells shown" % ln.stat, self.plain,
                             "; the column sums up others, so it is not judged here")
        elif e.clean:
            self.add("BLK-004", "%s is not the %s of the cells shown (%s)."
                     % (self.what, ln.stat, self.plain))
        else:
            self.add("BLK-004", self._wrong_sum() if ln.stat == "total" else self._wrong_average())

    def _wrong_sum(self) -> str:
        values, places = aligned([c.number for c in self.shown])
        total = Fraction(sum(values), 10 ** places)
        places = max(places, self.e.printed.decimals)
        text = "%s is not the sum of the %s shown (%s)." % (
            self.what, plural(len(values), "number"), show(total, places))
        if self.gaps:
            text += " The %s without a number would have to hold %s." % (
                plural(len(self.gaps), "cell"), show(self.e.target - total, places))
        return text

    def _wrong_average(self) -> str:
        ln, e = self.ln, self.e
        tried: Dict[str, Reading] = {r.name: r for r in e.readings
                                     if r.name not in (SOME_ZERO, CODEBOOK)}
        text = "no reading of the gaps and zeros gives %s: %s." % (self.what, ", ".join(
            "%s %s" % (name, written(e, r.value)) for name, r in tried.items()))
        numbers = [c.number.value for c in self.shown]
        target = e.target / e.scale
        if self.gaps and numbers and ln.stat == "mean":
            needed = (target * (len(numbers) + len(self.gaps)) - sum(numbers)) / len(self.gaps)
            if min(numbers) <= needed <= max(numbers):
                text += " It would fit if the %s without a number held %s on average." % (
                    plural(len(self.gaps), "cell"), written(e, needed))
        kinds = len({kind_of(c) for c in self.gaps})
        if kinds > MAX_KINDS:
            text += (" The gaps are of %d kinds; which of them might count as 0 was not tried."
                     % kinds)
        if not min([*numbers, 0]) <= target <= max([*numbers, 0]):
            text += (" It lies outside the range of these cells." if ln.axis == "claim" else
                     " It lies outside the range of these cells, so it may not be their %s."
                     % ln.stat)
        return text
