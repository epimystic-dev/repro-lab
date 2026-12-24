"""The arithmetic: what an average would be under each reading of the gaps and zeros."""
from __future__ import annotations

from collections import Counter
from fractions import Fraction
from itertools import combinations
from math import isqrt
from typing import Callable, Dict, List, NamedTuple, Sequence

from .model import Cell, Entry, Reading
from .numerals import aligned

LEFT_OUT = "left out"
WITH_CODES = "codes counted as numbers"
AS_ZERO = "counted as 0"
SOME_ZERO = "some counted as 0"
NO_ZEROS = "zeros left out"
COMPLETE = "complete rows only"
CODEBOOK = "as the codebook says"
EXACT_UP_TO = 10            # whole numbers up to this size are outcomes, ratings or small counts
MAX_KINDS = 4               # with more kinds of gap, "some counted as 0" is not tried


# Each takes whole numbers and the unit they are counted in.

def _mean(values: Sequence[int], unit: int) -> Fraction:
    return Fraction(sum(values), len(values) * unit)


def _median(values: Sequence[int], unit: int) -> Fraction:
    ordered, middle = sorted(values), len(values) // 2
    return Fraction(ordered[middle] + ordered[-middle - 1], 2 * unit)


def _total(values: Sequence[int], unit: int) -> Fraction:
    return Fraction(sum(values), unit)


STATS: Dict[str, Callable[[Sequence[int], int], Fraction]] = {
    "mean": _mean, "rate": _mean, "median": _median, "total": _total}


def kind_of(c: Cell) -> str:
    """The key by which gaps are told apart: the reason if one is given, else the mark."""
    return c.reason or c.mark


def readings(cells: Sequence[Cell], complete: Sequence[bool], stat: str) -> List[Reading]:
    """complete says for each cell whether its row is without any gap."""
    shown = [k for k, c in enumerate(cells) if c.kind == "number"]
    values, places = aligned([cells[k].number for k in shown])
    unit = 10 ** places
    numbers = [v for k, v in zip(shown, values) if not cells[k].code]
    codes = [v for k, v in zip(shown, values) if cells[k].code]
    whole = [v for k, v in zip(shown, values) if not cells[k].code and complete[k]]
    gaps = [c for c in cells if c.kind == "gap"]
    kinds = Counter(map(kind_of, gaps))
    ruled = Counter(kind_of(c) for c in gaps if c.state == "counts-as-zero")
    out: List[Reading] = []

    def add(name: str, chosen: List[int], zeros: int = 0, zeroed: Sequence[str] = ()) -> None:
        if chosen or zeros:
            out.append(Reading(name, STATS[stat](chosen + [0] * zeros, unit),
                               len(chosen) + zeros, tuple(zeroed)))

    add(LEFT_OUT, numbers)
    if codes:
        add(WITH_CODES, numbers + codes)
    if gaps:
        add(AS_ZERO, numbers, len(gaps), sorted(kinds))
    if 2 <= len(kinds) <= MAX_KINDS:
        for size in range(1, len(kinds)):
            for some in combinations(sorted(kinds), size):
                add(SOME_ZERO, numbers, sum(kinds[k] for k in some), some)
    if 0 in numbers:
        add(NO_ZEROS, [v for v in numbers if v])
    if 2 <= len(whole) < len(numbers):
        add(COMPLETE, whole)
    if ruled:
        add(CODEBOOK, numbers, sum(ruled.values()), sorted(ruled))
    return out


class Covered(NamedTuple):
    """What has to be known about a set of cells to compare a printed number with it."""
    readings: List[Reading]
    count: int                      # numbers that are no codes
    lowest: Fraction
    highest: Fraction
    finest: int                     # the largest number of decimals
    own: Dict[int, int]             # how many numbers were rounded to so many decimals
    percents: int                   # how many of the numbers carry a %
    clean: bool                     # no gap, no zero and no code among the cells


def study(cells: Sequence[Cell], complete: Sequence[bool], stat: str) -> Covered:
    numbers = [c.number for c in cells if c.kind == "number" and not c.code]
    values, places = aligned(numbers)
    unit = 10 ** places
    own = Counter(n.decimals for n in numbers if n.decimals or abs(n.digits) > EXACT_UP_TO)
    return Covered(readings(cells, complete, stat), len(numbers),
                   Fraction(min(values, default=0), unit), Fraction(max(values, default=0), unit),
                   places, own, sum(n.percent for n in numbers),
                   len(numbers) == len(cells) and all(n.digits for n in numbers))


def explain(entry: Entry, complete: Sequence[bool], stat: str, claim: bool = False) -> Entry:
    """Fill in the readings of an entry and those of them that give the printed number."""
    return compare(entry, study(entry.cells, complete, stat), stat, claim)


def compare(entry: Entry, covered: Covered, stat: str, claim: bool = False) -> Entry:
    """A reading fits when it lies within half a unit of the last printed digit, plus what
    rounding the printed cells can have added. Nothing nearer is demanded, so the true reading
    of an average is never ruled out; nothing further is accepted.
    """
    printed, target, decimals = entry.printed, entry.printed.value, entry.printed.decimals
    if stat != "total" and covered.count:
        if not covered.percents and 0 <= covered.lowest and covered.highest <= 1:
            if printed.percent or (claim and target > 1):
                entry.scale = 100                   # shares against a percentage
        elif (covered.percents == covered.count and covered.highest > 1
              and not printed.percent and 0 <= target <= 1):
            target, decimals = target * 100, max(0, decimals - 2)
    entry.readings, entry.target, entry.clean = covered.readings, target, covered.clean
    if covered.count:
        entry.lowest, entry.highest = covered.lowest, covered.highest

    def fitting(largest: Fraction, together: Fraction) -> List[Reading]:
        """largest: how far one cell may be off; together: all of them."""
        reach = {r.used: largest if stat == "median" else together if stat == "total" else
                 min(largest, together / r.used) for r in covered.readings}
        return [r for r in covered.readings if abs(r.value * entry.scale - target)
                <= _half_unit(decimals) + reach[r.used] * entry.scale]

    n, half = covered.count, _half_unit(covered.finest)
    if covered.finest == 0 and max(-covered.lowest, covered.highest) <= EXACT_UP_TO:
        half = Fraction(0)
    # The roundings under a total do not all go the same way: together they are taken to stay
    # within some four standard deviations.
    entry.fits = fitting(half, half * (min(n, isqrt(6 * n)) if stat == "total" else n))
    entry.slack = _half_unit(decimals) + half * entry.scale
    if not entry.fits and set(covered.own) - {covered.finest}:
        entry.fits = fitting(_half_unit(min(covered.own)),      # some are rounded more than others
                             sum((_half_unit(d) * k for d, k in covered.own.items()), Fraction(0)))
    return entry


def _half_unit(decimals: int) -> Fraction:
    return Fraction(1, 2 * 10 ** decimals)
