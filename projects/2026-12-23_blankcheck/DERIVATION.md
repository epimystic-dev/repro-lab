# Where the rules of blankcheck come from

## Read this first

The questions that blankcheck asks were derived from the DIYAN Sciences, eight sciences by
Devaraj S. The layers used belong to two of them, Dimensions (D) and Dimensional Universe (X).
"X91, 91.12" means layer 91 of Dimensional Universe, section 91.12.

What this page is evidence for:

- It shows which passage led to which rule, so that anyone with the books can check the step.

What it is not evidence for:

- It does not show that the tool works. Only tests on tables can show that.
- It does not show that the books are right, and the tool does not test them. What the books say
  is reported here as their author's claims.
- It does not show that the books speak about results tables. They do not. The layers used here
  speak about dimensions, effects and undertakings. None of them mentions blanks in a table or
  averages. Carrying a thought over to a table is this project's step, and a reader may find a step
  too long.
- It does not show that a rule could only be found this way. Several could be reached from ordinary
  statistical practice; see [below](#where-this-meets-existing-work).

Nothing here speaks for the author of the books.

## From the layers to the rules

The third column gives the content in this project's words. The books' own wording appears only in
the last section.

| Rule or step | Layer, section | What the layer says, in other words | What was built from it |
|---|---|---|---|
| BLK-001, a gap is not a 0 | X0, 0.3; D0, 0.2 and 0.10 | Where the relation has not arisen there is no value at all, which differs from a value of zero. To say zero, counting must already be possible. | An average that treats cells without a number as 0 contradicts the table it stands under. |
| BLK-002, a printed 0 is a reading | D0, 0.10; X91, 91.74 | Naming a zero already uses the scale. An activity can take place and have no success to show. | An average that skips printed zeros treats readings as absences. |
| BLK-003 and BLK-005, count rows and numbers separately | D3, 3.5 and 3.10 | Something can be there while no measure of it exists. | An average that leaves gaps out is reported as "7 of 10" unless its count is stated. A count of rows is not a count of numbers. |
| BLK-004, and the value under every other reading | X52, 52.7 and 52.12 | Judge by the result that is there and not by what was intended, and name what is left over. | The message gives the value of the main readings and, where it is plausible, what the gaps would have to hold for the printed number to be right. |
| BLK-006, compare on a shared basis | X90, 90.23 and 90.24; X52, 52.21 and 52.92 | Effects can be compared only through one common criterion. Equal counts can hide different members. | Two averages are compared again on the cells that both have. |
| BLK-007, an average over unfinished cells | X91, 91.8, 91.9 and 91.35; X83, 83.57 | To claim that something is complete, its whole scope must be covered. Open work prevents closing. | A printed average claims a complete set. Cells marked "running" contradict that. |
| BLK-008, a number that is no reading | D3, 3.7 and 3.10 | To measure is to compare at least two things by something that stays fixed. Where there is nothing to compare, nothing was measured. | 0 out of 0 is not a result; -999 lies outside the scale of all other numbers; a run that did not take place has no reading. |
| BLK-009, and marks are kept apart before anything is computed | D4, 4.9; D3, 3.20 | Differences in kind come before any quantity, and two conditions of absence must not be merged. | Averages are also tried with some kinds of gap as 0 and others left out. Several unexplained marks are reported. |
| BLK-010, a zero that is a balance | X52, 52.77 and 52.106; X90, 90.16 | A property can end where it began although much took place in between. | The gains and the losses are printed beside the 0. |
| BLK-011, the check on `ended` | X91, 91.12, 91.31 and 91.119 | Only what was active can have ended. A pause is not an end. | A number must come before the mark, and none after it. |
| Codebook words `does-not-apply` and `not-measured` | X0, 0.9; D0, 0.8; D3, 3.20 | That nothing applies is one condition; that something is there without a measure is another. | The first takes the row out of the expected count, the second keeps it in. |
| Questions behind the codebook meanings, in the order of the README | D4, 4.39; D3, 3.10; X91, 91.2 | First no relation at all, then nothing against one, then something present without measure, then a relation that can be measured. Ending is a different question again. | Does a number apply here, is it still open, is it there but not measured, is it a reading, has the series ended. No code depends on the order. |
| No meaning is inferred from a gap; `unknown` is a legal answer; `not-yet` is a word of its own | D1, 1.9 and 1.18; X83, 83.50 | That something is absent neither forbids it nor promises it. What cannot be decided is to be called undecided. | The tool reports how gaps were treated, never why they are there. |
| BLK-012, a question instead of a guess, and the verdict `unknown` | X62, 62.43; X83, 83.50 | Do not claim more precision than the record supports, and call undecided what is undecided. | Where no set of cells, or more than one, gives the printed average, or its digits do not separate the readings, the tool says so and asks. |
| No gap is ever filled in | X62, 62.46 | Comparing two records must not invent what happened in between. | There is no imputation, no carrying forward, and no option for either. |
| Trailing gaps are never read as "ended" | X62, 62.102; X91, 91.88 | A stretch without a record does not prove that activity stopped. | Only a mark that the author declared can mean `ended`. |

BLK-000 is missing from the table because it has no source in the books.

### Where a short summary of the layers would mislead

Three points in which the text is narrower than it is easy to remember. The rules follow the text.

1. **What a measurement needs is listed in D3, not in D4.** D4 (4.5 and 4.40) names relation,
   distance and orientation as the ground of dimension in space. D3 (3.10) lists the needs of a
   measurement, and the list differs. BLK-008 therefore rests on D3.
2. **"Ended" asks for more than a stop.** X91 (91.119) says that missing activity alone does not
   show an end. An earlier activity, a complete scope and a real closing are needed as well. So the
   tool never finds an end by itself.
3. **A balance cannot be read off a single zero.** X52 needs a named property, a starting state and
   two opposing effects that took place. BLK-010 therefore speaks only about averages and totals
   whose parts are shown.

## Ours, not the books'

- Everything about tables, averages, totals, medians, rows, columns, labels and claims.
- The ways of taking an average, their names, the rounding rule, and the argument that the reading
  really used always fits if three conditions hold.
- How the cells that an average covers are found from complete data, and the sets that are tried.
- All word lists and all limits, such as five findings per line or 60 characters per number.
- "Complete rows only", the test for codes such as -999, and the test for a zero far from all other
  numbers.
- The severities, the verdicts, the exit codes, the messages and the hints. That counting a gap as 0
  deserves HIGH is this project's judgement.
- BLK-000 and everything about unreadable input: the engineering contract of this lab.
- Two of the three cases of BLK-011, a mark that is not declared and an average that ignores the
  declaration. Holding a table to what its author declared is plain practice.
- The public standards named beside the rules. The books do not cite them.

## Where this meets existing work

Most of the single thoughts are well known outside the books, and this project claims none of them
as new.

- **Missing is not zero.** The OpenDocument formula standard treats an empty cell as a state of its
  own. Statistical packages have had missing values, some with several kinds, for decades.
- **Kinds of missing.** The SDMX code list for observation status separates values that cannot exist
  from values that exist and were not collected, and has a code for provisional ones. Statistics
  Norway's table signs separate not applicable, not available and not yet available, and nil. The
  codebook here is a small relative of these.
- **Say how many.** STROBE and CONSORT ask authors to report how many values are missing or
  available.
- **Compare on a shared basis.** Comparing only complete cases is an old habit in statistics, with
  known costs. Himmi et al. (Findings of EMNLP 2024) treat rankings of systems with missing scores in
  depth. BLK-006 does much less.
- **Check a printed number against its parts.** GRIM and related tests ask whether a published mean
  is possible for a given sample size.

What a short search did not find is a tool that works backwards from a printed average to the
treatment of the empty cells. That is weak evidence, and it does not mean that there is none. The
links to the sources are in the README.

## Quotations

The quoted sentences in this section are (c) Devaraj S, DIYAN Sciences, CC BY-NC-ND 4.0,
https://sarvasunya.com, used with the author's permission. They are not covered by this project's
licence. They stand here only to document the source. The code, the messages, the README and the
examples contain no text from the books.

| Layer, section | Quotation | Used for |
|---|---|---|
| X0, 0.3 | "It does not contain a dimension whose value has become zero." | BLK-001 |
| X0, 0.9 | "It contains no dimensional frame from which space could be treated as an unmeasured region." | `does-not-apply` against `not-measured` |
| D1, 1.9 | "Absence is not prohibition." | no meaning is inferred from a gap |
| D1, 1.18 | "Just as dimensionality is not prohibited, dimensionality is not compelled." | `not-yet` is a word of its own |
| D3, 3.7 | "A measurement without comparison would measure nothing." | BLK-008 |
| D3, 3.10 | "Space can therefore exist while remaining completely unmeasured." | BLK-003, BLK-005 |
| X52, 52.106 | "Zero net change in one property does not establish zero dimensional activity." | BLK-010 |
| X62, 62.46 | "Temporal Comparison Must Not Invent Unobserved Dimensional Steps." | no gap is filled in |
| X83, 83.50 | "Uncertainty Must Not Be Replaced With an Unsupported Terminal Classification." | BLK-012, `unknown` |
| X90, 90.23 | "Effect comparability concerns whether contributions can be assessed through a common target and criterion." | BLK-006 |
| X91, 91.8 | "An Incomplete Scope Cannot Support a Complete Terminality Claim." | BLK-007 |
| X91, 91.12 | "A Function Never Activated Must Not Automatically Be Classified as Having Completed an Operational Episode." | BLK-011, `ended` |

Each quotation was compared with the text of its section by a program, with white space made equal.
