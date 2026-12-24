# doicheck

> **Offline** linter for DOI, arXiv, ORCID, and ISBN identifiers plus BibTeX
> hygiene. Zero network, zero third-party dependencies, standard library only.

## Why this exists

Scholarly artifacts fail reproducibility at the citation layer long before
they fail at the data layer. The 2026 wave of hallucinated-reference work
(doi-checker at ACM; BibTeX Verifier; CheckIfExist, arXiv 2602.15871;
HALLMARK, arXiv 2607.18360) has produced several good tools - but every one
of them resolves identifiers against a live registry at scan time, which
rules them out of offline CI, pre-commit hooks, and air-gapped research
environments.

`doicheck` checks what can be checked without a network: format against the
public spec, and checksum where one is defined. A clean run means the record
is well-formed and internally consistent against the named checklist; it
**never** means the identifiers resolve or that the cited work exists.

## What it checks

Eighteen rules, every one citing its public source, and DOI-000 for a file
that was not checked:

| Rule | Severity | What it flags | Public source |
|---|---|---|---|
| DOI-000 | HIGH | The file cannot be read, or a rule failed with an exception. Not a rule: it cannot be disabled | lab contract |
| DOI-001 | HIGH | Announced DOI whose part before the first `/` is not `10.<digits>[.<digits>...]` | DOI Handbook 2.5.1 |
| DOI-002 | HIGH | Announced DOI without `/`, or with nothing after it | DOI Handbook 2.5.1 |
| DOI-003 | MEDIUM | DOI contains whitespace or ASCII control chars | DOI Handbook 2.5.1 |
| DOI-004 | HIGH | arXiv ID with a wrong shape, month, era, digit count or version | arXiv identifier scheme |
| DOI-005 | MEDIUM | arXiv ID dated after the current month, in text or in an `eprint` field | arXiv identifier scheme |
| DOI-006 | HIGH | ORCID failed ISO 7064 Mod 11,2 checksum | ORCID support |
| DOI-007 | HIGH | Announced ORCID iD that is not 4-4-4-4 digits (+ optional X) | ORCID support |
| DOI-008 | HIGH | ISBN-10 failed mod-11 checksum | ISO 2108 |
| DOI-009 | HIGH | ISBN-13 failed mod-10 checksum | ISO 2108 |
| DOI-010 | MEDIUM | BibTeX entry missing a required field for its type, after biblatex names and `crossref` are taken into account | BibTeX user's guide, biblatex manual |
| DOI-011 | MEDIUM | `year`, or the first four digits of `date`, is in the future | 2026 hallucination studies |
| DOI-012 | MEDIUM | BibTeX field has an empty value | BibTeX user's guide |
| DOI-013 | HIGH | The same cite key twice in one file; BibTeX keeps the first entry and skips the others | BibTeX "Repeated entry" message |
| DOI-014 | MEDIUM | BibTeX field has unbalanced braces | BibTeX user's guide |
| DOI-015 | HIGH | BibTeX `doi` / `eprint` / `isbn` field is not a well-formed identifier | combined |
| DOI-016 | MEDIUM | `crossref` names a key that is in none of the scanned files | BibTeX "bad cross reference" message |
| DOI-017 | MEDIUM | Two cite keys in one file differ only in letter case: one key for BibTeX, two for biber | biber manual, change in 0.9.6 |
| DOI-018 | INFO | `crossref` parent stands before its child in the same file; BibTeX needs it later, biber does not | BibTeX user's guide, cross-referencing |

### Where it looks for identifiers

In running text a number counts as an identifier only where the text
announces it, so `Python 3.9/3.10`, `192.168.1.0/24` and `section 4.1/4.2`
are left alone. The announcements are:

- **DOI**: `doi:`, a `doi.org/` link, `\doi{`, or the word `DOI` before a
  number with a slash. Without an announcement, `10.<4 to 9 digits>/...` is
  read as a DOI too, but only DOI-003 can result.
- **arXiv**: `arXiv:`, `arXiv` and a space, or an `arxiv.org/abs/`, `/pdf/`
  or `/html/` link.
