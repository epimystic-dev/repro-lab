"""Complete reports for the example files, fixed before the code was written.

Each entry holds the arguments after ``python -m blankcheck``, the expected standard output
and the expected exit code. The commands run from the project folder.
"""

from __future__ import annotations


RESULTS_0 = (
    ('examples/results.csv',),
    r'''HIGH BLK-001 examples/results.csv:12 [mean / model_c]: mean of model_c = 61.6 counts 1 cell without a number as 0 (1 blank). Left out, it would be 68.5.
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
''',
    2,
)

RUNS_1 = (
    ('examples/runs.jsonl', '--claim', 'solved=66.7%'),
    r'''MEDIUM BLK-003 examples/runs.jsonl [claim / solved]: the claimed mean of solved = 66.7% uses 33 of 40 rows, and no count was given with it (5 "timeout" (null), 2 "skipped" (null)). With the gaps as 0 it would be 55.0%.
    hint: state the count, for example 'mean (n=7)', or in a row or column n
    cite: STROBE items 12(c) and 14(b); CONSORT item 26 (numbers analysed)

examples/runs.jsonl: 40 rows, 1 number column, gaps in 1 of them
           numbers  without a number                        mean, left out  mean, as 0
  solved  33 of 40  5 "timeout" (null), 2 "skipped" (null)           0.667       0.550

blankcheck: needs-attention; files=1 findings=1 high=0 medium=1 info=0
''',
    1,
)

RUNS_2 = (
    ('examples/runs.jsonl', '--claim', 'solved=66.7%', '--codebook', 'examples/codebook.json'),
    r'''HIGH BLK-011 examples/runs.jsonl [claim / solved]: the codebook counts "timeout" as 0, but the claimed mean of solved = 66.7% leaves it out. By the codebook it would be 57.9%.
    hint: correct the table or the codebook
    cite: the codebook given with --codebook

examples/runs.jsonl: 40 rows, 1 number column, gaps in 1 of them
           numbers  without a number                        mean, left out  mean, as 0
  solved  33 of 40  5 "timeout" (null), 2 "skipped" (null)           0.667       0.550

blankcheck: unhealthy; files=1 findings=1 high=1 medium=0 info=0
''',
    2,
)

HEALTHY_3 = (
    ('examples/healthy.csv',),
    r'''examples/healthy.csv: 3 rows and 2 summary rows, 2 number columns, gaps in 1 of them
           numbers  without a number  mean, left out  mean, as 0
  model_b   2 of 3  1 "NA"                     83.50       55.67

blankcheck: healthy; files=1 findings=0 high=0 medium=0 info=0
''',
    0,
)

LEADERBOARD_4 = (
    ('examples/leaderboard.csv', '--average', 'Average=MATH..LOGIC'),
    r'''HIGH BLK-001 examples/leaderboard.csv:4 [Average / gamma]: Average of gamma = 47.1 counts 1 cell without a number as 0 (1 "-"). Left out, it would be 62.8.
    hint: if these cells should score 0, write 0 in them; if not, leave them out
    cite: OpenDocument 1.3 part 4, sections 4.7 and 6.3.7
HIGH BLK-002 examples/leaderboard.csv:5 [Average / delta]: Average of delta = 60.0 leaves out 1 zero that the table shows. Counting it, it would be 45.0.
    hint: count the zeros, or print a mark instead of 0 where there was no result
    cite: OpenDocument 1.3 part 4, sections 4.7 and 6.3.7
MEDIUM BLK-003 examples/leaderboard.csv:3 [Average / beta]: Average of beta = 74.0 uses 2 of 4 columns, and no count says so (2 "-"). With the gaps as 0 it would be 37.0.
    hint: state the count, for example 'mean (n=7)', or in a row or column n
    cite: STROBE items 12(c) and 14(b); CONSORT item 26 (numbers analysed)
MEDIUM BLK-006 examples/leaderboard.csv [Average]: beta has the larger mean (74.0 from 2 columns; alpha has 68.0 from 4), but on the 2 they share alpha is larger: 75.8 to 74.0.
    hint: compare averages over the same cells, or print the shared average as well
    cite: Himmi et al., Handling Missing Scores in Benchmarks (Findings of EMNLP)

examples/leaderboard.csv: 4 rows, 6 number columns, gaps in 2 rows
         numbers  without a number  mean, left out  mean, as 0
  beta    2 of 4  2 "-"                      73.95       36.98
  gamma   3 of 4  1 "-"                      62.77       47.08
  note: Average is taken over MATH, CODE, QA, LOGIC; not over size

blankcheck: unhealthy; files=1 findings=4 high=2 medium=2 info=0
''',
    2,
)

REPORT_5 = (
    ('examples/report.csv', '--label', 'weighted avg=other'),
    r'''MEDIUM BLK-008 examples/report.csv:3 [recall]: recall is 0 in 1 row where support is 0 (dog): a rate over nothing has no value, so this 0 is not a result. macro avg of recall = 0.56 counts it; without it the mean is 0.84.
    hint: leave the cell empty or use a mark, and say what the mark means
    cite: SDMX code list for observation status 2.3, codes O, M and L

examples/report.csv: 3 rows and 3 summary rows, 4 number columns, no gaps
  note: macro avg of support = 5 is the total of its cells, not their mean

blankcheck: needs-attention; files=1 findings=1 high=0 medium=1 info=0
''',
    1,
)


ALL = (RESULTS_0, RUNS_1, RUNS_2, HEALTHY_3, LEADERBOARD_4, REPORT_5)
