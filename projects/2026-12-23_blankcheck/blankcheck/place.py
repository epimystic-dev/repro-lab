"""Which cells an average covers. The arithmetic of complete data decides, or the user does.

A line is a row or a column. It may be an average if its label holds a summary word, or if it is
the mean of the lines before it in at least two places. Only a few sets of lines are tried for it,
and a set counts only if it gives the printed number in every place without a gap or an open zero.
If no set does, or two do, the line stays open: it is named, with the option that settles it.
"""
from __future__ import annotations

import re
from bisect import insort
from fractions import Fraction
from itertools import islice
from typing import Dict, Iterable, Iterator, List, NamedTuple, Optional, Sequence, Set, Tuple

from . import readings, words
from .layout import SUMS, column_named, only_label, row_name
from .model import Cell, Entry, Line, Model, Number, Open, Refused, Strip
from .numerals import aligned, parse
from .readings import LEFT_OUT, NO_ZEROS
from .tables import LIMIT

CLAIM_STATS = ("mean", "median", "total", "rate", "count")
MAX_CHANCE = Fraction(1, 100)   # lines without a summary word that may fit by chance, in one file
MAX_NEAR = 40                   # lines among which a run is looked for, to be named in a hint
MAX_HINTS = 5                   # open labels for which that is done
_SPAN = ".."
_PLAIN_NAME = re.compile(r'[^"$`\\!,=]+\Z')

Counts = Dict[int, List[int]]           # column to the counts claimed for it


class _Set(NamedTuple):
    scope: str
    members: List[Strip]
    entries: List[Entry]


def is_pooled(e: Entry) -> bool:
    """Under a total: is the number an overall rate or mean? It lies among its cells, or they
    are percentages that do not make up 100%.
    """
    if e.lowest is None:
        return False
    return e.lowest <= e.target <= e.highest or e.target != 100 and all(
        c.number.percent for c in e.cells if c.kind == "number")


def is_total(e: Entry) -> bool:
    """Under an average: is the number the sum of its cells?"""
    values, places = aligned([c.number for c in e.cells if c.kind == "number"])
    slack = Fraction(1, 2 * 10 ** e.printed.decimals)
    if places:
        slack += Fraction(len(values), 2 * 10 ** places)
    return bool(values) and abs(Fraction(sum(values), 10 ** places) - e.printed.value) <= slack


def in_question(e: Entry, stat: str) -> bool:
    """A gap, a code or a number that was not read; under an average also a zero."""
    return any(c.kind != "number" or c.code or stat != "total" and not c.number.digits
               for c in e.cells)


# ------------------------------------------------------------------ a quick look at many sets

