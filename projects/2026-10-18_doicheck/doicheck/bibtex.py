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
this, a comma inside the tail would be taken for the end of the field.

Damaged entries are common, and what the parser cannot read may hold a
``doi``, ``eprint`` or ``isbn`` field. So the parser goes on at the next
field, and an identifier field that it finds in a wrong place (inside
another value, or behind a brace that closed the entry too early) is kept
in ``BibEntry.hidden``. ``%`` between two fields begins a comment up to the
end of the line; BibTeX does not know such comments, but they are common.
"""

from __future__ import annotations

import re
from bisect import bisect_left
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
    # Identifier fields that are not in ``fields``: the earlier of two with
    # one name, and those in a place where BibTeX sees no field. Each part
    # has the type and the key of this entry.
    hidden: List["BibEntry"] = field(default_factory=list)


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
_KEY_AND_FIELD = (
    r"\s*[^\s,={}()\"'][^\s,={}\"]*\s*,\s*[A-Za-z][\w:+-]*\s*=")
_KEY_AND_FIELD_RE = re.compile(_KEY_AND_FIELD)

# Where an entry without an end is taken to end. A value can hold "@word{" as
# well, so that in a bibliography only a whole head on a new line counts.
_NEXT_ENTRY_RE = re.compile(
    r"^[ \t]*(?=@[A-Za-z]+\s*[{(]" + _KEY_AND_FIELD + ")", re.MULTILINE)
_BLANK_LINE_RE = re.compile(r"\n[ \t]*\n")

# The characters of a field name, as BibTeX has them.
_NAME = r"[^\s\"#%'(),={}]"
_ID_NAMES = ("doi", "eprint", "isbn")
_ARCHIVE_NAMES = ("archiveprefix", "eprinttype")
_ID_NAME = "(" + "|".join(_ID_NAMES) + ")"
_SIGNS = r"(?:\s|[':`#(){},])*"  # what can stand by mistake between a name and its "="
# "name =", also with a comment before the "=". An identifier field is seen
# without the "=" too, and with quotes or a colon behind its name.
_FIELD_RE = re.compile(
    r"(?<!" + _NAME + r")(?:(" + _NAME + r"+)\s*(?:%[^\n]*\n\s*)?="
    r"|" + _ID_NAME + r"\s*[:;-]?\s*(?=[{\"]))"
    r"|" + _ID_NAME + _SIGNS + "=", re.IGNORECASE)
# An identifier field right behind a bare value, as in "title = x;doi = {...}",
# or in its place, as in "title = doi = {...}". In "https://example.org/?doi="
# it is a part of the link.
_GLUED_FIELD = r"(?<![?&])" + _ID_NAME + r"(?:\s|[':`])*="
_GLUED_FIELD_RE = re.compile(_GLUED_FIELD, re.IGNORECASE)
_BARE_WORD_RE = re.compile(
    r"(?:(?!" + _GLUED_FIELD + r")[^\s,#])*", re.IGNORECASE)
# "name =" right before a quote. In 'year = "2020, doi = "10.1234/x"' this
# quote seems to close the year, but it opens the next value. A quote that
# closes a value has a comma, a "#" or the end of the entry behind it.
_OPENING_QUOTE_RE = re.compile(
    r"(?:(?<![\w?&:/.-])" + _ID_NAME + _SIGNS +
    r"|(?<!" + _NAME + r")(" + _NAME + r"+)\s*)=\s*\Z", re.IGNORECASE)
_BEHIND_CLOSING_QUOTE_RE = re.compile(r"\s*(?:[,#%})]|\Z)")
# An identifier field inside the value of another field.
_INNER_FIELD_RE = re.compile(
    r"(?<!" + _NAME + r")(" + "|".join(_ID_NAMES + _ARCHIVE_NAMES)
    + r")\s*=\s*(?:(?=[{\"])|(\d[^\s,{}\"]*))", re.IGNORECASE)
_BLANK_RE = re.compile(r"(?:\s|%[^\n]*\n)*")
_BLANK_OR_COMMA_RE = re.compile(r"(?:[\s,]|%[^\n]*\n)*")
# A number as in "doi = 85\%" or "eprint = 0.25", which is no identifier.
_PLAIN_NUMBER_RE = re.compile(r"\d+(?:\.\d{1,3})?\W*")
# What decides whether a blank line stands inside a value.
_VALUE_PART_RE = re.compile(
    r"\\[\s\S]|[{}]|\"(?=(\s*[,#])?)|" + _BLANK_LINE_RE.pattern
    + _BLANK_OR_COMMA_RE.pattern)
_BARE_REST_RE = re.compile(r"[^\n,#%]*")
_COMMENT_RE = re.compile(r"(?<!\\)%.*")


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


def _read_balanced(text: str, pos: int, open_ch: str, close_ch: str,
                   end: Optional[int] = None
                   ) -> Tuple[Optional[str], int, bool]:
    """Read a balanced {...} or (...) span starting at ``pos`` which points
    AT the opening character, and not beyond ``end``. Returns
    (span_without_outer, pos_after, balanced_ok).

    If the span is unterminated we still return what we have and
    ``balanced_ok=False``.
    """
    if text[pos] != open_ch:
        return None, pos, False
    depth = 1
    start = pos + 1
    i = start
    n = len(text) if end is None else end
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
    return text[start:n], n, False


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


def _read_quoted(text: str, i: int) -> Tuple[str, int, bool]:
    """Read the "..." at ``i``. Returns (value, pos_after, closed).

    If the quote at the end opens the value of a ``doi``, ``eprint`` or
    ``isbn`` field, the value ends before the name of that field.
    """
    n = len(text)
    start = i + 1
    i += 1
    while i < n and text[i] != '"':
        if text[i] == "\\" and i + 1 < n:
            i += 2
            continue
        i += 1
    val = text[start:i]
    if i >= n:
        return val, i, False
    i += 1
    if _BEHIND_CLOSING_QUOTE_RE.match(text, i):
        return val, i, True
    m = _OPENING_QUOTE_RE.search(val)
    if m is None:
        return val, i, True
    if m.group(1) or _field_name(m.group(2)) in _ID_NAMES:
        return val[:m.start()], start + m.start(), False
    return val, i, False


def _consume_concat(
    text: str, i: int, n: int, name: str,
    fields: Dict[str, str], unbalanced: List[str], unclosed: List[str],
) -> int:
    """Consume ``# <component>`` concatenation parts following a value.

    BibTeX allows a field value to be a sequence of quoted strings,
    braced strings, and macro names joined by ``#`` (BibTeX user's guide,
    "Concatenation of strings"). If the tail is not consumed, the next
    ``#`` sits between the closing quote/brace of the first component
    and the comma that separates this field from the next, and a comma
    inside the tail would be taken for the end of the field.

    String components (quoted or braced) have their inner text appended
    to the field value; macro names are appended verbatim because this
    is a hygiene linter and does not resolve macros. Brace imbalance in
    any concatenated component flags the field, matching the first-
    component behavior. A quoted one without its end goes to ``unclosed``.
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
            extra, i, closed = _read_quoted(text, i)
            if not closed:
                unclosed.append(name)
            if not _braces_balanced(extra) and name not in unbalanced:
                unbalanced.append(name)
            fields[name] = fields.get(name, "") + extra
        else:
            # Macro name or bare identifier, unless a field begins here
            # because nothing stands behind the '#'.
            if _FIELD_RE.match(text, i):
                break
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