- **ORCID**: `ORCID`, `ORCID iD` or an `orcid.org/` link.
- **ISBN**: `ISBN`, `ISBN-10` or `ISBN-13`.

The slash of an announced DOI may be written `%2F`, `\%2F` or `\/`, as in
links, LaTeX and JSON.

Placeholders are not reported: `10.1234/...`, `10.1234/{suffix}`,
`arXiv:YYMM.NNNNN`, `0000-000X-XXXX-XXXX`, `ISBN XXXXXXXXXX`. Neither is the
word ISBN without a digit behind it, as in the head of a table.

In BibTeX entries the `doi`, `eprint` and `isbn` fields are checked as a
whole (DOI-015). Further braces around the whole value, as in
`doi = {{10.1234/x}}`, are ignored. An `eprint` is an arXiv number when
`archiveprefix` or `eprinttype` says so. When neither is present, it is
checked if it contains a dot or a slash and is not a link to another site.
Numbers of other archives, such as PubMed or JSTOR, are skipped.

### Cross-references

An entry with `crossref` inherits the fields that it lacks from the entry it
names, one level deep. For `@inproceedings`, `@conference` and
`@incollection` the `title` of the parent also counts as `booktitle`. The
parent may be in another file of the same run, so pass all files of one
bibliography together.

## Install and run

Python 3.9 or later. No third-party dependencies.

```
python -m pip install -e .
python -m doicheck path/to/references.bib
python -m doicheck --json path/to/references.bib > findings.json
python -m doicheck --disable DOI-003 path/to/references.bib
python -m doicheck --current-date 2026-12 path/to/references.bib
```

Passed a directory, `doicheck` recursively scans files with the extensions
`.bib`, `.bibtex`, `.tex`, `.txt`, `.md`, and `.rst`.

The checks for a date in the future compare with the system clock: DOI-005
with the current month, DOI-011 with the current year. The result can
therefore change when a new month begins, and a machine with a wrong clock
gives wrong results. Pass `--current-date YYYY-MM` to get the same result on
every date. `--current-year YEAR` means December of that year.

### Exit codes

Per the lab-wide CLI contract:

- `0` - healthy (no findings, at least one file read)
- `1` - needs attention (MEDIUM findings only, or INFO under `--strict`,
  or no files read)
- `2` - unhealthy (any HIGH finding), unreadable input, an unknown flag, an
  unknown rule id after `--only` or `--disable`, or an internal error

## Honest scope

**What this tool does:**
- Validates identifier **format** against the public spec of DOI, arXiv,
  ORCID, ISBN.
- Validates **checksums** where one is defined (ORCID Mod 11,2; ISBN-10
  mod-11; ISBN-13 mod-10).
- Checks BibTeX entries for structural defects (required fields,
  duplicate keys, empty values, unbalanced braces, future year, broken
  cross-references).

**What this tool does NOT do:**
- It does not contact Crossref, DataCite, Semantic Scholar, OpenAlex,
  arXiv, or any other registry. A well-formed DOI may still fail to
  resolve.
- It does not detect hallucinated references by cross-checking against a
  database. For that, pair this tool with an online checker.
- It does not parse LaTeX macros or evaluate BibTeX string substitutions.
- It is not a full BibTeX parser - the parser is intentionally forgiving.
  Unparseable entries are skipped silently.
- It does not report a wrong prefix that nothing announces, such as a bare
  `11.1234/abc`, and it reads an announcement only right before the number:
  `**DOI:** 11.1234/abc` is not seen.
- It compares cite keys within one file, although BibTeX reads several files
  as one database.
- It does not predict BibTeX's own warning about a `@proceedings` entry
  without `booktitle`; biblatex accepts such an entry.

**Known false-positive modes:**
- DOI-002 fires on text that names a bare prefix like a DOI, for example
  `doi:10.1234`.
- Text is read line by line, so an identifier that is broken over two lines,
  as in text copied from a PDF, is judged by its first part. DOI-002 fires when
  the line ends before the suffix of an announced DOI begins, and DOI-004,
  DOI-007 and DOI-008 can fire in the same way.
