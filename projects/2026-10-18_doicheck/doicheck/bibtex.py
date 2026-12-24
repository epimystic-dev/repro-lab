"""Minimal, standards-paraphrased BibTeX parser and hygiene helpers.

The parser is intentionally forgiving - it treats a BibTeX file as a
stream of @type{key, field = value, ...} entries and does not validate
LaTeX macros. The purpose is to find structural defects (missing required
fields, duplicate keys, unbalanced braces inside field values, empty
values, future year) that already fire inside the author's own file,
regardless of whether the entries later resolve.

Reference (public): the BibTeX user's guide (bibtex-style.pdf, Oren
Patashnik 1988, public domain) names the "required" and "optional" fields
per entry type. The required-field table below paraphrases that document.

The same guide reserves three pseudo-entry commands that share the
``@type{...}`` syntactic shell but are NOT bibliographic records:
``@string{abbr = "..."}`` defines a macro, ``@preamble{"..."}`` injects
LaTeX into the style file, and ``@comment{...}`` is a block comment.
Their bodies are not ``key, field = value, ...`` payloads, so they are
recognised by name and skipped by ``parse_bibtex`` rather than being
mis-parsed as entries with a bogus cite key.

The guide also defines the ``#`` concatenation operator: a field value
may be a sequence of quoted strings, braced strings, and macro names
joined by ``#`` (e.g. ``journal = jcacm # " Letters"``). The parser
consumes the tail of a concatenated value so that the comma separating
this field from the next is not hidden behind an unread ``#`` - without
this, every subsequent field in the entry would be silently dropped by
the enclosing field-name scanner.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, FrozenSet, Iterable, List, Optional, Tuple


# Required-field table per BibTeX entry type. Alternatives are a tuple;
# "any one of" satisfies the requirement.
#
# Paraphrased from BibTeX user guide section "Entry types" (public). Where
# biblatex has a name of its own for a field, it stands second: "date" for
# year, "journaltitle" for journal, "institution" for school.
REQUIRED_FIELDS: Dict[str, Tuple[Tuple[str, ...], ...]] = {
    "article":        (("author",), ("title",),
                       ("journal", "journaltitle"), ("year", "date")),
    "book":           (("author", "editor"), ("title",),
                       ("publisher",), ("year", "date")),
    "booklet":        (("title",),),
    "inbook":         (("author", "editor"), ("title",),
                       ("chapter", "pages"), ("publisher",),
                       ("year", "date")),
    "incollection":   (("author",), ("title",), ("booktitle",),
                       ("publisher",), ("year", "date")),
    "inproceedings":  (("author",), ("title",), ("booktitle",),
                       ("year", "date")),
    "conference":     (("author",), ("title",), ("booktitle",),
                       ("year", "date")),
    "manual":         (("title",),),
    "mastersthesis":  (("author",), ("title",), ("school", "institution"),
                       ("year", "date")),
    "misc":           (),
    "phdthesis":      (("author",), ("title",), ("school", "institution"),
                       ("year", "date")),
    "proceedings":    (("title",), ("year", "date")),
    "techreport":     (("author",), ("title",), ("institution",),
                       ("year", "date")),
    "unpublished":    (("author",), ("title",), ("note",)),
}


@dataclass
class BibEntry:
    """One @type{key, ...} entry."""

    entry_type: str
    key: str
    fields: Dict[str, str] = field(default_factory=dict)
    line: int = 0
    field_lines: Dict[str, int] = field(default_factory=dict)
    # Line on which each value ends; field_lines has the line of its name.
    field_end_lines: Dict[str, int] = field(default_factory=dict)
    unbalanced_fields: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Parser - a small state machine. Not a general LaTeX parser.
# ---------------------------------------------------------------------------

_ENTRY_HEAD_RE = re.compile(r"@([A-Za-z]+)\s*[\{\(]\s*", re.MULTILINE)

# BibTeX pseudo-entry commands per the user's guide: they share the
# @type{...} shell but their bodies are macro definitions, LaTeX
# preamble text, or free-form comments - never cite-key payloads - so
# the parser consumes their span and moves on without emitting an
# entry.
_PSEUDO_ENTRY_TYPES = frozenset(("string", "preamble", "comment"))

# Outside a bibliography "@word{" or "@word(" is often something else, such as
# "@param {string} name", "@media (width > 600px)" or "@dataclass(frozen=True)".
# There a type that is not in REQUIRED_FIELDS has to look like an entry: in
# braces, with a key, a comma and a field. A key may hold parentheses and an
# apostrophe, as in "S0140-6736(20)30183-5", but not begin with one.
_KEY_AND_FIELD_RE = re.compile(
    r"\s*[^\s,={}()\"'][^\s,={}\"]*\s*,\s*[A-Za-z][\w:+-]*\s*=")


def is_bibliography(path: str) -> bool:
    return path.lower().endswith((".bib", ".bibtex"))


def _skip_to_entry(text: str, pos: int) -> Optional[int]:
    """Advance to the next '@type{' header or return None at EOF."""
    while pos < len(text):
        ch = text[pos]
        if ch == "%":
            # Line comment - skip to end of line.
            nl = text.find("\n", pos)
            pos = len(text) if nl < 0 else nl + 1
            continue
        if ch == "@":
            return pos
        pos += 1
    return None


def _line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _read_balanced(text: str, pos: int, open_ch: str, close_ch: str
                   ) -> Tuple[Optional[str], int, bool]:
    """Read a balanced {...} or (...) span starting at ``pos`` which points
    AT the opening character. Returns (span_without_outer, pos_after,
    balanced_ok).

    If the span is unterminated we still return what we have and
    ``balanced_ok=False``.
    """
    if text[pos] != open_ch:
        return None, pos, False
    depth = 1
    start = pos + 1
    i = start
    n = len(text)
    while i < n:
        c = text[i]
        if c == "\\" and i + 1 < n:
            # Skip the escaped char.
            i += 2
            continue
        if c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return text[start:i], i + 1, True
        i += 1
    return text[start:], n, False


def _braces_balanced(value: str) -> bool:
    """Does the field value have balanced braces when backslashes do not
    protect brace characters? BibTeX itself requires balance after a
    one-level nesting of \\{ \\} escapes, so we conservatively ignore
    anything preceded by a backslash.
    """
    depth = 0
    i = 0
    n = len(value)
    while i < n:
        c = value[i]
        if c == "\\" and i + 1 < n:
            i += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth < 0:
                return False
        i += 1
    return depth == 0


def _consume_concat(
    text: str, i: int, n: int, name: str,
    fields: Dict[str, str], unbalanced: List[str],
) -> int:
    """Consume ``# <component>`` concatenation parts following a value.

    BibTeX allows a field value to be a sequence of quoted strings,
    braced strings, and macro names joined by ``#`` (BibTeX user's guide,
    "Concatenation of strings"). If the tail is not consumed, the next
    ``#`` sits between the closing quote/brace of the first component
    and the comma that separates this field from the next; the enclosing
    field-name scanner treats the ``#`` as a non-identifier and breaks
    the field loop, silently dropping every remaining field in the entry.

    String components (quoted or braced) have their inner text appended
    to the field value; macro names are appended verbatim because this
    is a hygiene linter and does not resolve macros. Brace imbalance in
    any concatenated component flags the field, matching the first-
    component behavior.
    """
    j = i
    while j < n and text[j] in " \t\r\n":
        j += 1
    while j < n and text[j] == "#":
        i = j + 1
        while i < n and text[i] in " \t\r\n":
            i += 1
        if i >= n:
            break
        if text[i] == "{":
            extra, i, ok = _read_balanced(text, i, "{", "}")
            if extra is None:
                break
            if (not ok or not _braces_balanced(extra)) \
                    and name not in unbalanced:
                unbalanced.append(name)
            fields[name] = fields.get(name, "") + extra
        elif text[i] == '"':
            start = i + 1
            i += 1
            while i < n and text[i] != '"':
                if text[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                i += 1
            extra = text[start:i]
            if i < n:
                i += 1
            if not _braces_balanced(extra) and name not in unbalanced:
                unbalanced.append(name)
            fields[name] = fields.get(name, "") + extra
        else:
            # Macro name or bare identifier.
            start = i
            while i < n and (text[i].isalnum() or text[i] in "-_"):
                i += 1
            if i == start:
                # Unexpected non-component after '#'; stop to recover
                # rather than loop forever on an unknown token.
                break
            fields[name] = fields.get(name, "") + text[start:i]
        j = i
        while j < n and text[j] in " \t\r\n":
            j += 1
    return i


def _parse_fields(
    body: str, body_start_line: int,
) -> Tuple[str, Dict[str, str], Dict[str, int], Dict[str, int], List[str]]:
    """Parse the inside of an entry. The first token up to the first comma
    is the citation key. Returns (key, fields, field_line_map,
    field_end_line_map, unbalanced_field_names).
    """
    key, _, rest = body.partition(",")
    # The key may stand on a line of its own below the opening brace.
    body_start_line += key.count("\n")
    key = key.strip()
    fields: Dict[str, str] = {}
    field_lines: Dict[str, int] = {}
    field_end_lines: Dict[str, int] = {}
    unbalanced: List[str] = []
    i = 0
    text = rest
    n = len(text)
    while i < n:
        # Skip whitespace and comments.
        while i < n and text[i] in " \t\r\n":
            i += 1
        if i >= n:
            break
        # Read field name.
        name_start = i
        while i < n and (text[i].isalnum() or text[i] in "-_"):
            i += 1
        name = text[name_start:i].strip().lower()
        if not name:
            break
        # Skip to "=".
        while i < n and text[i] in " \t\r\n":
            i += 1
        if i >= n or text[i] != "=":
            break
        i += 1
        while i < n and text[i] in " \t\r\n":
            i += 1
        if i >= n:
            break
        # Read value: {...}, "..." or a bare word up to ",".
        line_here = body_start_line + text.count("\n", 0, name_start)
        if text[i] == "{":
            val, i, ok = _read_balanced(text, i, "{", "}")
            if val is None:
                break
            if not ok or not _braces_balanced(val):
                unbalanced.append(name)
            fields[name] = val
            field_lines[name] = line_here
            i = _consume_concat(text, i, n, name, fields, unbalanced)
        elif text[i] == '"':
            start = i + 1
            i += 1
            while i < n and text[i] != '"':
                if text[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                i += 1
            val = text[start:i]
            if i < n:
                i += 1
            fields[name] = val
            field_lines[name] = line_here
            if not _braces_balanced(val):
                unbalanced.append(name)
            i = _consume_concat(text, i, n, name, fields, unbalanced)
        else:
            start = i
            while i < n and text[i] not in ",\n":
                i += 1
            fields[name] = text[start:i].strip()
            field_lines[name] = line_here
        field_end_lines[name] = body_start_line + text.count("\n", 0, i)
        # Skip comma and whitespace.
        while i < n and text[i] in " \t\r\n,":
            i += 1
    return key, fields, field_lines, field_end_lines, unbalanced


def parse_bibtex(text: str, bibliography: bool = True) -> List[BibEntry]:
    """Walk ``text`` and return the entries it contains, in document order.

    Unparseable regions are skipped silently - the aim is lint, not strict
    syntax validation. ``bibliography`` is False for a document that may
    hold program code as well; see _KEY_AND_FIELD_RE.
    """
    entries: List[BibEntry] = []
    pos = 0
    n = len(text)
    while pos < n:
        p = _skip_to_entry(text, pos)
        if p is None:
            break
        m = _ENTRY_HEAD_RE.match(text, p)
        if not m:
            pos = p + 1
            continue
        etype = m.group(1).lower()
        head_end = m.end()
        # Determine the opening bracket we matched: either "{" or "(".
        # We look at the character immediately before head_end.
        # The regex eats trailing whitespace, so step back to find it.
        bracket_pos = head_end - 1
        while bracket_pos > p and text[bracket_pos] in " \t\r\n":
            bracket_pos -= 1
        open_ch = text[bracket_pos]
        close_ch = "}" if open_ch == "{" else ")"
        # Decided before the body is read: a document can hold thousands of
        # "@word{" without an end, and each body would reach to the end of it.
        if not (bibliography or etype in REQUIRED_FIELDS
                or etype in _PSEUDO_ENTRY_TYPES
                or (open_ch == "{"
                    and _KEY_AND_FIELD_RE.match(text, bracket_pos + 1))):
            pos = p + 1
            continue
        body, after, body_ok = _read_balanced(
            text, bracket_pos, open_ch, close_ch,
        )
        if body is None:
            pos = p + 1
            continue
        if etype in _PSEUDO_ENTRY_TYPES:
            # Skip the span but do not emit a BibEntry: a @string macro,
            # @preamble LaTeX injection, or @comment block is not a
            # bibliographic record and must not be subjected to the
            # cite-key, required-field, or empty-value rules.
            pos = after
            continue
        line = _line_of(text, p)
        body_line = _line_of(text, bracket_pos + 1)
        key, fields, field_lines, field_end_lines, unbalanced = _parse_fields(
            body, body_line,
        )
        # If the entry body itself was unterminated at EOF, that is a
        # BibTeX hygiene defect (silently truncated field values and
        # swallowed later entries). Mark it with a sentinel field name.
        if not body_ok:
            unbalanced.append("<entry>")
        entries.append(BibEntry(
            entry_type=etype,
            key=key,
            fields=fields,
            line=line,
            field_lines=field_lines,
            field_end_lines=field_end_lines,
            unbalanced_fields=unbalanced,
        ))
        pos = after
    return entries


# ---------------------------------------------------------------------------
# Keys and cross-references.
# ---------------------------------------------------------------------------

_ASCII_LOWER = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}

# In these types the title of the parent is the booktitle of the child.
_TITLE_IS_BOOKTITLE = frozenset(("inproceedings", "conference",
                                 "incollection"))


def fold_key(key: str) -> str:
    """Lower-case A to Z, as BibTeX does before it compares two keys."""
    return key.translate(_ASCII_LOWER)


def index_keys(entries: Iterable[BibEntry]) -> Dict[str, BibEntry]:
    """Map each folded key to the first entry that uses it."""
    index: Dict[str, BibEntry] = {}
    for e in entries:
        if e.key:
            index.setdefault(fold_key(e.key), e)
    return index


def available_fields(child: BibEntry, parent: BibEntry) -> FrozenSet[str]:
    """Names of the fields that ``child`` has once ``crossref`` is followed.

    One level deep, as in BibTeX: what the parent itself would inherit does
    not count.
    """
    names = set(child.fields) | set(parent.fields)
    if child.entry_type in _TITLE_IS_BOOKTITLE and "title" in parent.fields:
        names.add("booktitle")
    return frozenset(names)


__all__ = [
    "BibEntry",
    "REQUIRED_FIELDS",
    "available_fields",
    "fold_key",
    "index_keys",
    "is_bibliography",
    "parse_bibtex",
]