def _read_value(text: str, i: int) -> Tuple[str, int, bool, bool]:
    """Read the value at ``i``: {...}, "..." or a bare word up to a comma,
    the end of the line, a comment or the next field. Returns (value,
    pos_after, balanced_ok, quotes_closed).
    """
    n = len(text)
    ok = closed = True
    if text.startswith("{", i):
        val, i, ok = _read_balanced(text, i, "{", "}")
        val = val or ""
    elif text.startswith('"', i):
        val, i, closed = _read_quoted(text, i)
    else:
        start = i
        i = _BARE_WORD_RE.match(text, i).end()
        if _GLUED_FIELD_RE.match(text, i):
            return text[start:i], i, True, True
        # "year = 2020 doi = {...}": the comma is missing.
        m = _FIELD_RE.search(text, i)
        i = _BARE_REST_RE.match(text, i, m.start() if m else n).end()
        val = text[start:i].strip()
        return _with_tail(text, i, val, True, True)
    return _with_tail(text, i, val, ok and _braces_balanced(val), closed)


def _with_tail(
    text: str, i: int, val: str, ok: bool, closed: bool
) -> Tuple[str, int, bool, bool]:
    """Add the ``#`` parts that follow a value to it."""
    fields = {"": val}
    unbalanced: List[str] = []
    unclosed: List[str] = []
    i = _consume_concat(text, i, len(text), "", fields, unbalanced, unclosed)
    return fields[""], i, ok and not unbalanced, closed and not unclosed


def _hide(e: BibEntry, name: str, value: str, line: int, end: int) -> None:
    """Add a field to ``e.hidden``: to the last part, or to a new one if
    that has the name already.
    """
    if not e.hidden or name in e.hidden[-1].fields:
        e.hidden.append(BibEntry(e.entry_type, e.key, line=e.line))
    part = e.hidden[-1]
    part.fields[name] = value
    part.field_lines[name] = line
    part.field_end_lines[name] = end