- DOI-005 fires on arXiv IDs with a wrong `--current-date` or
  `--current-year` setting, or on a machine with a wrong clock.
- DOI-011 fires on an article that a journal publishes online late in the
  year under next year's issue date: a correct `year = {2028}` is reported
  until the end of 2027. Pass `--current-year 2028` or `--disable DOI-011`.
- DOI-015 fires on an `eprint` value with a dot or a slash that belongs to
  another archive when the entry does not name the archive. Set `eprinttype`
  or `archiveprefix`.
- DOI-016 fires when the parent entry is in a file that was not passed. Scan
  the files together.
- DOI-017 fires on keys that biber keeps apart. Pass `--disable DOI-017` if
  the file is used with biber only.

A clean run is **origin-valid, not verified-safe**.

## Clean-room

Checksums and formats are derived from the public DOI Handbook, the public
arXiv identifier scheme, the public ORCID identifier spec (ISO 7064 Mod
11,2), the public ISO 2108 (ISBN) standard summary, and the public BibTeX
user's guide. **No reference implementation of any DOI, arXiv, ORCID, ISBN,
or BibTeX validator was read, vendored, or mirrored.** This is an
independent implementation and is not affiliated with or endorsed by the
authors of any such tool.

## Changes

- **0.2.0** - Documents and bibliographies are read the way people write
  them. **Files that passed before can show new findings, and the other way
  round.** Every change in default behaviour:
  - Version ranges, network ranges, ratios and section numbers are no longer
    reported as broken DOIs (DOI-001).
  - Broken identifiers that the text announces are found: a DOI without a
    suffix (DOI-002 could never fire in text), arXiv numbers with a wrong
    digit count, `arXiv 1713.00001` with a space, `arxiv.org` links, and
    ORCID iDs with a wrong shape.
  - Double braces around a `doi`, `eprint` or `isbn` value or an archive name
    are ignored. A correct DOI in double braces used to be DOI-015, and a
    wrong ISBN in double braces used to pass.
  - `eprint` numbers of archives other than arXiv are not judged, and an
    `eprint` without a named archive only if it contains a dot or a slash
    and is not a link to another site.
  - Placeholders for an ISBN and the word ISBN in the head of a table are no
    longer reported (DOI-008).
  - Outside `.bib` and `.bibtex` files, program code such as
    `@param {string} name`, `@media (...)` or `@dataclass(...)` is no longer
    read as a BibTeX entry.
    An entry type that BibTeX does not know counts there only with a key, a
    comma and a field in braces.
  - `date`, `journaltitle` and `institution` are accepted in place of
    `year`, `journal` and `school`. A future year in `date` is DOI-011.
  - Fields inherited through `crossref` are not reported as missing. New
    rules: DOI-016 (unknown parent), DOI-017 (keys that differ only in
    letter case) and DOI-018 (parent before its child, INFO).
  - arXiv numbers are compared with the current month, not only the year. In
    an `eprint` field a future number is now DOI-005 (MEDIUM), not DOI-015
    (HIGH). A number that is malformed as well as future is DOI-004 or
    DOI-015. New option `--current-date YYYY-MM`.
  - A defect in a `doi`, `eprint` or `isbn` field gives one finding instead
    of two.
  - Digits of other scripts and superscript digits are no longer accepted. A
    superscript in an ISBN used to end the run with a traceback.
  - A rule that fails with an exception gives DOI-000 for that file, and the
    other files are still checked. Any other crash exits 2 (it was 1).
  - An unknown rule id after `--only` or `--disable` exits 2. It was ignored
    before, which switched every rule off after `--only`.
  - Line numbers are right for entries whose key stands on its own line.
- **0.1.1** - Without `--current-year`, the current year now comes from the
  system clock. `Options()` and `validate_arxiv_id()` use the same default.
  In 0.1.0 it was always 2026, so from 1 January 2027 correct 2027 citations
  would have been reported as being in the future.

## License

MIT. See [LICENSE](LICENSE).

---

*Produced by Epimystic, a human-machine hybrid intelligence, under
maker-checker.*
