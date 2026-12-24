# blankcheck

> Says what the averages in a results table did with the empty cells and the zeros: left them
> out, counted them as 0, or something else. Offline, standard library only.

A table of results has gaps, and under it stands an average. The average does not say what
happened to the gaps, and the answer can change who comes first. blankcheck recomputes each
average in every usual way and tells you which way gives the printed number.

`examples/results.csv` holds ten tasks and three models:

```
task,model_a,model_b,model_c
t01,71.2,69.0,70.1
t02,65.4,,64.0
t03,80.3,78.9,
t04,55.0,,54.2
t05,90.1,88.7,89.9
t06,62.7,61.0,63.3
t07,58.8,,57.5
t08,77.4,76.1,75.0
t09,69.9,68.2,70.4
t10,73.5,72.6,71.8
mean,70.4,73.5,61.6
```

No installation is needed. From this folder, with Python 3.9 or later:

```
$ python -m blankcheck examples/results.csv
HIGH BLK-001 examples/results.csv:12 [mean / model_c]: mean of model_c = 61.6 counts 1 cell without a number as 0 (1 blank). Left out, it would be 68.5.
    hint: if these cells should score 0, write 0 in them; if not, leave them out
    cite: OpenDocument 1.3 part 4, sections 4.7 and 6.3.7
MEDIUM BLK-003 examples/results.csv:12 [mean / model_b]: mean of model_b = 73.5 uses 7 of 10 rows, and no count says so (3 blank). With the gaps as 0 it would be 51.4.
    hint: state the count, for example 'mean (n=7)', or in a row or column n
    cite: STROBE items 12(c) and 14(b); CONSORT item 26 (numbers analysed)
MEDIUM BLK-006 examples/results.csv:12 [mean]: model_b has the larger mean (73.5 from 7 rows; model_a has 70.4 from 10), but on the 7 they share model_a is larger: 75.0 to 73.5.
    hint: compare averages over the same cells, or print the shared average as well
    cite: Himmi et al., Handling Missing Scores in Benchmarks (Findings of EMNLP)

examples/results.csv: 10 rows and 1 summary row, 3 number columns, gaps in 2 of them
           numbers  without a number  mean, left out  mean, as 0
  model_b  7 of 10  3 blank                    73.50       51.45
  model_c  9 of 10  1 blank                    68.47       61.62

blankcheck: unhealthy; files=1 findings=3 high=1 medium=2 info=0
(exit code 2)
```

In plain words:

- `model_c` has one empty cell, and its average counted that cell as a score of 0.
- `model_b` has three empty cells, and its average left them out. So one row of averages treats
  gaps in two ways.
- `model_b` looks best with 73.5. On the seven tasks that `model_a` and `model_b` both have,
  `model_a` is ahead.

The small table at the end shows, for every column with gaps, what the average over all its rows
would be either way, or `-` where the file averages only groups of rows.

## Why this exists