def _follows_a_value(text: str, start: int, end: int) -> bool:
    """Does ``text[start:end]`` end like the text between two fields: with a
    comma, or with a closing brace or quote and a line end? So does a line
    end at the beginning of a value. Comments and blanks do not count.
    """
    line_end = False
    while True:
        begin = max(text.rfind("\n", start, end) + 1, start)
        line = text[begin:end]
        if line_end:
            line = _COMMENT_RE.sub("", line)
        line = line.strip()
        if begin == start and line in ("", "{", '"'):
            return line_end
        if line:
            return line.endswith((",", "}", '"') if line_end else ",")
        end = begin - 1
        line_end = True


def _read_inner_fields(
    e: BibEntry, text: str, line: int, damaged: bool
) -> None:
    """Hide the identifier fields inside a value, which begins on ``line``.

    A value that is not ``damaged`` may just mention a field, as in "the field
    doi = {...}". There a field counts only where one can begin, and only if
    its value has a digit and is not a plain number without braces or quotes.
    In any value, one like "..." is a placeholder.
    """
    pos = 0
    while True:
        m = _INNER_FIELD_RE.search(text, pos)
        if m is None:
            return
        line += text.count("\n", pos, m.start())
        name = m.group(1).lower()
        judged = name in _ID_NAMES
        if judged and not damaged and (
                not _follows_a_value(text, max(pos - 1, 0), m.start())
                or name != "isbn" and m.group(2)
                and _PLAIN_NUMBER_RE.fullmatch(m.group(2))):
            line += text.count("\n", m.start(), m.end())
            pos = m.end()
            continue
        if m.group(2):
            value, pos = m.group(2).rstrip(".;:"), m.end()
        else:
            value, pos, _ok, _closed = _read_value(text, m.end())
        end_line = line + text.count("\n", m.start(), pos)
        if not judged or re.search(r"\w" if damaged else r"\d", value):
            _hide(e, name, value, line, end_line)
        line = end_line


def _field_name(raw: str) -> str:
    """The name without signs around it: "doi" for ";doi" and "`doi`"."""
    raw = raw.rpartition(";")[2] or raw
    first = re.search(r"\w", raw)
    last = re.search(r"\w", raw[::-1])
    if first and last:
        raw = raw[first.start():len(raw) - last.start()]
    return raw.lower()


def _parse_fields(
    e: BibEntry, text: str, start_line: int, has_end: bool = True
) -> None:
    """Read the ``name = value`` pairs of ``text`` into ``e``.

    Whatever stands between two fields and is not a field is passed over.
    ``has_end`` is False for an entry without a closing brace. There the brace
    behind the last value may be the one of the entry.
    """
    i = 0
    line = start_line
    while True:
        # Skip whitespace, commas and comments.
        before = i
        i = _BLANK_OR_COMMA_RE.match(text, i).end()
        m = _FIELD_RE.search(text, i)
        if m is None:
            break
        name = _field_name(m.group(1) or m.group(2) or m.group(3))
        line += text.count("\n", before, m.start())
        value_start = _BLANK_RE.match(text, m.end()).end()
        value, i, ok, closed = _read_value(text, value_start)
        if name in _ID_NAMES and name in e.fields:
            _hide(e, name, e.fields[name], e.field_lines[name],
                  e.field_end_lines[name])
        e.fields[name] = value
        e.field_lines[name] = line
        e.field_end_lines[name] = line + text.count("\n", m.start(), i)
        if not ok:
            e.unbalanced_fields.append(name)
        if name != "doi":  # A doi value is judged as a whole in any case.
            whole = text[value_start:i]
            damaged = not (ok and closed
                           and (has_end or _FIELD_RE.search(text, i)))
            _read_inner_fields(
                e, whole, line + text.count("\n", m.start(), value_start),
                damaged)
        line = e.field_end_lines[name]


def _parse_misplaced(e: BibEntry, text: str, start_line: int) -> None:
    """Hide the identifier fields of ``text``, which is not the inside of an
    entry but the key, or what follows an entry that was closed too early.
    """
    part = BibEntry(e.entry_type, e.key, line=e.line)
    _parse_fields(part, text, start_line)
    e.hidden += [part, *part.hidden]


def _parse_body(etype: str, body: str, line: int, body_line: int,
                has_end: bool) -> BibEntry:
    """Parse the inside of an entry. The first token up to the first comma
    is the citation key.
    """
    key, _, rest = body.partition(",")
    e = BibEntry(etype, key.strip(), line=line)
    if "=" in key or "{" in key:  # The comma after the key is missing.
        _parse_misplaced(e, key, body_line)
    # The key may stand on a line of its own below the opening brace.
    _parse_fields(e, rest, body_line + key.count("\n"), has_end)
    return e


