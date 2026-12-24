# doicheck

> **Offline** linter for DOI, arXiv, ORCID, and ISBN identifiers plus BibTeX
> hygiene. Zero network, zero third-party dependencies, standard library only.

## Why this exists

Reference lists hold identifiers that are mistyped or invented. Recent work
on invented references asks live databases: CheckIfExist (arXiv 2602.15871)
queries CrossRef, Semantic Scholar and OpenAlex, and the checkers with a
lookup that the benchmark HALLMARK (arXiv 2607.18360) compares ask live
databases too. Such a check cannot run in offline CI, in a pre-commit hook
without a network, or in an air-gapped research environment.

`doicheck` checks what can be checked without a network: format against the
public spec, and checksum where one is defined. A clean run means the record
is well-formed and internally consistent against the named checklist; it
**never** means the identifiers resolve or that the cited work exists.

## What it checks

Eighteen rules, every one citing its public source, and DOI-000 for a file
or folder that was not checked:

| Rule | Severity | What it flags | Public source |
|---|---|---|---|
| DOI-000 | HIGH | The file cannot be read, the folder cannot be listed, or the check of the file failed with an exception. The other files are still checked. Not a rule: it cannot be disabled | lab contract |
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
| DOI-011 | MEDIUM | `year`, or the first four digits of `date`, is in the future | HALLMARK (arXiv 2607.18360), type `future_date` |
| DOI-012 | MEDIUM | BibTeX field has an empty value | BibTeX user's guide |
| DOI-013 | HIGH | The same cite key twice in one file; BibTeX keeps the first entry and skips the others | BibTeX "Repeated entry" message |
| DOI-014 | MEDIUM | BibTeX field has unbalanced braces | BibTeX user's guide |
| DOI-015 | HIGH | BibTeX `doi` / `eprint` / `isbn` field is not a well-formed identifier | combined |
| DOI-016 | MEDIUM | `crossref` names a key that is in none of the scanned files | BibTeX "bad cross reference" message |
| DOI-017 | MEDIUM | Two cite keys in one file differ only in letter case: one key for BibTeX, two for biber | biber manual, change in 0.9.6 |
| DOI-018 | INFO | `crossref` parent stands before its child in the same file; BibTeX needs it later, biber does not | BibTeX user's guide, cross-referencing |

INFO findings are shown only with `--include-info` or `--strict`, also in
the `--json` report. They change the exit code only with `--strict`.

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
Numbers of other archives, such as PubMed or JSTOR, are skipped. So is an
`isbn` value that has the length of no ISBN, such as two numbers in one field.

These fields are also found in a damaged entry: behind text that is no field,
behind a missing comma or `=`, behind a closing brace too many, and when a
field is given twice. Signs around the name, as in `;doi = {...}` or
`(doi) = {...}`, do not matter, but a letter, a digit, a `_` or a prefix, as in
`xdoi` or `citeulike:doi`, makes it another field. A `%` between two fields begins a
comment up to the end of the line, and a field that is commented out in this
way is not checked. BibTeX itself does not know such comments inside an entry.

A wrong brace or quote can put a field inside the value of the field before
it. A value whose braces do not balance, or whose quote is not closed, is
searched for `doi`, `eprint` and `isbn` fields. In
`note = "N, doi = "11.1234/abc"` the second quote counts as the beginning of
the `doi` value, because `doi =` stands before it and no comma, `#` or end of
the entry behind it. In an entry without a closing brace the last value is
searched too, as its brace may be the one of the entry.

A value that looks correct may have swallowed a field as well, or may just
mention one. In such a value a field counts only where one can begin - behind
a comma, or on a new line at the beginning of the value or behind a closing
brace or quote - and only if there is a digit in it. A plain number without
braces or quotes, as in `doi = 85\%` or `eprint = 0.25`, does not count. So
`the field doi = {10.1234}` in an abstract is not reported, and
`{bad {x} doi = {11.1234/abc}}` without the comma is not either.