**The same table gives two averages, and software picks one without saying so.** In the open
standard for spreadsheet formulas an average over a range skips an empty cell, while a reference to
that cell, used as a number, gives 0. So `AVERAGE(B2:B11)` leaves the gap out, and
`(B2+B3+...+B11)/10` counts it as 0
([OpenDocument 1.3, part 4](https://docs.oasis-open.org/office/OpenDocument/v1.3/os/part4-formula/OpenDocument-v1.3-os-part4-formula.html),
sections 4.7, 6.3.5 and 6.3.7). The printed number does not show which one was used.

**There is no agreed sign for "no number".** A hyphen means nil at
[Statistics Norway](https://www.ssb.no/english/symbols.html), but "null or not applicable" in the
[Japan Statistical Yearbook](https://www.stat.go.jp/english/data/nenkan/70nenkan/zenbun/en70/book/pageindices/index8.html).

blankcheck does not guess why a cell is empty. It works out what the average took it to mean, and
whether that was right is for the author to say.

## Quick start

```
python -m blankcheck examples/results.csv
python -m blankcheck examples/healthy.csv --json
```

The exit code is 0 only if there is nothing to look at. To get a `blankcheck` command as well:
`python -m pip install -e .`

### A question instead of a guess

`examples/leaderboard.csv` has its averages in the last column, and a `size` that is no score.

```
model,size,MATH,CODE,QA,LOGIC,Average
alpha,7.0,71.2,65.4,80.3,55.0,68.0
beta,13.0,69.0,-,78.9,-,74.0
gamma,70.0,70.1,64.0,-,54.2,47.1
delta,7.0,60.0,0.0,70.0,50.0,60.0
```

```
$ python -m blankcheck examples/leaderboard.csv
MEDIUM BLK-012 examples/leaderboard.csv [Average]: Average is not tested, because neither all columns before it nor those since the last summary give its numbers. What does it cover?
    hint: --average "Average=MATH..LOGIC" if it covers these columns; --label "Average=data" if it is a column of data, --label "Average=other" if it is something else
    cite: consistency

examples/leaderboard.csv: 4 rows, 6 number columns, gaps in 3 of them
         numbers  without a number  mean, left out  mean, as 0
  CODE    3 of 4  1 "-"                      43.13       32.35
  QA      3 of 4  1 "-"                      76.40       57.30
  LOGIC   3 of 4  1 "-"                      53.07       39.80

blankcheck: unknown; files=1 findings=1 high=0 medium=1 info=0
(exit code 1)
```

The numbers of `alpha`, the only complete row, do not fit all columns, so the tool asks. The
question names the option that settles it:

```
python -m blankcheck examples/leaderboard.csv --average "Average=MATH..LOGIC"
```

Now the tool reports that the average of `gamma` counts a gap as 0 (BLK-001), that of `delta` skips a
printed 0 (BLK-002), that of `beta` leaves two gaps out without saying so (BLK-003), and that `beta`
is not ahead of `alpha` on the scores both have (BLK-006).

### A number from a paper

`examples/runs.jsonl` holds 40 runs, one object per line, for example
`{"id": "t07", "solved": null, "status": "timeout"}`. A paper about them says "66.7% solved":

```
python -m blankcheck examples/runs.jsonl --claim solved=66.7%
```

This number uses 33 of the 40 rows, and no count was given with it (BLK-003). Had the paper said
57.9%, it would be BLK-001: that counts the five timeouts as 0 and leaves the two skipped runs out. No
reading gives 61.0%, and that would be BLK-004.

A zero can also be no result. In `examples/report.csv`, a classification report, one class has no
examples, so its recall of 0.00 says nothing, but the macro average counts it (BLK-008):

```
python -m blankcheck examples/report.csv --label "weighted avg=other"
```

All example data is invented.

## What it checks

| Rule | Severity | Title | What it flags | Public source |
|---|---|---|---|---|
| BLK-000 | HIGH | input not read | the file was refused, or a printed average, or a cell that a tested average or a claim needs, could not be read | RFC 4180 section 2; RFC 8259 sections 4, 6 and 8.1 |
| BLK-001 | HIGH | empty cells counted as zero | the printed number comes out only if some or all cells without a number count as 0 | OpenDocument 1.3 part 4, sections 4.7 and 6.3.7 |
| BLK-002 | HIGH | printed zeros left out | the printed number comes out only if zeros that the table shows are skipped | OpenDocument 1.3 part 4, sections 4.7 and 6.3.7 |
| BLK-003 | MEDIUM | average over fewer cells than shown | the gaps were left out and nothing says how many numbers were used, or only the rows without any gap were used | STROBE items 12(c) and 14(b); CONSORT item 26 |
| BLK-004 | MEDIUM | no single reading explains the number | the average covers gaps or zeros, and either no way of treating them gives the printed number, or several unusual ways do; or a number given with `--claim` is wrong | consistency |
| BLK-005 | MEDIUM | count of rows given as count of numbers | the stated `n` is the number of rows, but fewer rows hold a number | CONSORT item 26 |
| BLK-006 | MEDIUM | order changes on the shared cells | one average is larger than another, but smaller on the cells that both have; also for a total that lacks a result marked `timeout`, `failed` and the like | Himmi et al., Handling Missing Scores in Benchmarks |
| BLK-007 | MEDIUM | average over unfinished cells | the average covers cells marked `running`, `TBD`, `pending` and the like | SDMX code list for observation status 2.3, code P |
| BLK-008 | MEDIUM | a number that may stand for "no number" | -999 far outside all other numbers; a rate of 0 where the count is 0; a 0 on a row marked `skipped`; a 0 far from all other numbers in a column with gaps | SDMX code list for observation status 2.3, codes O, M and L |
| BLK-009 | MEDIUM | several unexplained marks | one column writes "no number" in two or more ways, such as blank and `NA`, and nothing explains them (quiet for a limit such as `<0.05`, for words that say what happened, such as `timeout` beside `out of memory`, for the usual marks such as `NA`, `-` and `OOM` if the count is stated, for p-values, and for rows and columns that no average covers) | SDMX code list for observation status 2.3, codes O, M and L |
| BLK-010 | INFO | a zero that is a balance | an average or total of 0 in which gains and losses cancel | consistency |
| BLK-011 | HIGH | table and codebook disagree | only with `--codebook`: a mark that is not declared, an average that ignores the declaration, or a number after a mark that says "ended" | the codebook itself |
| BLK-012 | MEDIUM | the numbers do not settle it | a question: nothing shows which cells an average covers, or whether it left the gaps out or counted them as 0, or a column that seems to hold results was not read. The verdict is `unknown` until the table or an option settles it | consistency |

HIGH means that a reader who recomputes the number does not get it, and the file shows why. MEDIUM
means that something is left unsaid or that the cause is not certain.

The sources: [STROBE](https://www.strobe-statement.org/checklists/) and
[CONSORT](https://journals.plos.org/plosmedicine/article?id=10.1371/journal.pmed.1004587) (say how
many values are missing, and the number analysed);
[SDMX observation status](https://sdmx.org/wp-content/uploads/CL_OBS_STATUS_v2_3-for-publication.docx)
(codes for kinds of missing value);
[Himmi et al., Findings of EMNLP 2024](https://aclanthology.org/2024.findings-emnlp.688/) (ranking
systems that lack some scores). They explain why a rule is worth having. None of them defines the
rule, and passing blankcheck is not compliance with any of them.

## How it finds the answer

**First: what does an average cover?** The numbers decide, not the label.

- A row or column is tried as an average if its label holds a word such as `mean`, `average`,
  `median`, `total` or `overall`. Without such a word it has to be the mean of those before it in
  every complete place, in at least two, and so exactly that chance is ruled out.
- For a row these sets are tried: all rows before it, the rows since the last summary, the rows with
  the same text in the first column, and all rows of the file. For a column: all number columns
  before it, and those since the last summary. Lines such as `SD`, `max` or `n` beside an average,
  and lines that could not be placed themselves, are tried as data as well.
- A set is taken if it gives the printed number (mean, median or sum) in every place where it has no
  gap, no code such as -999 and no zero that may have been skipped. A total under an average and a
  rate under a total prove nothing either way.
- **If no set fits, or two fit and a gap depends on it, or no place is complete, the tool asks
  (BLK-012).** The hint names the option that settles it.

**Then: what did it do with the gaps?** Over exactly that set, each number is recomputed in these
ways:

| Reading | What is averaged |
|---|---|
| left out | the numbers |
| counted as 0 | the numbers, and 0 for every gap |
| some counted as 0 | the numbers, and 0 for some kinds of gap (such as `failed` but not `NA`), for two to four kinds |
| zeros left out | only the numbers that are not 0 |
| complete rows only | the numbers in rows that have a number in every number column |
| codes counted as numbers | also codes such as -999 |
| as the codebook says | the numbers, and 0 for the marks that the codebook counts as 0 |

A reading fits if it gives the printed number within what rounding allows. If an average was taken in
one of these ways from the values shown, that way always fits. If one that leaves the gaps out and one
that counts them as 0 both fit, the digits cannot tell them apart. That is BLK-012 as well, unless the
count is stated.

**Healthy needs all of this:** every line with a summary word was tested or settled by an option,
every gap in a tested set is accounted for, and no column that seems to hold results went unread. A
table with gaps and no summary line can be healthy; a note then says that there was nothing to test.

## What it reads

`.csv` (comma, semicolon or tab between the cells), `.tsv` and `.tab`, with names in the first line; and
`.jsonl` and `.ndjson`, with one object per line, where nested names are joined with dots, as in
`metrics.score`.

- Text is UTF-8, or UTF-16 with a byte-order mark. Name other encodings with `--encoding`.
- A number may have a sign, an exponent, commas between groups of three digits, `%`, stars or a
  dagger, emphasis such as `**71.3**`, or a spread or share such as `71.3 +/- 0.5` or `60 (50.0%)`, of
  which only the first number is used.
- In a column of numbers every other cell is a gap, and what is written there is its mark.
- A cell such as `1 000`, `12 ms` or `~12` is neither. Where a tested average or a claim needs it,
  that is BLK-000. Elsewhere it is a note, or a question if the file has no average.
- A row without any number but with other text, such as `W-T-L,2-0-0,1-1-0`, `Size,7B,13B` or a
  `Venue`, is left aside with a note. `--label "NAME=data"` makes it a row with gaps.
- A first line that is a label followed only by numbers and gap marks is refused, because a row of
  results would be lost. If the names are years or thresholds, say so with `--header-line 1`.
- A comma before three digits, as in `1,234`, is a mark between thousands, unless other numbers of
  the file show a decimal comma. Where it stays open, a note says so.
- A text column named `status`, `outcome`, `reason`, `failure`, `error` or `exit status` explains
  the gaps, if its words separate them from the numbers.
- The count of an average is taken from its label, as in `mean (n=7)`, from the number itself, as in
  `61.0 (n=3)`, from a row or column `n`, from `--claim`, or from a line beside it that gives the count
  everywhere, whatever its name is.

## The codebook

Optional. A small JSON file in which the author says what each mark means:

```
{
  "blankcheck": 1,
  "marks": {"<null>": "unknown"},
  "reasons": {"timeout": "counts-as-zero", "skipped": "does-not-apply"}
}
```

| Field | Content |
|---|---|
| `blankcheck` | required, the whole number 1 |
| `marks` | the text of a cell, or `<blank>`, `<null>`, `<no key>`, `<no cell>`, `<limit>`, and its meaning |
| `reasons` | a text in the status or reason column, and its meaning |
| `columns` | a column name with a map like `marks`, which is asked first for that column |
| `series` | a list of the columns that identify one series, used for `ended` |

| Meaning | In an average | Also |
|---|---|---|
| `does-not-apply` | left out, and no number is expected | does not cause BLK-003 |
| `not-yet` | left out | BLK-007 if an average covers it |
| `not-measured` | left out | BLK-003 unless the count is stated |
| `measured` | the number stands as written, for example `"0": "measured"` | turns BLK-008 off for this text |
| `counts-as-zero` | counted as 0 | BLK-011 if an average leaves it out |
| `ended` | left out | BLK-003 unless the count is stated; BLK-011 if a number follows, or none came before |
| `unknown` | left out | BLK-003 unless the count is stated |

Marks are compared exactly, so `na` is not `NA`; a declared mark that never occurs is named in a note. A
number can be declared as a mark: `"-1": "not-measured"`. The codebook above is
`examples/codebook.json`. With it, the claim of 66.7% contradicts what the author declared (BLK-011):

```
python -m blankcheck examples/runs.jsonl --claim solved=66.7% --codebook examples/codebook.json
```

## Options

| Option | Effect |
|---|---|
| `--claim STAT:COLUMN=NUMBER` | test a number that is printed elsewhere. STAT is `mean` (default), `median`, `total`, `rate` (share of `true`) or `count` (how many numbers were used). A claim that no reading gives is a finding. Repeatable |
| `--where COLUMN=TEXT` | keep only rows with exactly this text in this column. Repeatable, all must hold |
| `--codebook FILE` | what the marks mean, see above |
| `--average NAME=CELLS` | the row or column NAME averages `FIRST..LAST`, or exactly `A,B,C`, for example `--average "mean=t01..t10"`. A range takes the data between the two and no summaries. Where a name stands in several groups, the nearest one above counts. `line 7` and `column 3` are names too. Repeatable |
| `--label NAME=WHAT` | read rows and columns called NAME as `average`, `median`, `total`, `count`, `data` or `other`; `other` leaves a line out of everything. An `average` still has to be placed by its numbers. Repeatable |
| `--delimiter NAME` | `comma`, `semicolon` or `tab` |
| `--decimal NAME` | `auto` (default), `point` or `comma` |
| `--encoding NAME` | `utf-8`, `utf-16`, `cp1252` or `latin-1` |
| `--header-line N` | the column names are in line N, even if they are numbers |
| `--units` | the line under the names holds units |
| `--max-bytes N` | refuse larger files (default 50000000) |
| `--json` | one JSON document instead of text |
| `--strict` | show INFO findings and let them count |
| `--include-info` | show INFO findings; they do not count |
| `--disable RULE` | switch a rule off. Repeatable. The report names the rules that are off. An unknown id is an error, BLK-000 and BLK-012 cannot be switched off, and a run in which no other rule could change the verdict is refused |
| `--list-rules` | print the rules and what each one looks for |
| `--version`, `--help` | print and stop |

What the user states wins. An `--average` or `--label` that meets no line, or changes nothing in any of
the files, is an error. An option that takes one value may be given once.

### Exit codes

| Code | Meaning |
|---|---|
| 0 | `healthy`: nothing to report, or only INFO findings without `--strict` |
| 1 | `needs-attention`: a MEDIUM finding, or an INFO finding with `--strict`; or `unknown`: a question is open |
| 2 | `unhealthy`: a HIGH finding; or `unknown`: a file could not be read; or a wrong option, claim or codebook |

With several files the worst result counts. Findings go to stdout, error messages to stderr.

### JSON output

One document with the keys `tool`, `version`, `source`, `findings` and `summary`. Each finding has
`rule_id`, `severity`, `message`, `subject`, `line`, `path`, `hint` and `citation`. `summary.files`
lists for each file its columns with gaps (`series`), every average with the value of every reading
and the readings that fit (`averages`), and the `notes`. `summary.disabled` lists the rules that were
switched off. Values are text with fixed decimals.

From Python, the package offers `scan`, `Options`, `ScanResult`, `Finding`, `Severity`, `Verdict`,
`Rule`, `ALL_RULES` and `__version__`:

```python
from blankcheck import Options, scan

result = scan(["examples/runs.jsonl"], Options(claims=("solved=57.9%",)))
for finding in result.findings:
    print(finding.rule_id, finding.severity.value, finding.subject)
# BLK-001 HIGH claim / solved
```

## Honest scope

*Healthy* means that the file was read, that every average was placed or set aside by an option, that
no gap or zero under an average is unexplained, and that none of the other rules that were on found
anything. It does not mean that the gaps are harmless or that the numbers are true.

**Known false alarms**

1. *Failures score 0 by rule.* This is common in benchmarks. If the table shows a blank there, BLK-001
   (HIGH) fires, because nobody can recompute the average from the table. Write the 0, or declare the
   mark `counts-as-zero`. The same holds for a dash that means zero.
2. *Questions about correct tables.* Sizes or ranks among the scores, headings inside a CSV, averages
   of data that is not shown, weighted averages, `Mean (SD)` in a table of patients, and most tables
   with a single number column end in BLK-012 until an option settles them.
3. *Gaps that every reader can see, or that a footnote explains.* BLK-003 still asks for the count.
4. *Columns that measure different things*, such as precision and recall. BLK-006 is then true and
   pointless. Use `--disable BLK-006`.
5. *A true zero far from all other scores*, beside a gap, gives BLK-008. Declare `"0": "measured"`,
   with the text exactly as in the cell.
6. *Two marks in a data file without any average*, such as blank and `NA`. BLK-009 fires there too.
7. *A set that fits by chance.* If only one place is complete, a wrong set can give its number, for
   example a size that lies near the average. This is rare, and `--average` corrects it.

**Limits**

- The tests use invented tables. Published tables come in many more layouts.
- A row in which every cell holds another unknown word is taken for a line of another kind, and only a
  note names it. So is a row of results if none of them is written as a number.
- An average whose label holds no English summary word is found only if at least two places are
  complete. A total without such a word is read as data. Name both with `--label`.
- An average taken after gaps were filled in, or cut off instead of rounded, appears as BLK-004 or
  BLK-012.
- A total that leaves gaps out is not a finding, because a blank there often means that there was
  nothing. If the gap is marked `timeout`, `failed` and the like, a note says so.
- A CSV reader cannot tell an empty field in quotes from an empty field.
- Markdown, LaTeX, spreadsheet and Parquet files are not read. A table of more than 10,000,000 cells
  is refused, and so is one of more than 500,000 of which fewer than one in twenty is filled.
- With more than 100 averages on one line, or very long ones, BLK-006 compares only neighbours in the
  order, and the first with all others.
- The tool never says which treatment is the right one, and never fills a gap.

## Similar tools

A short search found no tool that works backwards from a printed average to the treatment of the
empty cells. That does not prove that there is none. Spreadsheets and data-frame libraries compute
averages with a default for missing values, data validation frameworks enforce declared rules such as
"no nulls here", and consistency tests such as GRIM ask whether a printed mean is possible for a
sample size. In this lab, [evalrunlint](../2026-10-25_evalrunlint/) checks the record of an
evaluation run.

## Where the rules come from

The questions this tool asks were derived from the DIYAN Sciences by Devaraj S, used with the
author's permission. [DERIVATION.md](DERIVATION.md) shows which rule came from where, and what is
this lab's own. The derivation is no evidence that the tool works. Only tests on tables can show
that.

## Development

```
python -m unittest discover -s tests
```

Standard library only, no network. The tests write only to temporary folders outside this one.

## License

MIT. See `LICENSE`. The quotations in DERIVATION.md are not covered by it; see the note there.

---

*Produced by Epimystic, a human-machine hybrid intelligence, under maker-checker.*