class _NextEntry:
    """Finds the head of the next entry. The last one found is kept as long as
    it lies ahead, because a search can reach to the end of the file.
    """

    def __init__(self, text: str, bibliography: bool) -> None:
        self._text = text
        self._pattern = _NEXT_ENTRY_RE if bibliography else _ENTRY_HEAD_RE
        self._start = -1

    def after(self, pos: int) -> int:
        if self._start < pos:
            m = self._pattern.search(self._text, pos)
            self._start = m.start() if m else len(self._text)
        return self._start


def _end_in_document(text: str, pos: int, limit: int) -> int:
    """Where an entry without an end is taken to end in a document: at the
    first blank line that is not inside a value and has no field behind it,
    or else at ``limit``.

    A wrong brace before the line can make every line look like the inside of
    a value. So the line is inside only if what was open there is closed later.
    """
    depth = end_depth = 0
    quoted = end_quoted = False
    end = None
    for m in _VALUE_PART_RE.finditer(text, pos, limit):
        part = m.group()
        if part == "{":
            depth += 1
        elif part == "}":
            depth = max(depth - 1, 0)
        elif part == '"':
            if depth == 0:
                quoted = not quoted
            elif quoted and m.group(1):
                quoted = False  # A brace inside the quotes has no end.
                depth = 0
        elif part[0] == "\n" and end is None:
            if not _FIELD_RE.match(text, m.end(), limit):
                if not depth and not quoted:
                    return m.start()
                end, end_depth, end_quoted = m.start(), depth, quoted
        if end is not None and (depth < end_depth or end_quoted > quoted):
            end = None  # The value ends here: the line was inside.
    return limit if end is None else end


def _lost_tail(
    text: str, pos: int, bracket: str, bibliography: bool
) -> str:
    """What belongs to the entry that ended before ``pos`` but stands behind
    it, because of a closing brace too many: "note = {A}}, doi = {...}}".
    ``bracket`` is the one that opened the entry.
    """
    m = _ENTRY_HEAD_RE.search(text, pos)
    end = m.start() if m else len(text)
    if not bibliography:
        m = _BLANK_LINE_RE.search(text, pos, end)
        end = m.start() if m else end
    tail = text[pos:end]
    if (tail.lstrip().startswith(",") or not _braces_balanced(tail)
            or bracket == "(" and tail.count("(") != tail.count(")")
            # In a document, prose or code may follow.
            or bibliography and (tail.partition("\n")[0].strip()
                                 or _FIELD_RE.match(tail.lstrip()))):
        return tail
    return ""


def parse_bibtex(text: str, bibliography: bool = True) -> List[BibEntry]:
    """Walk ``text`` and return the entries it contains, in document order.

    Unparseable regions are skipped silently - the aim is lint, not strict
    syntax validation. ``bibliography`` is False for a document that may
    hold program code as well; see _KEY_AND_FIELD_RE.
    """
    entries: List[BibEntry] = []
    # Once an entry has no end, no later one is read beyond the next head:
    # each of thousands would reach to the end of the file.
    damaged = False
    next_entry = _NextEntry(text, bibliography)
    line_ends = [m.start() for m in re.finditer("\n", text)]

    def line_of(at: int) -> int:
        return bisect_left(line_ends, at) + 1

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
            next_entry.after(bracket_pos) if damaged else None,
        )
        if body is None:
            pos = p + 1
            continue
        if not body_ok:
            # Do not swallow the entries that follow.
            damaged = True
            after = next_entry.after(bracket_pos)
            if not bibliography:
                after = _end_in_document(text, bracket_pos + 1, after)
            body = text[bracket_pos + 1:after]
        if etype in _PSEUDO_ENTRY_TYPES:
            # Skip the span but do not emit a BibEntry: a @string macro,
            # @preamble LaTeX injection, or @comment block is not a
            # bibliographic record and must not be subjected to the
            # cite-key, required-field, or empty-value rules.
            pos = after
            continue
        e = _parse_body(etype, body, line_of(p),
                        line_of(bracket_pos + 1), body_ok)
        # If the entry body itself was unterminated at EOF, that is a
        # BibTeX hygiene defect (silently truncated field values and
        # swallowed later entries). Mark it with a sentinel field name.
        if not body_ok:
            e.unbalanced_fields.append("<entry>")
        else:
            tail = _lost_tail(text, after, open_ch, bibliography)
            if tail:
                _parse_misplaced(e, tail, line_of(after))
        for part in e.hidden:
            if not any(name in part.fields for name in _ARCHIVE_NAMES):
                part.fields.update((name, e.fields[name])
                                   for name in _ARCHIVE_NAMES
                                   if name in e.fields)
        entries.append(e)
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
