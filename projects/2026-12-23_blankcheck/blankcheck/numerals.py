"""How a number is written, and nothing more generous than that."""
from __future__ import annotations

import re
from fractions import Fraction
from functools import lru_cache
from typing import List, Optional, Sequence, Tuple

from .model import Number

_PLAIN = re.compile(r"([+-]?)([0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE]([+-]?[0-9]{1,3}))?\Z")
_COMMA_GROUPS = re.compile(r"[+-]?[1-9][0-9]{0,2}(?:,[0-9]{3})+(?:\.[0-9]+)?\Z")
_POINT_GROUPS = re.compile(r"[+-]?[1-9][0-9]{0,2}(?:\.[0-9]{3})+(?:,[0-9]+)?\Z")
_NOTE_MARK = re.compile(r"(?:\*{1,3}|[\u2020\u2021])\Z")
_EMPHASIS = [(s, s) for s in ("***", "**", "__", "*", "_")] + [
    ("<%s>" % tag, "</%s>" % tag) for tag in ("b", "strong", "i", "em", "u")] + [
    ("\\%s{" % name, "}") for name in ("textbf", "mathbf", "textit", "emph", "underline")]
_PLUS_MINUS = re.compile(r"(?:\+-|\+/-|\u00b1)[ ]*(?=[0-9.])")
_INSIDE = (r"(?:\+-|\+/-|[+\u2212\u00b1-])?[ ]?(?:[0-9]+(?:[.,][0-9]+)?|\.[0-9]+)[ ]?%?"
           r"(?:[ ]?(?:,|;|-|\u2013|to)[ ]?[+\u2212-]?(?:[0-9]+(?:[.,][0-9]+)?|\.[0-9]+)[ ]?%?)?")
_BRACKET = re.compile(r"[ ]?(?:\(%s\)|\[%s\]|\([nN][ ]?=[ ]?[0-9]+\))\Z" % (_INSIDE, _INSIDE))
_COUNT = re.compile(r"\([nN][ ]?=[ ]?([0-9]{1,15})\)")
MAX_LENGTH = 60
MAX_EXPONENT = 308
MAX_SHOWN = 6


@lru_cache(maxsize=65536)           # large tables repeat the same few thousand numbers
def parse(text: str, comma: bool = False) -> Optional[Number]:
    """Read one number, or return None. comma: the decimal sign is a comma.

    Emphasis around the number is taken off: **71.3**. A spread, share, interval or count behind
    it is ignored: 71.3 +- 0.5, 54.2 (10.1), 61.0 (n=3).
    """
    t = text.strip()
    if not t or len(t) > MAX_LENGTH:
        return None
    if t[0] == "\u2212":
        t = "-" + t[1:]
    t = bare(t)
    bracket = _BRACKET.search(t)
    if bracket and bracket.start() > 0:
        t = bare(t[:bracket.start()])
    spread = _PLUS_MINUS.search(t)
    if spread and spread.start() > 0:
        if parse(t[spread.end():], comma) is None:
            return None
        t = bare(t[:spread.start()])
    percent = t.endswith("%")
    if percent:
        t = t[:-1].rstrip(" ")
    if comma:
        if _POINT_GROUPS.match(t):
            t = t.replace(".", "")
        elif "." in t:
            return None
        t = t.replace(",", ".")
    elif _COMMA_GROUPS.match(t):
        t = t.replace(",", "")
    m = _PLAIN.match(t)
    if m is None:
        return None
    sign, digits, exponent = m.groups()
    power = int(exponent) if exponent else 0
    if abs(power) > MAX_EXPONENT:
        return None
    whole, _, fraction = digits.partition(".")
    decimals = len(fraction) - power
    value = int(whole + fraction) * 10 ** max(0, -decimals)
    return Number(-value if sign == "-" else value, max(0, decimals), percent)


def bare(text: str) -> str:
    """Without emphasis around it, and without the stars or the dagger of a footnote behind it."""
    t = _NOTE_MARK.sub("", _plain_face(text)).rstrip(" ")
    return _plain_face(t)


def _plain_face(text: str) -> str:
    t, found = text.strip(" "), True
    while found:
        found = False
        for left, right in _EMPHASIS:
            if t.startswith(left) and t.endswith(right) and len(t) > len(left) + len(right):
                t, found = t[len(left):-len(right)].strip(" "), True
    return t


def stated_count(text: str) -> Optional[int]:
    """The 3 of "61.0 (n=3)"."""
    m = _COUNT.search(text)
    return int(m.group(1)) if m else None


def is_limit(text: str) -> bool:
    """A bound such as <0.05: something was measured, but no number came out."""
    t = text.strip()
    if t[:1] not in ("<", ">", "\u2264", "\u2265"):
        return False
    t = t[1:].lstrip("= ")
    return parse(t) is not None or parse(t, True) is not None


def aligned(numbers: Sequence[Number]) -> Tuple[List[int], int]:
    """The numbers as whole multiples of the finest decimal place among them, and that place.

    Adding whole numbers is far quicker than adding fractions, and just as exact.
    """
    places = max((n.decimals for n in numbers), default=0)
    return [n.digits * 10 ** (places - n.decimals) for n in numbers], places


def show(value: Fraction, decimals: int) -> str:
    """Round half to even and write with a fixed number of decimals, at most six."""
    decimals = min(max(decimals, 0), MAX_SHOWN)
    scaled = abs(value) * 10 ** decimals
    n, rest = divmod(scaled.numerator, scaled.denominator)
    twice = 2 * rest
    if twice > scaled.denominator or (twice == scaled.denominator and n % 2):
        n += 1
    s = str(n).rjust(decimals + 1, "0")
    if decimals:
        s = s[:-decimals] + "." + s[-decimals:]
    return ("-" if value < 0 and n else "") + s
