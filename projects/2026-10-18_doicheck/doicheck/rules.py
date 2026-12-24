"""Rule registry for doicheck.

Eighteen rules spanning identifier format/checksum validation and BibTeX
hygiene. Every rule cites the public spec it implements. Rule IDs use the
``DOI-`` prefix. The lab-wide shared surface exposes this list as
``ALL_RULES``.

A clean run means the record is well-formed and internally consistent
against the named checklist. It never means the identifiers resolve or
that the cited work exists.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Dict, Iterator, List, Optional, Sequence, Tuple

from .bibtex import (
    BibEntry,
    REQUIRED_FIELDS,
    available_fields,
    fold_key,
    index_keys,
    is_bibliography,
    parse_bibtex,
)
from .extract import Token, find_arxiv_ids, find_dois, find_isbns, find_orcids
from .identifiers import (
    ValidationResult,
    validate_arxiv_id,
    validate_doi,
    validate_isbn,
    validate_orcid,
)
from .types import Finding, Options, Severity


# A check takes a parsed context dict and emits findings. Context carries
# everything needed by every rule - rules remain pure functions.
Check = Callable[[dict, Options], List[Finding]]


@dataclass(frozen=True)
class Rule:
    id: str
    severity: Severity
    title: str
    description: str
    citation: str
    check: Check


# ---------------------------------------------------------------------------
# Identifier rules - fire on identifiers in the text of a line.
# ---------------------------------------------------------------------------

def _tokens(
    ctx: dict, find: Callable[[str], Iterator[Token]]
) -> Iterator[Tuple[int, Token]]:
    """Yield (line number, token) for the identifiers in the text.

    A token inside a field that DOI-015 judges is left to DOI-015, so that
    one defect gives one finding.
    """
    for lineno, line in ctx["lines"]:
        judged: Dict[str, bool] = {}
        for token in find(line):
            if token.written not in judged:
                judged[token.written] = any(
                    token.written in value
                    for value in ctx["judged_lines"].get(lineno, ()))
            if not judged[token.written]:
                yield lineno, token


def _is_future(r: ValidationResult) -> bool:
    return r.reason in ("future-year", "future-month")


def _check_doi_lines(ctx: dict, options: Options) -> List[Finding]:
    findings: List[Finding] = []
    for lineno, token in [*_tokens(ctx, find_dois), *ctx["doi_fields"]]:
        r = validate_doi(token.text)
        if r.ok:
            continue
        sev = Severity.HIGH
        rule_id = {
            "no-slash": "DOI-002",
            "empty-suffix": "DOI-002",
            "bad-prefix": "DOI-001",
            "forbidden-char": "DOI-003",
        }.get(r.reason, "DOI-003")
        if r.reason == "forbidden-char":
            sev = Severity.MEDIUM
        elif not token.marked:
            continue  # Nothing in the text says that this is a DOI.
        if rule_id == "DOI-002" and token.elided:
            continue  # The author left the suffix out on purpose.
        findings.append(Finding(
            rule_id=rule_id,
            severity=sev,
            message=r.detail,
            subject=token.text,
            line=lineno,
            path=ctx["path"],
            hint="See the DOI Handbook section 2.5.1.",
            citation="DOI Handbook (handbook.doi.org) 2.5.1",
        ))
    return findings


def _check_arxiv_lines(ctx: dict, options: Options) -> List[Finding]:
    findings: List[Finding] = []
    for lineno, token in _tokens(ctx, find_arxiv_ids):
        r = validate_arxiv_id(
            token.text, options.current_year, options.current_month,
        )
        if r.ok or token.elided:
            continue
        if _is_future(r):
            rule_id = "DOI-005"
            sev = Severity.MEDIUM
        else:
            rule_id = "DOI-004"
            sev = Severity.HIGH
        findings.append(Finding(
            rule_id=rule_id,
            severity=sev,
            message=r.detail,
            subject=token.text,
            line=lineno,
            path=ctx["path"],
            hint="See info.arxiv.org/help/arxiv_identifier.html.",
            citation="arXiv identifier scheme (info.arxiv.org)",
        ))
    return findings


def _check_orcid_lines(ctx: dict, options: Options) -> List[Finding]:
    findings: List[Finding] = []
    for lineno, token in _tokens(ctx, find_orcids):
        r = validate_orcid(token.text)
        if r.ok:
            continue
        rule_id = "DOI-007" if r.reason == "bad-shape" else "DOI-006"
        findings.append(Finding(
            rule_id=rule_id,
            severity=Severity.HIGH,
            message=r.detail,
            subject=token.text,
            line=lineno,
            path=ctx["path"],
            hint="ORCID uses ISO 7064 Mod 11,2 for the final character.",
            citation="support.orcid.org (ISO 7064 Mod 11,2)",
        ))
    return findings


def _check_isbn_lines(ctx: dict, options: Options) -> List[Finding]:
    findings: List[Finding] = []
    for lineno, token in _tokens(ctx, find_isbns):
        r = validate_isbn(token.text)
        if r.ok:
            continue
        if r.reason in ("bad-length",):
            continue  # Not an ISBN; fall through quietly.
        if "isbn10" in r.reason:
            rule_id = "DOI-008"
        elif "isbn13" in r.reason:
            rule_id = "DOI-009"
        else:
            rule_id = "DOI-008"
        findings.append(Finding(
            rule_id=rule_id,
            severity=Severity.HIGH,
            message=r.detail,
            subject=token.text,
            line=lineno,
            path=ctx["path"],
            hint="ISBN-10 uses mod-11; ISBN-13 uses mod-10 with"
                 " alternating weights 1 and 3.",
            citation="ISO 2108 (ISBN) summary at isbn-international.org",
        ))
    return findings


# ---------------------------------------------------------------------------
# BibTeX hygiene rules.
# ---------------------------------------------------------------------------

def _parent_of(ctx: dict, e: BibEntry) -> Optional[BibEntry]:
    """The entry that ``crossref`` names, in this file or another one."""
    key = fold_key(e.fields.get("crossref", "").strip())
    return ctx["own_keys"].get(key) or ctx["all_keys"].get(key)


def _check_required_fields(ctx: dict, options: Options) -> List[Finding]:
    findings: List[Finding] = []
    for e in ctx["entries"]:
        req = REQUIRED_FIELDS.get(e.entry_type)
        if req is None:
            continue
        parent = _parent_of(ctx, e)
        present = (e.fields if parent is None or parent is e
                   else available_fields(e, parent))
        for group in req:
            if not any(f in present for f in group):
                findings.append(Finding(
                    rule_id="DOI-010",
                    severity=Severity.MEDIUM,
                    message=(
                        "@" + e.entry_type + "{" + e.key
                        + "} missing required field: "
                        + " or ".join(group)
                    ),
                    subject=e.key,
                    line=e.line,
                    path=ctx["path"],
                    hint="Add the missing field or switch to @misc if the"
                         " citation genuinely lacks it.",
                    citation="BibTeX user's guide, Entry types",
                ))
    return findings


def _as_number(text: str) -> Optional[int]:
    """The number that ``text`` states, or None if it states none."""
    try:
        return int(text)
    except ValueError:
        pass
    if not re.fullmatch(r"[+-]?\d+(?:_\d+)*", text):
        return None
    # int() refuses more than 4,300 digits, or fewer if Python is set so,
    # but never less than 640. The first 600 are enough to compare a year.
    digits = text.lstrip("+-").replace("_", "").lstrip("0")[:600]
    number = int(digits or "0")
    return -number if text.startswith("-") else number


def _check_future_year(ctx: dict, options: Options) -> List[Finding]:
    findings: List[Finding] = []
    for e in ctx["entries"]:
        for name in ("year", "date"):
            value = e.fields.get(name, "").strip()
            if name == "date":
                # biblatex dates are YYYY, YYYY-MM or YYYY-MM-DD, or a range.
                m = re.match(r"[0-9]{4}", value)
                digits = m.group(0) if m else ""
            else:
                digits = value
            yr = _as_number(digits)
            # Not numeric: let other rules handle shape.
            if yr is None or yr <= options.current_year:
                continue
            findings.append(Finding(
                rule_id="DOI-011",
                severity=Severity.MEDIUM,
                message=(
                    "@" + e.entry_type + "{" + e.key + "} " + name + " "
                    + value + " is in the future (current year "
                    + str(options.current_year) + ")"
                ),
                subject=e.key,
                line=e.field_lines.get(name, e.line),
                path=ctx["path"],
                hint="A future year typically indicates a hallucinated or"
                     " uncorrected citation.",
                citation="Internal consistency; see 2026 citation-hallucination"
                         " studies (CheckIfExist arXiv 2602.15871)",
            ))
            break  # year and date say the same thing.
    return findings


def _check_empty_values(ctx: dict, options: Options) -> List[Finding]:
    findings: List[Finding] = []
    for e in ctx["entries"]:
        for name, val in e.fields.items():
            if val is None or val.strip() == "":
                findings.append(Finding(
                    rule_id="DOI-012",
                    severity=Severity.MEDIUM,
                    message=(
                        "@" + e.entry_type + "{" + e.key + "} field '"
                        + name + "' has an empty value"
                    ),
                    subject=e.key + "." + name,
                    line=e.field_lines.get(name, e.line),
                    path=ctx["path"],
                    hint="Delete the field or supply a value; an empty"
                         " field hides a missing citation.",
                    citation="BibTeX user's guide",
                ))
    return findings


def _check_duplicate_keys(ctx: dict, options: Options) -> List[Finding]:
    findings: List[Finding] = []
    seen: Dict[str, int] = {}
    for e in ctx["entries"]:
        if not e.key:
            continue
        if e.key in seen:
            findings.append(Finding(
                rule_id="DOI-013",
                severity=Severity.HIGH,
                message=(
                    "duplicate BibTeX cite key '" + e.key
                    + "' - previous at line " + str(seen[e.key])
                ),
                subject=e.key,
                line=e.line,
                path=ctx["path"],
                hint="BibTeX keeps the first entry with a key and skips the"
                     " others; rename the duplicates.",
                citation="BibTeX, \"Repeated entry\" message",
            ))
        else:
            seen[e.key] = e.line
    return findings


def _check_keys_by_case(ctx: dict, options: Options) -> List[Finding]:
    findings: List[Finding] = []
    seen: set = set()
    for e in ctx["entries"]:
        if not e.key or e.key in seen:
            continue  # An exact repetition is DOI-013.
        seen.add(e.key)
        first = ctx["own_keys"][fold_key(e.key)]
        if first.key != e.key:
            findings.append(Finding(
                rule_id="DOI-017",
                severity=Severity.MEDIUM,
                message=(
                    "BibTeX cite key '" + e.key + "' differs only in letter"
                    " case from '" + first.key + "' at line "
                    + str(first.line)
                ),
                subject=e.key,
                line=e.line,
                path=ctx["path"],
                hint="BibTeX treats the two as one key and skips the second"
                     " entry; biber treats them as two. Rename one.",
                citation="biber manual, change in 0.9.6",
            ))
    return findings


def _check_crossref(ctx: dict, options: Options) -> List[Finding]:
    """DOI-016 and DOI-018: the entry that ``crossref`` names."""
    findings: List[Finding] = []
    position = {id(e): i for i, e in enumerate(ctx["entries"])}
    for i, e in enumerate(ctx["entries"]):
        target = e.fields.get("crossref", "").strip()
        if not target:
            continue  # An empty value is DOI-012.
        parent = _parent_of(ctx, e)
        if parent is None:
            rule_id, sev = "DOI-016", Severity.MEDIUM
            problem = "names a key that is in none of the scanned files"
            hint = ("Correct the key, or scan the file that holds the parent"
                    " entry together with this one.")
            citation = "BibTeX, \"bad cross reference\" message"
        elif position.get(id(parent), i) < i:
            rule_id, sev = "DOI-018", Severity.INFO
            problem = ("names an entry that stands before this one (line "
                       + str(parent.line) + ")")
            hint = ("BibTeX needs the parent after its children; biber does"
                    " not.")
            citation = "BibTeX user's guide, cross-referencing"
        else:
            continue
        findings.append(Finding(
            rule_id=rule_id,
            severity=sev,
            message=(
                "@" + e.entry_type + "{" + e.key + "} crossref '" + target
                + "' " + problem
            ),
            subject=e.key + ".crossref",
            line=e.field_lines.get("crossref", e.line),
            path=ctx["path"],
            hint=hint,
            citation=citation,
        ))
    return findings


def _check_unbalanced_braces(ctx: dict, options: Options) -> List[Finding]:
    findings: List[Finding] = []
    for e in ctx["entries"]:
        for name in e.unbalanced_fields:
            if name == "<entry>":
                msg = (
                    "@" + e.entry_type + "{" + e.key + "} outer braces"
                    " are unterminated"
                )
                subj = e.key
            else:
                msg = (
                    "@" + e.entry_type + "{" + e.key + "} field '" + name
                    + "' has unbalanced braces"
                )
                subj = e.key + "." + name
            findings.append(Finding(
                rule_id="DOI-014",
                severity=Severity.MEDIUM,
                message=msg,
                subject=subj,
                line=e.field_lines.get(name, e.line),
                path=ctx["path"],
                hint="BibTeX silently truncates values whose braces do"
                     " not balance.",
                citation="BibTeX user's guide, field values",
            ))
    return findings


def _bare_value(e: BibEntry, name: str) -> str:
    """The value of a field without further braces around the whole of it.

    Some databases export every value in double braces. In "{a}{b}" the
    first and the last brace do not belong together, so both stay.
    """
    value = e.fields.get(name, "")
    closing: Dict[int, int] = {}
    waiting: List[int] = []
    for i, ch in enumerate(value):
        if ch == "{":
            waiting.append(i)
        elif ch == "}" and waiting:
            closing[waiting.pop()] = i
    start, end = 0, len(value)
    while True:
        while start < end and value[start].isspace():
            start += 1
        while start < end and value[end - 1].isspace():
            end -= 1
        if closing.get(start) != end - 1:
            return value[start:end]
        start, end = start + 1, end - 1


def _claims_arxiv(e: BibEntry) -> bool:
    """Is the ``eprint`` value of ``e`` meant to be an arXiv number?

    biblatex names the archive in ``eprinttype``, older files in
    ``archiveprefix``. PubMed, JSTOR and others use the field as well.
    """
    archives = [_bare_value(e, name).lower()
                for name in ("archiveprefix", "eprinttype")]
    if any(archives):
        return "arxiv" in archives
    value = _bare_value(e, "eprint").lower()
    if "://" in value and "arxiv.org" not in value:
        return False  # A link to a copy somewhere else.
    return "." in value or "/" in value


def _judge_fields(
    e: BibEntry, options: Options
) -> List[Tuple[str, ValidationResult]]:
    """Validate the identifier fields of ``e``: (field name, result).

    A field that cannot be judged is left out: an ``eprint`` of another
    archive, and an ``isbn`` whose length fits no ISBN.
    """
    judged: List[Tuple[str, ValidationResult]] = []
    # A value of nothing but braces is judged too: DOI-012 does not see it.
    if e.fields.get("doi", "").strip():
        judged.append(("doi", validate_doi(_bare_value(e, "doi"))))
    if e.fields.get("eprint", "").strip() and _claims_arxiv(e):
        judged.append(("eprint", validate_arxiv_id(
            _bare_value(e, "eprint"),
            options.current_year, options.current_month,
        )))
    isbn = _bare_value(e, "isbn")
    if isbn:
        r = validate_isbn(isbn)
        if r.reason != "bad-length":
            judged.append(("isbn", r))
    return judged


# How DOI-015 reports each field: label, hint, citation.
_FIELD_TEXTS = {
    "doi": ("doi field", "See DOI Handbook 2.5.1.", "DOI Handbook 2.5.1"),
    "eprint": ("eprint field (arXiv)",
               "arXiv identifiers are YYMM.NNNN(N) since 2007-04.",
               "arXiv identifier scheme"),
    "isbn": ("isbn field", "ISBN-10 mod-11 or ISBN-13 mod-10 per ISO 2108.",
             "ISO 2108"),
}


def _check_bibtex_identifiers(ctx: dict, options: Options) -> List[Finding]:
    """DOI-015: validate DOI / arXiv / ISBN values that appear INSIDE
    BibTeX entry fields (doi=, eprint=, isbn=).

    An arXiv number that is only too new is DOI-005, as in running text.
    """
    findings: List[Finding] = []
    for e, name, r in ctx["judged"]:
        if r.ok:
            continue
        future = _is_future(r)
        label, hint, citation = _FIELD_TEXTS[name]
        findings.append(Finding(
            rule_id="DOI-005" if future else "DOI-015",
            severity=Severity.MEDIUM if future else Severity.HIGH,
            message=(
                "@" + e.entry_type + "{" + e.key + "} " + label + ": "
                + r.detail
            ),
            subject=e.key + "." + name,
            line=e.field_lines.get(name, e.line),
            path=ctx["path"],
            hint=hint,
            citation=citation,
        ))
    return findings


# ---------------------------------------------------------------------------
# Registry.
# ---------------------------------------------------------------------------

REGISTRY: List[Rule] = [
    Rule("DOI-001", Severity.HIGH,
         "Malformed DOI prefix",
         "The part of a DOI before the first slash must match"
         " '10.<digits>[.<digits>...]'.",
         "DOI Handbook 2.5.1",
         _check_doi_lines),
    Rule("DOI-002", Severity.HIGH,
         "DOI missing slash or empty suffix",
         "A DOI must contain '/' with a non-empty suffix.",
         "DOI Handbook 2.5.1",
         _check_doi_lines),
    Rule("DOI-003", Severity.MEDIUM,
         "DOI contains whitespace or control characters",
         "DOI strings may not contain whitespace or ASCII control chars.",
         "DOI Handbook 2.5.1",
         _check_doi_lines),
    Rule("DOI-004", Severity.HIGH,
         "Malformed arXiv ID",
         "arXiv ID must match new-style YYMM.NNNN(N) or old-style"
         " archive.subj-class/YYMMNNN, with a possible month, digit count and"
         " version.",
         "arXiv identifier scheme (info.arxiv.org)",
         _check_arxiv_lines),
    Rule("DOI-005", Severity.MEDIUM,
         "arXiv ID is dated in the future",
         "YYMM in an arXiv ID must not be later than the current month,"
         " in text and in an eprint field.",
         "arXiv identifier scheme",
         _check_arxiv_lines),
    Rule("DOI-006", Severity.HIGH,
         "ORCID checksum failure",
         "ORCID iD final character must match ISO 7064 Mod 11,2.",
         "ORCID support (ISO 7064 Mod 11,2)",
         _check_orcid_lines),
    Rule("DOI-007", Severity.HIGH,
         "Malformed ORCID shape",
         "ORCID iD must be 16 characters grouped 4-4-4-4.",
         "ORCID support",
         _check_orcid_lines),
    Rule("DOI-008", Severity.HIGH,
         "ISBN-10 checksum failure",
         "ISBN-10 must satisfy mod-11 per ISO 2108.",
         "ISO 2108",
         _check_isbn_lines),
    Rule("DOI-009", Severity.HIGH,
         "ISBN-13 checksum failure",
         "ISBN-13 must satisfy mod-10 with alternating weights per ISO 2108.",
         "ISO 2108",
         _check_isbn_lines),
    Rule("DOI-010", Severity.MEDIUM,
         "BibTeX entry missing a required field",
         "BibTeX entries carry a required-field list per type. The biblatex"
         " names date, journaltitle and institution count, and so do fields"
         " inherited through crossref.",
         "BibTeX user's guide, biblatex manual",
         _check_required_fields),
    Rule("DOI-011", Severity.MEDIUM,
         "BibTeX entry year is in the future",
         "A year or date later than the current year indicates a"
         " hallucinated or uncorrected citation.",
         "2026 citation-hallucination studies",
         _check_future_year),
    Rule("DOI-012", Severity.MEDIUM,
         "BibTeX field has an empty value",
         "Empty-valued fields silently hide missing citations.",
         "BibTeX user's guide",
         _check_empty_values),
    Rule("DOI-013", Severity.HIGH,
         "Duplicate BibTeX cite key",
         "BibTeX keeps the first entry with a key and skips the others.",
         "BibTeX, \"Repeated entry\" message",
         _check_duplicate_keys),
    Rule("DOI-014", Severity.MEDIUM,
         "BibTeX field has unbalanced braces",
         "BibTeX silently truncates values with unbalanced braces.",
         "BibTeX user's guide",
         _check_unbalanced_braces),
    Rule("DOI-015", Severity.HIGH,
         "BibTeX doi/eprint/isbn field is not a well-formed identifier",
         "Validate DOI, arXiv ID, and ISBN values embedded in BibTeX"
         " entries against the identifier rules above.",
         "DOI Handbook, arXiv scheme, ISO 2108",
         _check_bibtex_identifiers),
    Rule("DOI-016", Severity.MEDIUM,
         "crossref names an unknown key",
         "The entry that crossref names must be in one of the scanned files.",
         "BibTeX, \"bad cross reference\" message",
         _check_crossref),
    Rule("DOI-017", Severity.MEDIUM,
         "Two cite keys differ only in letter case",
         "BibTeX treats the two as one key, biber as two.",
         "biber manual, change in 0.9.6",
         _check_keys_by_case),
    Rule("DOI-018", Severity.INFO,
         "crossref parent stands before its child",
         "BibTeX needs the parent after the entries that refer to it;"
         " biber does not.",
         "BibTeX user's guide, cross-referencing",
         _check_crossref),
]


def _run_check_once(
    check: Check, ctx: dict, options: Options
) -> List[Finding]:
    out: List[Finding] = []
    for f in check(ctx, options):
        if not options.rule_enabled(f.rule_id):
            continue
        if f.severity is Severity.INFO and not (
            options.include_info or options.strict
        ):
            continue
        out.append(f)
    return out


def run_all(
    text: str,
    path: str,
    options: Options,
    entries: Optional[Sequence[BibEntry]] = None,
    all_keys: Optional[Dict[str, BibEntry]] = None,
) -> List[Finding]:
    """Run every enabled rule over the file content ``text``.

    ``entries`` are the BibTeX entries of ``text`` if the caller has parsed
    them already. ``all_keys`` is the key index of all files in the scan,
    for ``crossref`` to a parent in another file.

    The context dict carries both the raw lines (for line-based identifier
    rules) and the parsed BibTeX entries (for BibTeX rules). Each rule is
    pure.
    """
    # Lazy-build the lines once per file. Only "\n" separates lines, as in
    # the BibTeX parser: the two have to agree on the line numbers.
    lines = [(i + 1, line) for i, line in enumerate(text.split("\n"))]
    if entries is None:
        entries = (parse_bibtex(text, is_bibliography(path))
                   if "@" in text else [])
    judged = [(part, name, r) for e in entries for part in (e, *e.hidden)
              for name, r in _judge_fields(part, options)]
    judged_lines: Dict[int, List[str]] = {}
    doi_fields: List[Tuple[int, Token]] = []
    for e, name, r in judged:
        if not (r.ok or _is_future(r) or options.rule_enabled("DOI-015")):
            # The line rules take over. "doi =" announces a DOI to them; the
            # other values have to say "arXiv:" or "ISBN" themselves.
            if name != "doi":
                continue
            doi_fields += [(e.field_lines[name], token) for token
                           in find_dois("doi:" + _bare_value(e, name))]
        for n in range(e.field_lines[name], e.field_end_lines[name] + 1):
            judged_lines.setdefault(n, []).append(e.fields[name])
    ctx = {
        "path": path,
        "text": text,
        "lines": lines,
        "entries": entries,
        "own_keys": index_keys(entries),
        "all_keys": all_keys or {},
        "judged": judged,
        "judged_lines": judged_lines,
        "doi_fields": doi_fields,
    }
    # Deduplicate by rule function identity - several rule IDs share the
    # same check callable (e.g. DOI-001..003 all come from _check_doi_lines)
    # and we want each line-based check to run exactly once.
    seen_checks: set = set()
    findings: List[Finding] = []
    for rule in REGISTRY:
        if rule.check in seen_checks:
            continue
        seen_checks.add(rule.check)
        findings.extend(_run_check_once(rule.check, ctx, options))
    return findings


__all__ = [
    "Check",
    "Rule",
    "REGISTRY",
    "run_all",
]