An entry without a closing brace is reported (DOI-014) and read up to the next
entry. In documents other than `.bib` and `.bibtex` it ends before that at a
blank line, unless the blank line is inside a value or a field follows it.
Behind a wrong brace or quote it can be impossible to tell what is inside a
value. The entry may then end too early, and a field behind the blank line is
not named; the entry itself is reported in any case.

With DOI-015 switched off (`--disable DOI-015`, or `--only` with other rules),
the rules for running text read these fields. A `doi` field then counts as an
announced DOI, but an `eprint` or `isbn` value is seen only if it says
`arXiv:` or `ISBN` itself. A `doi` value that does not begin with a number like
`11.1234`, such as `n/a` or `12/x`, is reported by DOI-015 only.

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
python -m doicheck --include-info path/to/references.bib  # also show DOI-018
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
- `2` - unhealthy (any HIGH finding), unreadable input, no files read with
  `--strict`, an unknown flag, an unknown rule id after `--only` or
  `--disable`, or an internal error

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
  Unparseable entries are skipped silently: those whose type, right behind the
  `@`, is not made of the letters A to Z only, those without the opening `{` or
  `(` behind the type, and those that begin on a line behind a `%`.
- It does not search all the text behind a closed entry for more fields. It
  does so only where the brackets or a comma right behind the entry show that
  the entry was closed too early, in `.bib` and `.bibtex` files also where a
  field stands right behind it. In other documents it searches only up to the
  next blank line.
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
- DOI-015 fires on a value that quotes a part of another entry with a broken
  identifier, such as `note = {title = {X}, doi = {10.1234}}`, or that lists
  something like `doi = 1/3` behind a comma. It looks like a field that was
  swallowed because of a wrong brace.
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

- **0.2.1** - DOI-011 names HALLMARK (arXiv 2607.18360) as its source, which
  lists a date in the future as a type of invented reference. It named
  CheckIfExist (arXiv 2602.15871) before, which does not speak of future
  years. What is reported has not changed.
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
    of two. It is DOI-015; with DOI-015 switched off, the rules for running
    text report it as before.
  - A `%` comment, a field name such as `citeulike:id` or any other text that
    is not a field no longer hides the fields behind it. Those fields are
    checked like all others, and they are not reported as missing any more.
    A value without braces or quotes ends at a `%` comment.
    A `doi`, `eprint` or `isbn` field is also found inside a value that
    swallowed it, behind a closing brace too many, with a sign such as `;`
    glued to its name, and when it is given twice.
  - An entry without a closing brace no longer hides the entries behind it.
    It is taken to end before the next entry, in documents also at a blank
    line that is not inside a value and has no field behind it.
  - A field without any value at the end of an entry (`doi = }`) is DOI-012.
  - Digits of other scripts and superscript digits are no longer accepted. A
    superscript in an ISBN used to end the run with a traceback.
  - A rule that fails with an exception gives DOI-000 for that file, and the
    other files are still checked. Any other crash exits 2 (it was 1).
  - A folder that cannot be listed gives DOI-000 too. It was skipped silently
    before. If that is expected, name the files instead of the folder.
    Symbolic links to folders are not followed. A folder that a Windows
    junction leads to is read once.
  - A `year` of more than 4,300 digits is DOI-011 like any other future year.
    It was ignored before.
  - An unknown rule id after `--only` or `--disable` exits 2. It was ignored
    before, which switched every rule off after `--only`.
  - Line numbers are right for entries whose key stands on its own line.
  - Building from source needs setuptools 77.0.3 or later, because the package
    states its licence in the current form.
- **0.1.1** - Without `--current-year`, the current year now comes from the
  system clock. `Options()` and `validate_arxiv_id()` use the same default.
  In 0.1.0 it was always 2026, so from 1 January 2027 correct 2027 citations
  would have been reported as being in the future.

## License

MIT. See [LICENSE](LICENSE).

---

*Produced by Epimystic, a human-machine hybrid intelligence, under
maker-checker.*
