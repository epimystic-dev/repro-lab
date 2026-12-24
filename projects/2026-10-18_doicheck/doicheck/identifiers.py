"""Format and checksum validators for scholarly identifiers.

Every validator here is **offline**: it checks the shape of the string
against the public spec, computes the checksum where one is defined, and
returns a reason-coded failure if any check fails. No validator opens a
socket. A clean validator result means the identifier is **well-formed**,
never that it resolves to a real record.

Sources (public, paraphrased):

  * DOI Handbook (handbook.doi.org) - a DOI is a prefix "10." + registrant
    code (numeric, dot-separated allowed) + "/" + an opaque suffix. The
    suffix is case-insensitive and may contain any printable character
    except whitespace per section 2.5.1.
  * arXiv identifier scheme (info.arxiv.org/help/arxiv_identifier.html) -
    old-style archive.subj-class/YYMMNNN (NNN = 3-digit), new-style since
    2007-04 is YYMM.NNNN or YYMM.NNNNN with optional "vN" version suffix.
    The arXiv help page records that new-style numbers were zero-padded
    to 4 digits (NNNN) from 2007-04 through 2014-12 and to 5 digits
    (NNNNN) from 2015-01 onward; a well-formed identifier must therefore
    carry the digit count that matches its era. The same page records
    that the old-style scheme was in use only from 1991-08 (the launch
    month of hep-th, arXiv's first archive) through 2007-03 inclusive;
    an old-style YYMM outside that window was never issued.
  * ORCID (support.orcid.org) - 16 digits grouped 4-4-4-4 by hyphens,
    final character is checksum computed with ISO 7064 Mod 11,2 ("X"
    represents 10).
  * ISBN-10 (ISO 2108) - 10 digits, final a checksum (digit or "X")
    computed as sum_{i=1..9} i*d_i mod 11.
  * ISBN-13 (ISO 2108) - 13 digits, must begin with the GS1 Bookland
    prefix 978 or 979 (the two prefixes allocated to the ISBN agency),
    final digit a checksum computed as
    10 - (sum_{i=0..5}(d_{2i}) + 3*sum_{i=0..5}(d_{2i+1})) mod 10, with
    the result 10 mapping back to 0.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from .types import current_date


@dataclass(frozen=True)
class ValidationResult:
    """Result of validating one identifier string.

    ``ok`` is True when the identifier is well-formed. ``reason`` is a
    short, stable, machine-readable code when it is not; ``detail`` is a
    human-readable sentence suitable for a report.
    """

    ok: bool
    reason: str = ""
    detail: str = ""


# ---------------------------------------------------------------------------
# DOI
# ---------------------------------------------------------------------------

# A DOI prefix is literally "10." followed by one or more digits, optionally
# with dotted sub-registrant codes (e.g. 10.1000, 10.1038, 10.1145.1234).
# The suffix starts after the first slash and runs to the end of the DOI
# string; per the DOI Handbook section 2.5.1 it may contain any printable
# character except whitespace.
_DOI_PREFIX_RE = re.compile(r"^10\.\d+(?:\.[A-Za-z0-9]+)*$", re.ASCII)
# Characters that must NOT appear in a DOI. The handbook requires the
# suffix to contain only printable, non-whitespace characters: this covers
# C0 controls and space (0x00-0x20), DEL (0x7F), and the C1 control range
# (0x80-0x9F). Printable non-ASCII characters remain allowed.
_DOI_FORBIDDEN_RE = re.compile(r"[\x00-\x20\x7f-\x9f]", re.ASCII)


def validate_doi(s: str) -> ValidationResult:
    """Check that ``s`` is a well-formed DOI.

    Does NOT verify that the DOI resolves - this is an offline tool.
    """
    if not isinstance(s, str) or not s:
        return ValidationResult(False, "empty", "empty DOI string")
    if "/" not in s:
        return ValidationResult(
            False, "no-slash",
            "DOI must contain a '/' separating prefix and suffix",
        )
    prefix, _, suffix = s.partition("/")
    if not _DOI_PREFIX_RE.match(prefix):
        return ValidationResult(
            False, "bad-prefix",
            "DOI prefix must match 10.<digits>[.<digits>...]",
        )
    if not suffix or not suffix.strip():
        return ValidationResult(
            False, "empty-suffix",
            "DOI suffix is empty or whitespace-only",
        )
    if _DOI_FORBIDDEN_RE.search(s):
        return ValidationResult(
            False, "forbidden-char",
            "DOI contains whitespace or ASCII control characters",
        )
    return ValidationResult(True)


# ---------------------------------------------------------------------------
# arXiv ID
# ---------------------------------------------------------------------------

# New-style arXiv: YYMM.NNNN or YYMM.NNNNN, optional vN version suffix.
# info.arxiv.org/help/arxiv_identifier.html specifies 4-digit NNNN before
# 2015-01 and 5-digit NNNNN from 2015-01 onward; we accept both.
_ARXIV_NEW_RE = re.compile(
    r"^(\d{2})(\d{2})\.(\d{4,5})(v\d+)?$", re.ASCII,
)

# Old-style arXiv: archive.subj-class/YYMMNNN (3-digit NNN), for example
# "hep-th/9901001" or "math.AG/0601001". Archive names are lower-case letters
# and hyphens. The cond-mat and physics archives keep their subject class in
# the metadata, so "cond-mat.stat-mech/0601001" is not a valid number.
_ARXIV_OLD_RE = re.compile(
    r"^([a-z][a-z\-]+(?:\.[A-Z]{2})?)/(\d{2})(\d{2})(\d{3})(v\d+)?$",
    re.ASCII,
)


def _check_arxiv_version(ver: Optional[str]) -> Optional[ValidationResult]:
    """Validate the optional ``vN`` suffix of an arXiv identifier.

    arXiv's public identifier scheme numbers revisions from v1 upward with
    no leading zeros (info.arxiv.org/help/arxiv_identifier.html). Returns
    None when the suffix is absent or well-formed; otherwise a failing
    ValidationResult. The leading-zero case is checked before the
    zero-value case so "v01" reports as a leading-zero defect rather than
    collapsing to zero.
    """
    if ver is None:
        return None
    digits = ver[1:]  # strip the leading 'v'
    if len(digits) > 1 and digits[0] == "0":
        return ValidationResult(
            False, "bad-version",
            "arXiv version suffix '" + ver
            + "' has a leading zero; versions are numbered without padding",
        )
    if digits == "0":
        return ValidationResult(
            False, "bad-version",
            "arXiv version suffix 'v0' is not valid;"
            " versions start at v1",
        )
    return None


def validate_arxiv_id(
    s: str,
    current_year: Optional[int] = None,
    current_month: Optional[int] = None,
) -> ValidationResult:
    """Check that ``s`` is a well-formed arXiv identifier.

    A number later than the current month is refused. The month comes from
    the system clock; with only ``current_year`` it counts as December.

    Does NOT check that the paper exists.
    """
    current_year, current_month = current_date(current_year, current_month)
    if not isinstance(s, str) or not s:
        return ValidationResult(False, "empty", "empty arXiv ID")
    s = s.strip()
    # Strip a leading "arXiv:" if present - common in BibTeX fields.
    if s.lower().startswith("arxiv:"):
        s = s[6:]
    m = _ARXIV_NEW_RE.match(s)
    if m:
        yy, mm, _nnnnn, ver = m.groups()
        month = int(mm)
        if month < 1 or month > 12:
            return ValidationResult(
                False, "bad-month",
                "arXiv ID month " + mm + " is not 01-12",
            )
        year = 2000 + int(yy)
        if year < 2007 or (year == 2007 and month < 4):
            return ValidationResult(
                False, "pre-2007-new-style",
                "new-style arXiv IDs begin 2007-04; " + s
                + " claims an earlier date",
            )
        # arXiv's identifier scheme zero-pads the number to 4 digits
        # through 2014-12 and to 5 digits from 2015-01 onward
        # (info.arxiv.org/help/arxiv_identifier.html). A mismatch
        # between the stated date and the digit count means the ID was
        # never issued by arXiv - either a typo or a fabrication.
        n_digits = len(_nnnnn)
        expected_digits = 4 if year <= 2014 else 5
        if n_digits != expected_digits:
            era = "pre-2015" if year <= 2014 else "2015 onward"
            return ValidationResult(
                False, "bad-ndigits-for-era",
                "arXiv ID " + s + " has a " + str(n_digits)
                + "-digit number; " + era + " identifiers are zero-padded"
                " to " + str(expected_digits) + " digits",
            )
        bad_ver = _check_arxiv_version(ver)
        if bad_ver is not None:
            return bad_ver
        # The date comes last: a number with a wrong shape is wrong on
        # every date.
        if year > current_year:
            return ValidationResult(
                False, "future-year",
                "arXiv ID year " + str(year)
                + " is in the future (current year "
                + str(current_year) + ")",
            )
        if year == current_year and month > current_month:
            return ValidationResult(
                False, "future-month",
                "arXiv ID month " + str(year) + "-" + mm
                + " is in the future (current month " + str(current_year)
                + "-" + str(current_month).zfill(2) + ")",
            )
        return ValidationResult(True)
    m = _ARXIV_OLD_RE.match(s)
    if m:
        _archive, yy, mm, _nnn, ver = m.groups()
        month = int(mm)
        if month < 1 or month > 12:
            return ValidationResult(
                False, "bad-month",
                "arXiv old-style month " + mm + " is not 01-12",
            )
        # arXiv's old-style scheme was in use only from 1991-08 (the
        # launch month of hep-th, arXiv's first archive) through 2007-03
        # inclusive; the new-style scheme took over on 2007-04-01 per
        # info.arxiv.org/help/arxiv_identifier.html. YY 91-99 maps to
        # 1991-1999 and YY 00-07 maps to 2000-2007; any other YY was
        # never issued as an old-style identifier.
        yy_int = int(yy)
        if 91 <= yy_int <= 99:
            year = 1900 + yy_int
        elif 0 <= yy_int <= 7:
            year = 2000 + yy_int
        else:
            return ValidationResult(
                False, "old-style-out-of-era",
                "arXiv old-style ID " + s + " has YY=" + yy
                + "; old-style was issued only 1991-08 through 2007-03",
            )
        if year == 1991 and month < 8:
            return ValidationResult(
                False, "old-style-out-of-era",
                "arXiv old-style ID " + s + " claims " + str(year) + "-"
                + mm + "; hep-th (the first archive) launched 1991-08",
            )
        if year == 2007 and month > 3:
            return ValidationResult(
                False, "old-style-out-of-era",
                "arXiv old-style ID " + s + " claims " + str(year) + "-"
                + mm + "; old-style ended 2007-03, after which arXiv"
                " switched to new-style",
            )
        bad_ver = _check_arxiv_version(ver)
        if bad_ver is not None:
            return bad_ver
        return ValidationResult(True)
    return ValidationResult(
        False, "bad-format",
        "arXiv ID matches neither new-style (YYMM.NNNN(N)) nor old-style"
        " (archive.subj-class/YYMMNNN)",
    )


# ---------------------------------------------------------------------------
# ORCID - 16 digits, 4-4-4-4 hyphenated, ISO 7064 Mod 11,2 checksum.
# ---------------------------------------------------------------------------

_ORCID_SHAPE_RE = re.compile(
    r"^(\d{4})-(\d{4})-(\d{4})-(\d{3}[\dX])$", re.ASCII,
)


def _orcid_checksum_ok(digits_15: str, last: str) -> bool:
    """ISO 7064 Mod 11,2 - public algorithm.

    total = 0; for each digit left-to-right: total = (total + d) * 2.
    result = (12 - (total mod 11)) mod 11. "10" is written "X".
    """
    total = 0
    for ch in digits_15:
        total = (total + int(ch)) * 2
    remainder = total % 11
    check = (12 - remainder) % 11
    expected = "X" if check == 10 else str(check)
    return expected == last


def validate_orcid(s: str) -> ValidationResult:
    """Check that ``s`` is a well-formed ORCID iD."""
    if not isinstance(s, str) or not s:
        return ValidationResult(False, "empty", "empty ORCID string")
    s = s.strip()
    # Strip a URL prefix if present.
    for prefix in ("https://orcid.org/", "http://orcid.org/", "orcid.org/"):
        if s.startswith(prefix):
            s = s[len(prefix):]
            break
    m = _ORCID_SHAPE_RE.match(s)
    if not m:
        return ValidationResult(
            False, "bad-shape",
            "ORCID must be 16 characters grouped 4-4-4-4 with digits"
            " and a final digit or 'X'",
        )
    g1, g2, g3, g4 = m.groups()
    digits_15 = g1 + g2 + g3 + g4[:3]
    last = g4[3]
    if not _orcid_checksum_ok(digits_15, last):
        return ValidationResult(
            False, "bad-checksum",
            "ORCID checksum (ISO 7064 Mod 11,2) does not match the digits",
        )
    return ValidationResult(True)


# ---------------------------------------------------------------------------
# ISBN-10 / ISBN-13 - mod-11 and mod-10 per ISO 2108.
# ---------------------------------------------------------------------------


# ISO 2108 reserves two GS1 Bookland prefixes for the ISBN agency: 978
# (allocated 1986, the original Bookland range) and 979 (allocated 2007
# for additional capacity; also used for ISMN under 979-0). A 13-digit
# EAN with any other prefix passes the Mod-10 checksum but is not an
# ISBN - it is a different barcode (e.g. a product code or an ISSN-13).
_ISBN13_PREFIXES = ("978", "979")

# str.isdigit() also accepts superscripts and the digits of other scripts.
_DIGITS = "0123456789"


def _clean_isbn(s: str) -> str:
    """Strip ISBN prefix, hyphens, and spaces. Keep X as uppercase."""
    s = s.strip()
    for prefix in ("ISBN:", "ISBN", "isbn:", "isbn"):
        if s.startswith(prefix):
            s = s[len(prefix):].lstrip(" \t-")
            break
    return s.replace("-", "").replace(" ", "").upper()


def _isbn10_checksum_ok(d: str) -> bool:
    total = 0
    for i, ch in enumerate(d, start=1):
        if i == 10 and ch == "X":
            total += 10 * 10
            continue
        if ch not in _DIGITS:
            return False
        total += i * int(ch)
    return total % 11 == 0


def _isbn13_checksum_ok(d: str) -> bool:
    total = 0
    for i, ch in enumerate(d):
        if ch not in _DIGITS:
            return False
        n = int(ch)
        total += n if i % 2 == 0 else 3 * n
    return total % 10 == 0


def validate_isbn(s: str) -> ValidationResult:
    """Check that ``s`` is a well-formed ISBN-10 or ISBN-13."""
    if not isinstance(s, str) or not s:
        return ValidationResult(False, "empty", "empty ISBN string")
    cleaned = _clean_isbn(s)
    if len(cleaned) == 10:
        if not _isbn10_checksum_ok(cleaned):
            return ValidationResult(
                False, "bad-isbn10-checksum",
                "ISBN-10 mod-11 checksum does not match",
            )
        return ValidationResult(True)
    if len(cleaned) == 13:
        if not cleaned.startswith(_ISBN13_PREFIXES):
            return ValidationResult(
                False, "bad-isbn13-prefix",
                "ISBN-13 must begin with the GS1 Bookland prefix 978 or 979"
                " (ISO 2108); got '" + cleaned[:3] + "'",
            )
        if not _isbn13_checksum_ok(cleaned):
            return ValidationResult(
                False, "bad-isbn13-checksum",
                "ISBN-13 mod-10 checksum does not match",
            )
        return ValidationResult(True)
    return ValidationResult(
        False, "bad-length",
        "ISBN must be 10 or 13 digits after stripping punctuation; got "
        + str(len(cleaned)),
    )


__all__ = [
    "ValidationResult",
    "validate_doi",
    "validate_arxiv_id",
    "validate_orcid",
    "validate_isbn",
]
