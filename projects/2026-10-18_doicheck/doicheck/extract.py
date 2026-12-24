"""Find identifiers in running text.

A number with a dot and a slash is usually not a DOI: version ranges,
network ranges, ratios and section numbers look the same. This module
therefore picks up an identifier only where the text announces one ("doi:",
a doi.org link, "arXiv", "ORCID", "ISBN"), takes the whole token whether it
looks right or not, and leaves the verdict to ``identifiers``. The one
exception is an unannounced "10.<4 to 9 digits>/...", the pattern that
Crossref publishes for matching DOIs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterator


@dataclass(frozen=True)
class Token:
    """One identifier found in a line of text.

    ``text`` is the identifier to validate. ``written`` is the same token as
    it stands in the line, which differs where the slash is escaped.
    ``marked`` is False for a DOI that nothing announces. ``elided`` is True
    when the author left the rest out on purpose ("10.1234/...").
    """

    text: str
    written: str
    marked: bool = True
    elided: bool = False


_TOKEN = r"[^\s\"'{}<>]+"

_DOI_BARE_RE = re.compile(
    r"(?<![\w./-])10\.\d{4,9}(?:\.\d+)*/" + _TOKEN, re.ASCII,
)
# The lookahead keeps prose such as "DOI: n/a" out. Because it consumes
# nothing, the second marker in "doi: https://doi.org/10.1234/x" is seen too.
_DOI_STRONG_RE = re.compile(
    r"(?:\bdoi:\s*|(?:dx\.)?doi\.org/|\\doi\{)"
    r"(?=\d+\.\d)(?P<token>" + _TOKEN + ")",
    re.ASCII | re.IGNORECASE,
)
# The bare word is a weaker sign ("DOI 2.0 standard"): a slash is needed.
_DOI_WEAK_RE = re.compile(
    r"\bDOI\s+(?=\d+\.\d)(?P<token>" + _TOKEN + ")",
    re.ASCII | re.IGNORECASE,
)

_ARXIV_COLON_RE = re.compile(
    r"\barXiv:\s*([^\s\"'{}<>,;()\[\]]+)", re.ASCII | re.IGNORECASE,
)
_ARXIV_SPACE_RE = re.compile(
    r"\barXiv\s+(\d{4}\.\d{3,}(?:v\d+)?)(?!\w)", re.ASCII | re.IGNORECASE,
)
_ARXIV_URL_RE = re.compile(
    r"arxiv\.org/(?:abs|pdf|html)/([^\s\"'{}<>,;()\[\]?#]+)",
    re.ASCII | re.IGNORECASE,
)
# What an arXiv number looks like, right or wrong. Anything else after a
# marker ("arXiv:cs.CL", "arXiv:YYMM.NNNNN") is prose.
_ARXIV_NUMBER_RE = re.compile(
    r"(?:\d+\.\d+|[a-z-]+(?:\.[A-Za-z-]+)?/\d+)(?:v\d+)?", re.ASCII,
)

_ORCID_RE = re.compile(
    r"(?P<marker>orcid\.org/|\bORCID(?:\s+iD)?[:\s]+)(?P<token>[\dXx-]{8,})",
    re.ASCII | re.IGNORECASE,
)

_ISBN_RE = re.compile(
    r"\bISBN(?:-1[03])?[:\s]+([\dXx\- ]{10,20})", re.ASCII,
)

_TRAILING = ".,;:!?*`"
# The first slash of a DOI as links, LaTeX and JSON write it: "%2F", "\%2F"
# and "\/".
_SLASH_RE = re.compile(r"\\?(?:%2F|/)", re.IGNORECASE)
# "10.1234/{suffix}" and "10.1234/<suffix>" are templates.
_PLACEHOLDER_RE = re.compile(r"\{|<\w")


def clean_token(token: str) -> str:
    """Drop the punctuation of the surrounding sentence from the end.

    A closing bracket goes only when the token holds more closing than
    opening brackets of its kind, because a DOI may contain brackets.
    """
    surplus = {
        ")": token.count(")") - token.count("("),
        "]": token.count("]") - token.count("["),
    }
    end = len(token)
    while end:
        ch = token[end - 1]
        if surplus.get(ch, 0) > 0:
            surplus[ch] -= 1
        elif ch not in _TRAILING:
            break
        end -= 1
    return token[:end]


def _is_elided(token: str) -> bool:
    """Does ``token`` end in an ellipsis, apart from closing punctuation?"""
    return "..." in token[len(token.rstrip(_TRAILING + ")]")):]


def find_dois(line: str) -> Iterator[Token]:
    """Yield the DOIs in ``line``, the announced ones first."""
    starts = set()
    for pattern in (_DOI_STRONG_RE, _DOI_WEAK_RE):
        for m in pattern.finditer(line):
            raw = m.group("token")
            written = clean_token(raw)
            text = _SLASH_RE.sub("/", written, count=1)
            if pattern is _DOI_WEAK_RE and "/" not in text:
                continue
            starts.add(m.start("token"))
            yield Token(
                text, written,
                elided=(_is_elided(raw)
                        or bool(_PLACEHOLDER_RE.match(line, m.end()))),
            )
    for m in _DOI_BARE_RE.finditer(line):
        if m.start() not in starts:
            text = clean_token(m.group(0))
            yield Token(text, text, marked=False)


def find_arxiv_ids(line: str) -> Iterator[Token]:
    """Yield everything that is announced as an arXiv number."""
    for pattern in (_ARXIV_COLON_RE, _ARXIV_SPACE_RE, _ARXIV_URL_RE):
        for m in pattern.finditer(line):
            text = clean_token(m.group(1))
            if pattern is _ARXIV_URL_RE and text.lower().endswith(".pdf"):
                text = text[:-4]
            if _ARXIV_NUMBER_RE.fullmatch(text):
                yield Token(
                    text, text,
                    elided=(_is_elided(m.group(1))
                            or line.startswith("...", m.end())),
                )


def find_orcids(line: str) -> Iterator[Token]:
    """Yield everything that is announced as an ORCID iD."""
    for m in _ORCID_RE.finditer(line):
        text = m.group("token").rstrip("-")
        digits = text.upper().replace("-", "")
        if digits.count("X") > 1:
            continue  # A template such as 0000-000X-XXXX-XXXX.
        if m.group("marker")[-1].isspace() and ":" not in m.group("marker") \
                and len(digits) <= 8:
            continue  # "ORCID 2012-10-16": a date or a range of years.
        yield Token(text, text)


def find_isbns(line: str) -> Iterator[Token]:
    """Yield everything that is announced as an ISBN."""
    for m in _ISBN_RE.finditer(line):
        text = m.group(1).strip()
        if any(ch.isdigit() for ch in text):  # not "| ISBN          |"
            yield Token(text, text)


__all__ = [
    "Token",
    "clean_token",
    "find_dois",
    "find_arxiv_ids",
    "find_orcids",
    "find_isbns",
]