class _Sums:
    """Running sums in every place, to refuse most sets without looking at their cells again."""

    def __init__(self, table: "_Placer", places: Sequence[int]) -> None:
        self.table, self.places = table, places
        n = len(places)
        self.size, self.wholes = 0, 0           # lines, and lines without any gap
        self.total, self.in_whole = [0.0] * n, [0.0] * n
        self.zeros, self.open = [0] * n, [0] * n
        self.half = [0.0] * n                   # the coarsest rounding in this place
        # In order, for a median: all numbers, and those of the lines without any gap.
        self.ordered: List[Tuple[List[float], List[float]]] = [
            ([], []) for _ in places] if table.has_median else []

    def add(self, s: Strip) -> None:
        self.size += 1
        is_whole = s.index in self.table.whole
        self.wholes += is_whole
        for k, p in enumerate(self.places):
            c = s.cells[p]
            value = None if c.kind != "number" or c.code else _float(c.number)
            if value is None:
                self.open[k] += 1
                continue
            self.zeros[k] += not value
            if c.number.decimals or abs(value) > readings.EXACT_UP_TO:
                self.half[k] = max(self.half[k], 0.5 * 10.0 ** -c.number.decimals)
            self.total[k] += value
            self.in_whole[k] += value if is_whole else 0
            if self.ordered:
                insort(self.ordered[k][0], value)
                if is_whole:
                    insort(self.ordered[k][1], value)

    def may_give(self, s: Strip, named: bool = True) -> bool:
        """False only if this cannot be the set that s sums up."""
        fit, chance = 0, float(self.table.unlabelled)
        for k, p in enumerate(self.places if self.size else ()):
            c = s.cells[p]
            target = _float(c.number) if c.kind == "number" and not self.open[k] else None
            if target is None:
                continue
            total, half = self.total[k], self.half[k]
            unit = 0.5 * 10.0 ** -c.number.decimals + 1e-9 * max(1.0, abs(target), abs(total))

            def is_average(whole: bool) -> bool:
                n = self.wholes if whole else self.size
                if not n:
                    return False
                if s.stat == "median":
                    ordered = self.ordered[k][whole]
                    value = (ordered[n // 2] + ordered[-(n // 2) - 1]) / 2
                else:
                    value = (self.in_whole[k] if whole else total) / n
                return any(abs(value * scale - target) <= unit + half * scale
                           for scale in (1, 100, 0.01))
            is_sum = abs(total - target) <= unit + self.size * half
            if s.stat == "total":
                fit += is_sum
            elif is_average(False):
                fit += 1
                spread = self.table.spread.get(p, 0)
                chance *= min(1, 2 * (unit + half) / spread) if spread else 1
            elif not (named and (self.zeros[k] or is_sum or p not in self.table.plain
                                 or is_average(True))):
                return False
        return fit >= 1 if named else fit >= 2 and chance < MAX_CHANCE


def _float(n: Number) -> Optional[float]:
    try:
        return n.digits / 10 ** n.decimals
    except OverflowError:
        return None


# ------------------------------------------------------------------ one table, along one axis

class _Placer:
    """Finds the averages among the rows, or among the columns, of a table."""

    def __init__(self, m: Model, axis: str, spans: "Spans") -> None:
        self.m, self.axis = m, axis
        if axis == "row":
            self.strips, self.places = m.rows, m.numbers
            self.plain = {c for c in m.plain if c not in m.empty}
        else:
            self.strips = list(m.columns.values())
            self.places = [k for k, r in enumerate(m.rows) if r.role == "data"]
            self.plain = set(self.places)
        self.whole = {s.index for s in self.strips if all(
            s.cells[p].kind == "number" for p in self.places if p in self.plain)}
        self.fits: Dict[int, List[_Set]] = {}
        self.named: Dict[str, List[Strip]] = {}
        self.stated = spans.of(self.strips, axis)
        self.unlabelled = sum(not s.is_candidate for s in self.strips)
        self.has_median = any(s.stat == "median" for s in self.strips)
        self.spread: Dict[int, float] = {}      # of all numbers in a place; shares and % apart
        for p in self.places:
            values = [_float(s.cells[p].number) or 0.0 for s in self.strips
                      if s.cells[p].kind == "number"]
            self.spread[p] = max(values, default=0.0) - min(values, default=0.0)
        self.averaged = {x.index for members in self.stated.values() for x in members}
        for s in self.strips:
            if s.index in self.averaged and s.role in ("aside", "beside"):
                s.role, s.stat = "data", ""
        self._walk()
        self._whole_table()
        self._settle(spans)

    # -------------------------------------------------------------- the sets that are tried

    def _walk(self) -> None:
        def fresh() -> Tuple[List[Strip], _Sums]:
            return [], _Sums(self, self.places)

        above, every, block, since = fresh(), fresh(), fresh(), fresh()
        groups: Dict[Tuple[str, bool], Tuple[List[Strip], _Sums]] = {}
        after_average, seen = False, set()

        def add(s: Strip, *lots: Tuple[List[Strip], _Sums]) -> None:
            for members, sums in lots:
                members.append(s)
                sums.add(s)

        def settle(members: Iterable[Strip]) -> None:
            """A line that is averaged is data, whatever its name."""
            for x in members:
                if x.role in ("open", "beside") and x.index in seen:
                    x.role = "data"
                    lots = [above, block]
                    if x.group:
                        lots.append(groups.setdefault((x.group, True), fresh()))
                    add(x, *lots)

        for s in self.strips:
            if s.role == "aside" and s.index not in self.stated:
                continue
            last = "the %ss since the last summary" % self.axis
            tried = [("all %ss before it" % self.axis, above), (last, block),
                     ("all %ss before it" % self.axis, every), (last, since)]
            tried += [("the rows with the same " + self.m.table.headers[0], groups[s.group, only])
                      for only in (True, False) if (s.group, only) in groups]
            sets = self._fitting(s, tried)
            if not sets and s.role == "open" and not s.ruled and words.is_all(s.label):
                s.stat = "total"
                sets = self._fitting(s, tried)
                s.stat = "total" if sets else "mean"
            seen.add(s.index)
            if s.role == "data" and sets:
                s.stat, s.role = "mean", "open"
            if s.is_candidate or s.index in self.stated:
                self.fits[s.index], after_average = sets, True
                if len(sets) == 1 or s.index in self.stated:
                    s.role = "average"
                    settle(self.stated.get(s.index) or sets[0].members)
                    since = fresh()
                    continue
            elif s.role == "data" and after_average:
                block, after_average = fresh(), False
            for only in (False, True)[:1 + (s.role == "data")]:
                lots = [above, block] if only else [every, since]
                if s.group:
                    lots.append(groups.setdefault((s.group, only), fresh()))
                add(s, *lots)

    def _fitting(self, s: Strip, tried: Iterable[Tuple[str, Tuple[List[Strip], _Sums]]]
                 ) -> List[_Set]:
        """The sets that give the printed number wherever nothing is in question."""
        named = s.is_candidate or s.index in self.stated
        if not named and (s.role != "data" or s.ruled or s.index in self.averaged):
            return []                           # not a summary, or the user has said what it is
        out: Dict[Tuple[int, ...], _Set] = {}
        for scope, (members, sums) in tried:
            if not named and len(members) < 2:
                continue
            if sums.may_give(s, named):
                ordered = sorted(members, key=lambda x: x.index)
                key = tuple(x.index for x in ordered)
                entries = None if key in out else self._proof(s, ordered, named)
                if entries:
                    out[key] = _Set(scope, ordered, entries)
        found = list(out.values())
        if len(found) > 1 and not self._matters(s, found):
            found = [min(found, key=lambda x: len(x.members))]
        return found

    @staticmethod
    def _matters(s: Strip, found: Sequence[_Set]) -> bool:
        """Does anything depend on the choice? Not if none of these sets has a gap or a zero."""
        return any(in_question(e, s.stat) for x in found for e in x.entries)

    def entries(self, s: Strip, members: Sequence[Strip]) -> Iterator[Entry]:
        """The printed numbers of s, each with the cells of these lines and what they give."""
        whole = [x.index in self.whole for x in members]
        for p in self.places:
            c = s.cells[p]
            if c.kind == "number":
                name = self.m.table.headers[p] if self.axis == "row" else row_name(
                    self.m, self.m.rows[p])
                yield readings.explain(
                    Entry(name, c.text, c.number, [x.cells[p] for x in members],
                          s.line or self.m.rows[p].line, at=p), whole, s.stat or "mean")

    def _proof(self, s: Strip, members: Sequence[Strip], named: bool = True
               ) -> Optional[List[Entry]]:
        """The entries if at least one place shows this set and none speaks against it. A total
        under an average, an overall rate under a total, and an average of the rows without any gap
        do neither. One place can fit by chance, so it does not count if more places with gaps or
        zeros are explained by nothing. A line without a summary word (not named) has to fit
        everywhere, and in so many places that chance is ruled out.
        """
        proofs, puzzles, chance, entries = 0, 0, Fraction(self.unlabelled), []
        for e in self.entries(s, members):
            entries.append(e)
            fits = {r.name for r in e.fits}
            other = is_pooled(e) if s.stat == "total" else is_total(e)
            puzzles += not (fits or other or e.clean)
            if any(c.kind != "number" or c.code for c in e.cells):
                continue
            zero = s.stat != "total" and not e.clean
            if LEFT_OUT in fits and not (zero and NO_ZEROS in fits):
                proofs += 1
                spread = (e.highest - e.lowest) * e.scale
                chance *= min(Fraction(1), 2 * e.slack / spread) if spread else 1
            elif not (named and (zero or fits or other or e.at not in self.plain)):
                return None
        enough = proofs >= max(1, puzzles) if named else (
            proofs >= 2 and not puzzles and chance < MAX_CHANCE)
        return entries if enough else None

    def _whole_table(self) -> None:
        """A summary row may stand above what it sums up."""
        if self.axis != "row":
            return
        data = [s for s in self.strips if s.role == "data"]
        sums = _Sums(self, self.places)
        for x in data:
            sums.add(x)
        for s in self.strips:
            if not s.is_candidate or s.role == "aside" and s.index not in self.stated:
                continue
            known = self.fits[s.index]
            both = known + [x for x in self._fitting(s, [("all rows", (data, sums))])
                            if all(x.members != old.members for old in known)]
            if len(both) > len(known) and (not known or self._matters(s, both)):
                self.fits[s.index] = both
                if s.index not in self.stated:
                    s.role = "open" if known else "average"

    # -------------------------------------------------------------- what comes out

    def _settle(self, spans: "Spans") -> None:
        self.lines: List[Line] = []
        self.open: List[Tuple[Strip, List[_Set]]] = []
        for s in self.strips:
            sets = self.fits.get(s.index, [])
            if s.index in self.stated:
                members = self.stated[s.index]
                spans.used(s, self.axis, not words.stat_of(s.label) or len(sets) != 1
                           or sets[0].members != members)
                s.stat, s.role = s.stat or "mean", "average"
                sets = [_Set("as --average says", members, list(self.entries(s, members)))]
            elif s.role != "average":
                if s.role == "open" and s.index in self.averaged:
                    s.role = "data"
                elif s.role == "open" and any(s.cells[p].kind != "gap" or s.cells[p].mark == LIMIT
                                              for p in self.places):
                    self.open.append((s, sets))
                continue
            self.lines.append(self._line(s, sets[0]))

    def _line(self, s: Strip, found: _Set) -> Line:
        names = [self.m.table.headers[x.index] if self.axis == "column" else row_name(self.m, x)
                 for x in found.members]
        return Line(self.axis, s.label, s.stat, found.scope, names, found.entries, s.line, s.index,
                    [x.index for x in found.members], s.index in self.stated)

    # -------------------------------------------------------------- what to ask

    def question(self, same: Sequence[Tuple[Strip, List[_Set]]], search: bool) -> Open:
        """Why the lines of one label are open, and the options that settle it."""
        s, fits = same[0]
        rows = self.axis + "s"
        numbers = [p for p in self.places if s.cells[p].kind == "number"]
        data = [x for x in self.strips if x.role == "data"]
        before = [x for x in data if x.index < s.index]
        earlier = [x for x in self.strips if x.index < s.index and x.role in ("average", "open")]
        usual = (before if not earlier else [x for x in before if x.index > earlier[-1].index]
                 or before) or data
        unread = {p if self.axis == "row" else x.index for x in usual for p in numbers
                  if x.cells[p].kind == "odd"}
        sets = [x.members for x in fits]
        if not numbers:
            why = "it holds no plain number"
        elif fits:
            why = "%d sets of %s give its numbers" % (len(fits), rows)
        else:
            settled = [e for e in self.entries(s, usual) if not in_question(e, s.stat)]
            why = ("neither all %s before it nor those since the last summary give its numbers"
                   if settled else "every number of it covers a gap or a zero, so nothing shows "
                   "which %s it covers") % rows
            averages = [x for x in earlier if x.stat == s.stat][:MAX_NEAR + 1]
            if len(averages) > MAX_NEAR:
                averages = []               # nobody would type so many
            sets = self._runs(s, data, averages) if search else []
            if not sets and len(averages) > 1 and usual is before:
                sets.append(averages)
            if any(x.cells[p].kind != "gap" for x in usual for p in numbers) and (
                    all(e.fits for e in settled) or not sets and len(usual) > 1):
                sets += [usual] * (usual not in sets)
        options = [self._span(s, x) for x in sets] or [
            '--average "%s=FIRST..LAST"' % self._name(s, s.label)]
        labels = {words.tidy(x.label) for x, _ in same}
        name = self._name(s, s.label if len(labels) == 1 else words.core(s.label),
                          [x for x, _ in same])
        hint = '%s if it covers %s %s; --label "%s=data" if it is a %s of data, ' \
            '--label "%s=other" if it is something else' % (
                " or ".join(options), "these" if sets else "some", rows, name, self.axis, name)
        return Open(s.label, [x.line for x, _ in same], why, hint, sorted(unread))

    def _runs(self, s: Strip, data: Sequence[Strip], averages: List[Strip]) -> List[List[Strip]]:
        """Up to two sets that do give its numbers: an unbroken run, or the averages above it."""
        whole = [x for x in data if any(x.cells[p].kind == "number" for p in self.places)
                 or self.axis == "row" and len(self.places) > 1 and not only_label(x)]
        near = sorted(sorted(whole, key=lambda x: (x.index > s.index, abs(x.index - s.index)))
                      [:MAX_NEAR], key=lambda x: x.index)
        places = [p for p in self.places if s.cells[p].kind == "number"][:MAX_NEAR]
        found = []
        for i in range(len(near)):
            sums = _Sums(self, places)
            for j in range(i, len(near)):
                sums.add(near[j])
                if j > i and sums.may_give(s):
                    found.append(near[i:j + 1])
        found.sort(key=len, reverse=True)
        proven = (x for x in ([averages] if len(averages) > 1 else []) + found
                  if self._proof(s, x))
        return list(islice(proven, 2))

    def _span(self, s: Strip, members: Sequence[Strip]) -> str:
        first, last = members[0].index, members[-1].index
        between = [x for x in self.strips if first <= x.index <= last and x.role == "data"]
        names = [self._name(x, self.m.table.headers[x.index] if self.axis == "column"
                            else row_name(self.m, x)) for x in members]
        if between == list(members) and len(members) > 2:
            names = [names[0] + _SPAN + names[-1]]
        return '--average "%s=%s"' % (self._name(s, s.label), ",".join(names))

    def _name(self, s: Strip, name: str, meant: Sequence[Strip] = ()) -> str:
        """The name for an option, or "line 7" where the name would hit other lines than meant."""
        if not self.named:
            for x in self.strips:
                for form in x.names:
                    self.named.setdefault(form, []).append(x)
        hits = {x.index for x in self.named.get(words.tidy(name.strip()), [])}
        if hits and hits <= {x.index for x in meant or [s]} and _PLAIN_NAME.match(name) \
                and _SPAN not in name and all(" " <= c <= "~" for c in name):
            return name
        return "line %d" % s.line if self.axis == "row" else "column %d" % (s.index + 1)


def find(m: Model, spans: "Spans") -> Tuple[List[Line], List[Open]]:
    """The averages of a table: rows first, as they are no data for the columns."""
    lines, asked = [], []
    for axis in ("row", "column"):
        placer = _Placer(m, axis, spans)
        lines += placer.lines
        groups: Dict[str, List[Tuple[Strip, List[_Set]]]] = {}
        for s, fits in placer.open:
            groups.setdefault(words.core(s.label), []).append((s, fits))
        for k, same in enumerate(groups.values()):
            asked.append(placer.question(same, k < MAX_HINTS))
        _note(m, placer)
        m.empty = [c for c in m.columns if not any(r.cells[c].kind == "number" for r in m.data)]
    return lines, asked


def _note(m: Model, placer: _Placer) -> None:
    """Name the lines that were read against their label, and those that no average covers."""
    notes = m.table.notes
    named = "line %d (%s)" if placer.axis == "row" else "column %d (%s)"
    told = [named % (s.line or s.index + 1, words.clip(s.label)) for s in placer.strips
            if s.role == "average" and s.index not in placer.stated and not words.stat_of(s.label)
            and not s.ruled]
    if told:
        notes.append("%s: the mean of the %ss before it in every complete place, so read as an "
                     "average" % (words.few(told), placer.axis))
    covered = {i for ln in placer.lines for i in ln.covers}
    data = [named % (s.line or s.index + 1, words.clip(s.label)) for s in placer.strips
            if s.role == "data" and not s.ruled and s.index in covered
            and words.stat_of(s.label) in SUMS + ("other", "count") * (placer.axis == "row")]
    if data:
        notes.append("%s: read as data, because an average covers it" % words.few(data))
    if not placer.lines:
        return
    if placer.axis == "column":
        for ln in placer.lines:
            others = [m.table.headers[c] for c in m.plain
                      if c not in ln.covers and c not in m.empty]
            if others:
                notes.append("%s is taken over %s; not over %s" % (
                    ln.label, words.few(ln.items, 5), words.few(others, 5)))
        return
    left = ["line %d (%s)" % (s.line, row_name(m, s)) for s in placer.strips
            if s.role == "data" and s.index not in covered]
    if left:
        notes.append("no average row covers " + words.few(left))


# ------------------------------------------------------------------ --average

class Spans:
    """The --average options: NAME=FIRST..LAST or NAME=A,B,C, for rows and columns."""

    def __init__(self, specs: Sequence[str]) -> None:
        self.specs = list(specs)
        self.met: Set[str] = set()
        self.changed: Set[str] = set()
        self.by_line: Dict[Tuple[str, int], str] = {}     # of the table at hand
        for spec in specs:
            if not any(left.strip() and right.strip(" ,.") for left, right in _splits(spec)):
                raise Refused('--average "%s": write NAME=FIRST..LAST or NAME=A,B,C' % spec)

    def averages(self) -> Set[str]:
        """What may name a row or column as an average."""
        return {words.tidy(left.strip()) for spec in self.specs for left, _ in _splits(spec)}

    def of(self, strips: Sequence[Strip], axis: str) -> Dict[int, List[Strip]]:
        """The lines that an option speaks of, each with the lines it covers."""
        out: Dict[int, List[Strip]] = {}
        for spec in self.specs:
            for left, right in _splits(spec):
                hits = [s for s in strips if words.tidy(left.strip()) in s.names]
                if not hits:
                    continue
                self.met.add(spec)
                for s in hits:
                    if s.index in out:
                        raise Refused('two --average options speak of "%s"' % s.label)
                    out[s.index] = self._members(spec, right, s, strips, axis)
                    self.by_line[axis, s.index] = spec
                    s.label = s.label if s.is_candidate or axis == "column" else left.strip()
                break
        return out

    def used(self, s: Strip, axis: str, changes: bool) -> None:
        if changes:
            self.changed.add(self.by_line[axis, s.index])

    def _members(self, spec: str, right: str, s: Strip, strips: Sequence[Strip], axis: str
                 ) -> List[Strip]:
        def named(name: str, near: Strip, above: bool) -> Strip:
            """The nearest line of this name, as a name may stand in every group of a table."""
            hits = [x for x in strips if words.tidy(name.strip()) in x.names and x is not s]
            before = [x for x in hits if x.index <= near.index]
            if not hits or above and not before:
                raise Refused('--average "%s": no %s%s is named "%s"' % (
                    spec, axis, " before the last one" if hits else "", name.strip()),
                    "write the name exactly as in the file, or as %s 7" % (
                        "line" if axis == "row" else "column"))
            return before[-1] if before else hits[0]

        first, dots, last = right.partition(_SPAN)
        if not dots:
            return sorted({x.index: x for x in (named(n, s, False) for n in right.split(","))}
                          .values(), key=lambda x: x.index)
        end = named(last, s, False)
        start = named(first, end, True)
        return [x for x in strips if x is start or x is end
                or start.index < x.index < end.index and x.role == "data"]   # and no summaries


def _splits(spec: str) -> List[Tuple[str, str]]:
    """Every way to cut it at an equal sign, as a label such as "mean (n=7)" holds one."""
    return [(spec[:i], spec[i + 1:]) for i, c in enumerate(spec) if c == "="]


# ------------------------------------------------------------------ claims

class Claim(NamedTuple):
    stat: str
    column: str
    number: Number
    text: str


def split_claim(spec: str, comma: Optional[bool] = None) -> Claim:
    """comma: are the numbers of the file written with a decimal comma? None: not yet known."""
    left, _, value = spec.rpartition("=")
    stat, colon, column = left.partition(":")
    if not colon or stat not in CLAIM_STATS:
        stat, column = "mean", left
    if not column:
        raise Refused('--claim "%s": write STAT:COLUMN=NUMBER, for example mean:score=71.3' % spec)
    with_comma = "," in value and (comma or comma is None and parse(value) is None)
    number = parse(value, with_comma)
    if number is None:
        raise Refused('--claim "%s": "%s" is not a number%s' % (
            spec, value.strip(), " with a decimal point, as the file has them"
            if comma is False and parse(value, True) else ""))
    if stat == "count" and (number.value.denominator != 1 or number.digits < 0 or number.percent):
        raise Refused('--claim "%s": a count is a whole number' % spec)
    return Claim(stat, column, number, value.strip())


def as_number(c: Cell) -> Cell:
    """true counts as 1 and false as 0, only where a rate is asked for."""
    if c.kind != "bool":
        return c
    return Cell(c.text, "number", Number(int(c.text.lower() == "true"), 0), reason=c.reason)


def add_claims(m: Model, claims: Sequence[str], lines: List[Line]) -> Counts:
    """Each claim becomes a line of its own. Returns the claimed counts."""
    counts: Counts = {}
    for spec in claims:
        claim = split_claim(spec, m.table.comma)
        c = column_named(m.table, claim.column, "--claim")
        if c in m.unread:
            continue                                # reported as BLK-000
        allowed = {"rate": m.bools, "count": m.numbers + m.bools}.get(claim.stat, m.numbers)
        if c not in allowed:
            raise Refused('--claim "%s": column %s does not hold %s%s' % (
                spec, claim.column, "true and false" if claim.stat == "rate" else "numbers",
                "; for a share of true, claim rate:%s" % claim.column if c in m.bools else ""))
        if claim.stat == "count":
            counts.setdefault(c, []).append(int(claim.number.value))
            continue
        cells, needed = [r.cells[c] for r in m.data], m.plain
        if claim.stat == "rate":
            cells, needed = [as_number(x) for x in cells], [c]
        whole = [all(r.cells[k].kind in ("number", "bool") for k in needed) for r in m.data]
        e = readings.explain(Entry(claim.column, claim.text, claim.number, cells, 0, at=c), whole,
                             claim.stat, claim=True)
        lines.append(Line("claim", "claim", claim.stat, "all rows",
                          [row_name(m, r) for r in m.data], [e]))
    return counts
