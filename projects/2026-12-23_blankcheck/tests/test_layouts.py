"""Tables in the shapes in which results are published. All numbers are invented.

Each entry holds a name, the table (" / " ends a line), options, and the subjects of the findings by
rule. Without options the numbers show what the averages cover. With options they do not: then the
verdict is unknown, the question offers the first of these options, and with all of them the
findings are as given. BLK-006 is not looked at, as it is about something else.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
import unittest

from tests.support import PROJECT, TempCase, run_cli

from blankcheck import words

CASES = (
    ("two averages of parts, and one of them over a single score",
     "model,A,B,Easy Avg,C,D,Hard Avg / m0,93.9,-,93.9,72.2,31.6,51.9 / m1,20.2,39.5,29.8,46.3,49.9,48.1 / "
     "m2,55.9,-,55.9,29.8,28.6,29.2",
     (), {"BLK-003": ["Easy Avg / m0", "Easy Avg / m2"]}),
    ("averages of parts without a summary word, one of them over an empty column",
     "model,E1,E2,H1,H2,Easy,Hard,Average / a,80.0,82.0,50.0,-,81.0,25.0,53.0 / "
     "b,78.0,80.0,48.0,-,79.0,24.0,51.5 / c,76.0,78.0,40.0,-,77.0,20.0,48.5",
     ("--average", "Average=Easy,Hard",), {}),
    ("three words for a failure, and the count",
     "instance,a,b,c / i1,1.2,0.9,2.0 / i2,30.4,TO,OOM / i3,8.0,OOM,TO / i4,2.2,2.0,ERR / "
     "mean,10.4,1.4,2.0 / n,4,2,1",
     (), {}),
    ("usual marks for no number, and the count",
     "task,a,b / t1,60.0,70.0 / t2,NA,72.0 / t3,-,74.0 / t4,70.0,76.0 / mean (n=2),65.0,73.0",
     (), {}),
    ("a column called accuracy among the scores",
     "model,accuracy,f1,recall,Average / a,80.0,70.0,60.0,70.0 / b,82.0,-,62.0,48.0 / c,84.0,74.0,64.0,74.0",
     (), {"BLK-001": ["Average / b"]}),
    ("one row that fits all columns by chance, while nothing explains the others",
     "model,A1,A2,B1,B2,A avg,B avg / m0,60.0,40.0,55.0,45.0,50.0,50.0 / m1,80.0,70.0,-,30.0,75.0,30.0 / "
     "m2,20.0,-,70.0,60.0,20.0,65.0",
     ("--average", "A avg=A1,A2", "--average", "B avg=B1,B2",),
     {"BLK-003": ["B avg / m1", "A avg / m2"]}),
    ("counted as 0, not started",
     "model,A,B,C,D,Average / x,71.2,80.3,55.0,TBD,51.6 / y,70.1,60.0,54.2,TBD,46.1 / z,60.1,62.3"
     ",57.0,TBD,44.9",
     ("--average", "Average=A..D",), {"BLK-001": ["Average / x", "Average / y", "Average / z"],
     "BLK-007": ["Average"]}),
    ("counted as 0, in the middle, with a count",
     "model,A,D,B,C,Average,n / x,71.2,,80.3,55.0,51.6,4 / y,70.1,,60.0,54.2,46.1,4 / z,60.1,,62."
     "3,57.0,44.9,4",
     ("--average", "Average=A..C",), {"BLK-001": ["Average / x", "Average / y", "Average / z"],
     "BLK-005": ["Average / x", "Average / y", "Average / z"]}),
    ("counted as 0, beside another gap",
     "model,A,B,C,D,Average / x,71.2,-,55.0,TBD,31.6 / y,70.1,60.0,54.2,TBD,46.1 / z,60.1,62.3,57"
     ".0,TBD,44.9",
     ("--average", "Average=A..D",), {"BLK-001": ["Average / x", "Average / y", "Average / z"],
     "BLK-007": ["Average"]}),
    ("counted as 0, a mark of its own",
     "model,code,math,qa,proofs,Average / alpha,70.0,60.0,80.0,failed,52.5 / beta,64.0,58.0,75.0,"
     "failed,49.3 / gamma,50.0,61.0,71.0,failed,45.5",
     ("--average", "Average=code..proofs",), {"BLK-001": ["Average / alpha", "Average / beta",
     "Average / gamma"]}),
    ("counted as 0, a single model",
     "model,a,b,c,avg / ours,71.0,-,64.0,45.0",
     ("--average", "avg=a..c",), {"BLK-001": ["avg / ours"]}),
    ("left out, and sizes with gaps",
     "model,Params (B),code,math,proofs,qa,Average,n / alpha,7,70.0,60.0,-,80.0,70.0,3 / beta,-,6"
     "4.0,58.0,-,75.0,65.7,3 / gamma,-,50.0,61.0,-,71.0,60.7,3",
     ("--average", "Average=code,math,qa",), {}),
    ("left out",
     "Model,T1,T2,T3,NewTask,Average / a,80.0,82.0,84.0,-,82.0 / b,78.0,80.0,82.0,-,80.0 / c,76.0"
     ",78.0,80.0,-,78.0 / d,70.0,72.0,74.0,-,72.0",
     ("--average", "Average=T1..T3",), {}),
    ("a seed that never ran",
     "task,s1,s2,s3,mean / a,80.0,82.0,-,54.0 / b,78.0,80.0,-,52.7 / c,76.0,78.0,-,51.3",
     ("--average", "mean=s1..s3",), {"BLK-001": ["mean / a", "mean / b", "mean / c"]}),
    ("timeouts, all 0",
     "task,s1,s2,s3,timeouts,mean / t1,90.0,80.0,70.0,0,80.0 / t2,88.0,81.0,71.0,0,80.0 / t3,85.0"
     ",75.0,65.0,0,75.0 / t4,60.0,55.0,50.0,0,55.0",
     ("--average", "mean=s1..s3",), {}),
    ("wins, some 0",
     "task,s1,s2,s3,wins,mean / t1,90.0,80.0,70.0,2,80.0 / t2,88.0,81.0,71.0,1,80.0 / t3,85.0,75."
     "0,65.0,0,75.0 / t4,60.0,55.0,50.0,0,55.0",
     ("--average", "mean=s1..s3",), {}),
    ("differences, one of them 0",
     "task,s1,s2,s3,delta,mean / t1,90.0,80.0,70.0,0.0,80.0 / t2,88.0,81.0,71.0,1.2,80.0 / t3,85."
     "0,75.0,65.0,-0.4,75.0 / t4,60.0,55.0,50.0,0.3,55.0",
     ("--average", "mean=s1..s3",), {}),
    ("timeouts, and a gap counted as 0",
     "task,s1,s2,s3,timeouts,mean / t1,90.0,80.0,70.0,0,80.0 / t2,88.0,-,71.0,1,53.0 / t3,85.0,75"
     ".0,65.0,0,75.0 / t4,60.0,55.0,50.0,0,55.0",
     ("--average", "mean=s1..s3",), {"BLK-001": ["mean / t2"]}),
    ("an average of tasks, while all others have gaps",
     "Model,E1,E2,H1,H2,Easy Avg / a,80.0,82.0,50.0,40.0,81.0 / b,78.0,80.0,48.0,-,79.0 / c,76.0,"
     "78.0,-,34.0,77.0 / d,70.0,72.0,41.0,31.0,71.0",
     ("--average", "Easy Avg=E1,E2",), {}),
    ("the same with a second average and a count",
     "Model,E1,E2,H1,H2,Easy Avg,Hard Avg,n / a,80.0,82.0,50.0,40.0,81.0,45.0,2 / b,78.0,80.0,48."
     "0,-,79.0,48.0,1 / c,76.0,78.0,-,34.0,77.0,34.0,1 / d,70.0,72.0,41.0,31.0,71.0,36.0,2",
     ("--average", "Easy Avg=E1,E2", "--average", "Hard Avg=H1,H2",), {}),
    ("averages of parts at the end, few rows complete",
     "model,E1,E2,E3,H1,H2,H3,Easy Avg,Hard Avg,Overall Avg / a,80.0,82.0,84.0,50.0,40.0,30.0,82."
     "0,40.0,61.0 / b,78.0,80.0,82.0,48.0,-,24.0,80.0,24.0,52.0 / c,76.0,78.0,80.0,-,34.0,26.0,78"
     ".0,20.0,49.0 / d,70.0,72.0,74.0,41.0,-,31.0,72.0,24.0,48.0",
     ("--average", "Easy Avg=E1..E3", "--average", "Hard Avg=H1..H3", "--average",
     "Overall Avg=Easy Avg,Hard Avg",), {"BLK-001": ["Hard Avg / b", "Hard Avg / c", "Hard Avg / d"]}),
    ("the mean of the classes under its usual name",
     "Method,road,car,person,train,mIoU / a,97.9,94.0,80.0,60.0,83.0 / b,98.1,95.0,81.0,-,68.5 / "
     "c,97.0,92.0,75.0,40.0,76.0 / d,96.0,90.0,70.0,32.0,72.0",
     (), {"BLK-001": ["mIoU / b"]}),
    ("the same with a threshold",
     "Method,road,car,person,train,mAP@50 / a,97.9,94.0,80.0,60.0,83.0 / b,98.1,95.0,81.0,-,68.5 "
     "/ c,97.0,92.0,75.0,40.0,76.0 / d,96.0,90.0,70.0,32.0,72.0",
     (), {"BLK-001": ["mAP@50 / b"]}),
    ("ranks above the average",
     "Dataset,A,B,C / d1,91.0,90.0,88.0 / d2,85.0,-,80.0 / d3,77.0,79.0,70.0 / d4,66.0,64.0,60.0 "
     "/ Avg. Rank,1.3,1.7,2.8 / Average,79.8,58.3,74.5",
     ("--label", "Avg. Rank=other",), {"BLK-001": ["Average / B"]}),
    ("a mean rank above the mean",
     "Dataset,A,B,C / d1,91.0,90.0,88.0 / d2,85.0,-,80.0 / d3,77.0,79.0,70.0 / d4,66.0,64.0,60.0 "
     "/ Mean rank,1.3,1.7,2.8 / Mean,79.8,58.3,74.5",
     ("--label", "Mean rank=other",), {"BLK-001": ["Mean / B"]}),
    ("two rows that sound like averages",
     "Dataset,A,B,C / d1,91.0,90.0,88.0 / d2,85.0,-,80.0 / d3,77.0,79.0,70.0 / d4,66.0,64.0,60.0 "
     "/ Avg. Rank,1.3,1.7,2.8 / Avg. Score,79.8,58.3,74.5",
     ("--label", "Avg. Rank=other",), {"BLK-001": ["Avg. Score / B"]}),
    ("the same in the other order",
     "Dataset,A,B,C / d1,91.0,90.0,88.0 / d2,85.0,-,80.0 / d3,77.0,79.0,70.0 / d4,66.0,64.0,60.0 "
     "/ Avg. Score,79.8,58.3,74.5 / Avg. Rank,1.3,1.7,2.8",
     ("--label", "Avg. Rank=data",), {"BLK-001": ["Avg. Score / B"]}),
    ("sizes above the average",
     "Dataset,A,B,C / d1,91.0,90.0,88.0 / d2,85.0,-,80.0 / d3,77.0,79.0,70.0 / d4,66.0,64.0,60.0 "
     "/ Params (M),12,30,7 / Average,79.8,58.3,74.5",
     ("--average", "Average=d1..d4",), {"BLK-001": ["Average / B"]}),
    ("errors, all 0",
     "task,a,b / t1,75,65 / t2,65,55 / errors,0,0 / mean,70,60",
     ("--average", "mean=t1,t2",), {}),
    ("a year on top",
     "metric,m1,m2,m3 / Year,2021,2022,2023 / MMLU,71.0,80.0,82.0 / ARC,61.0,-,70.0 / QA,50.0,52."
     "0,55.0 / Average,60.7,44.0,69.0",
     ("--average", "Average=MMLU..QA",), {"BLK-001": ["Average / m2"]}),
    ("sizes with a gap on top",
     "metric,m1,m2 / Params (B),7,- / MMLU,71.0,80.0 / ARC,61.0,50.0 / QA,50.0,52.0 / Average,60."
     "7,60.7",
     ("--average", "Average=MMLU..QA",), {}),
    ("wins, ties and losses above the mean",
     "task,A,B / t1,71.2,70.1 / t2,65.4,66.0 / W/T/L,2/0/0,0/0/2 / mean,68.3,68.1",
     (), {}),
    ("the same below it",
     "task,A,B / t1,71.2,70.1 / t2,65.4,66.0 / mean,68.3,68.1 / W/T/L,2/0/0,0/0/2",
     (), {}),
    ("the same, and a gap counted as 0",
     "task,A,B / t1,71.2,70.1 / t2,65.4, / W/T/L,2/0/0,0/0/2 / mean,68.3,35.1",
     (), {"BLK-001": ["mean / B"]}),
    ("a total time above the mean",
     "query,a,b / Q1,12.4,2.1 / Q2,3.3,1.0 / Q3,8.9,- / Q4,6.0,4.2 / Total time,30.6,7.3 / Mean,7"
     ".65,1.83",
     (), {"BLK-001": ["Mean / b"]}),
    ("a largest value above the average, after a block with a deviation",
     "data,pooling,s1,s2 / A,cls,70.1,71.2 / A,attn,74.2,75.0 / A,Average,72.2,73.1 / A,std,2.9,2"
     ".7 / B,cls,60.1,61.2 / B,attn,64.2,65.0 / B,max,58.0, / B,Average,60.8,42.1 / B,std,3.1,2.7",
     (), {"BLK-001": ["Average / s2"]}),
    ("a row of any name",
     "Task,A,B / de,70.1,78.2 / sw,,61.0 / hi,55.0,69.9 / Avg,62.6,69.7 / solved,2,3",
     (), {}),
    ("a row called # tasks",
     "Task,A,B / de,70.1,78.2 / sw,,61.0 / hi,55.0,69.9 / Avg,62.6,69.7 / # tasks,2,3",
     (), {}),
    ("a row called No. of tasks",
     "Task,A,B / de,70.1,78.2 / sw,,61.0 / hi,55.0,69.9 / Avg,62.6,69.7 / No. of tasks,2,3",
     (), {}),
    ("a row that gives the number of rows",
     "Task,A,B / de,70.1,78.2 / sw,,61.0 / hi,55.0,69.9 / Avg,62.6,69.7 / # tasks,3,3",
     (), {"BLK-005": ["Avg / A"]}),
    ("a count row before the mean of all",
     "group,stat,A / g0,t1,44.6 / g0,t2, / g0,t3,94.3 / all,count,2 / all,mean,69.5 / all,std,24."
     "9",
     ("--average", "mean=line 2,line 4",), {}),
    ("a number in the name of the average",
     "m,A,B,C,avg_1,D,E,F,avg_2 / x,10.0,20.0,30.0,20.0,40.0,50.0,60.0,50.0 / y,11.0,21.0,31.0,21"
     ".0,41.0,,61.0,51.0 / z,12.0,22.0,35.0,23.0,42.0,52.0,64.0,52.7",
     (), {"BLK-003": ["avg_2 / y"]}),
    ("the same, as large as the number of columns",
     "m,A,B,C,avg_1,D,E,F,avg_3 / x,10.0,20.0,30.0,20.0,40.0,50.0,60.0,50.0 / y,11.0,21.0,31.0,21"
     ".0,41.0,,61.0,51.0 / z,12.0,22.0,35.0,23.0,42.0,52.0,64.0,52.7",
     (), {"BLK-003": ["avg_3 / y"]}),
    ("a metric with a number",
     "model,A,B,C,D,E,Avg BLEU-4 / m1,71.0,80.0,62.0,60.0,60.0,66.6 / m2,61.0,-,60.0,60.0,60.0,60"
     ".3 / m3,50.0,52.0,54.0,60.0,60.0,55.2",
     (), {"BLK-003": ["Avg BLEU-4 / m2"]}),
    ("a number of seeds",
     "model,A,B,C,D,E,Mean (5 seeds) / m1,71.0,80.0,62.0,60.0,60.0,66.6 / m2,61.0,-,60.0,60.0,60."
     "0,60.3 / m3,50.0,52.0,54.0,60.0,60.0,55.2",
     (), {"BLK-003": ["Mean (5 seeds) / m2"]}),
    ("a number of tasks in the label",
     "model,A,B,C,D,E,Avg (4 tasks) / m2,61.0,-,60.0,60.0,60.0,60.3 / m3,50.0,-,54.0,60.0,60.0,56"
     ".0",
     ("--average", "Avg (4 tasks)=A,C,D,E",), {}),
    ("of 4 in the label",
     "model,A,B,C,D,E,Avg of 4 / m2,61.0,-,60.0,60.0,60.0,60.3 / m3,50.0,-,54.0,60.0,60.0,56.0",
     ("--average", "Avg of 4=A,C,D,E",), {}),
    ("two headings over their tasks",
     "Task,A,B / Reasoning,, / GSM,70.0,72.0 / MATH,40.0,44.0 / Knowledge,, / MMLU,60.0,61.0 / AR"
     "C,80.0,83.0 / Average,62.5,65.0",
     ("--average", "Average=GSM,MATH,MMLU,ARC",), {}),
    ("two rows without a result that the mean counts",
     "Task,A,B / Reasoning,, / GSM,70.0,72.0 / MATH,40.0,44.0 / Knowledge,, / MMLU,60.0,61.0 / AR"
     "C,80.0,83.0 / Average,41.7,43.3",
     ("--average", "Average=Reasoning..ARC",), {"BLK-001": ["Average / A", "Average / B"]}),
    ("two blocks that begin with a gap counted as 0",
     "task,score / t0, / t1,61.6 / t2,54.0 / mean,38.5 /  / t0, / t1,48.4 / t2,80.0 / mean,42.8",
     ("--average", "line 5=line 2..line 4", "--average", "line 10=line 7..line 9",),
     {"BLK-001": ["mean / score", "mean / score"]}),
    ("the same, left out",
     "task,score / t0, / t1,61.6 / t2,54.0 / mean,57.8 /  / t0, / t1,48.4 / t2,80.0 / mean,64.2",
     ("--average", "line 5=line 2..line 4", "--average", "line 10=line 7..line 9",),
     {"BLK-003": ["mean / score", "mean / score"]}),
    ("the same without equal names",
     "task,score / t0, / t1,61.6 / t2,54.0 / mean,38.5 /  / u0, / u1,48.4 / u2,80.0 / mean,42.8",
     ("--average", "line 5=t0..t2", "--average", "line 10=u0..u2",), {"BLK-001": ["mean / score",
     "mean / score"]}),
    ("the same, and the count includes them",
     "task,score / t0, / t1,61.6 / t2,54.0 / mean,57.8 / n,3 /  / u0, / u1,48.4 / u2,80.0 / mean,"
     "64.2 / n,3",
     ("--average", "line 5=t0..t2", "--average", "line 11=u0..u2",), {"BLK-005": ["mean / score",
     "mean / score"]}),
    ("a footnote under an average column",
     "model,A,B,n,Average / m1,71.0,80.0,2,75.5 / m2,61.0,-,1,61.0 / m3,50.0,52.0,2,51.0 / * repr"
     "oduced by us,,,,",
     (), {}),
    ("two headings beside an average column",
     "model,A,B,n,Average / Open models,,,, / m1,71.0,80.0,2,75.5 / m2,61.0,-,1,61.0 / Closed mod"
     "els,,,, / m3,50.0,52.0,2,51.0",
     (), {}),
    ("headings beside another gap",
     "task,A,B / Easy,, / t1,71.0,80.0 / t2,61.0,- / Hard,, / t3,50.0,52.0 / mean,60.7,66.0 / n,3"
     ",2",
     ("--average", "mean=t1,t2,t3",), {}),
    ("means of two variables",
     "Characteristic,Drug,Placebo / \"Age, years\",, / Mean (SD),55.1 (12.0),56.2 (11.1) / Sex,, / "
     "Female,24 (48.0%),25 (48.1%) / Male,26 (52.0%),27 (51.9%) / \"Weight, kg\",, / Mean (SD),78.1"
     " (15.0),77.0 (14.2)",
     ("--label", "Mean (SD)=data",), {}),
    ("mean, median and range",
     "Characteristic,Drug,Placebo,Total / \"Age, years\",,, / Mean (SD),55.1 (12.0),56.2 (11.1),55."
     "6 (11.5) / Median (IQR),54.0 (45.0-63.0),57.0 (47.0-64.0),55.0 (46.0-64.0) / \"Min, Max\",\"22"
     ", 81\",\"24, 79\",\"22, 81\" / Sex,,, / Female,24 (48.0%),25 (48.1%),49 (48.0%) / Male,26 (52.0%"
     "),27 (51.9%),53 (52.0%) / \"Weight, kg\",,, / Mean (SD),78.1 (15.0),77.0 (14.2),77.5 (14.6) /"
     " Median (IQR),77.0 (66.0-88.0),76.0 (66.0-87.0),76.5 (66.0-87.5) / Smoking,,, / Current,0 ("
     "0.0%),3 (5.8%),3 (2.9%)",
     ("--label", "Mean (SD)=data", "--label", "Median (IQR)=data",), {}),
    ("nothing but such lines",
     "Characteristic,Drug,Placebo / \"Age, years\",, / Mean (SD),55.1 (12.0),56.2 (11.1) / Median,5"
     "4.0,57.0 / Min-Max,22-81,24-79 / \"Weight, kg\",, / Mean (SD),78.1 (15.0),77.0 (14.2) / Media"
     "n,77.0,76.0 / Min-Max,50-120,49-118",
     ("--label", "Mean (SD)=data", "--label", "Median=data",), {}),
    ("a mean with its deviation over tasks",
     "task,A,B / t1,71.0 (1.0),69.0 (1.1) / t2,65.0 (1.0), / t3,80.0 (1.2),78.0 (1.0) / Mean (SD)"
     ",72.0 (7.5),49.0 (40.0)",
     (), {"BLK-001": ["Mean (SD) / B"]}),
    ("two words that say what happened in most cells, counted as 0",
     "model,A,B,C,D,Average / m1,71.0,80.0,62.0,60.0,68.2 / m2,61.0,no access,60.0,60.0,45.2 / m3"
     ",50.0,too long,54.0,60.0,41.0 / m4,50.0,too long,54.0,60.0,41.0",
     (), {"BLK-001": ["Average / m2", "Average / m3", "Average / m4"]}),
    ("the same, left out",
     "model,A,B,C,D,Average / m1,71.0,80.0,62.0,60.0,68.2 / m2,61.0,no access,60.0,60.0,60.3 / m3"
     ",50.0,too long,54.0,60.0,54.7 / m4,50.0,too long,54.0,60.0,54.7",
     (), {"BLK-003": ["Average / m2", "Average / m3", "Average / m4"]}),
    ("two words that say what happened",
     "instance,solver_a,solver_b / i1,1.2,0.9 / i2,30.4,timeout / i3,8.0,out of memory / i4,2.2,2"
     ".0 / mean,10.4,1.4 / n,4,2",
     (), {}),
    ("marks in a column that no average uses",
     "Model,Params (M),A,B,Avg / Majority,-,62.3,21.7,42.0 / Base,340,77.4,75.7,76.6 / Human,,89."
     "0,95.8,92.4",
     ("--average", "Avg=A,B",), {}),
    ("a group in which everything failed",
     "suite,task,score / a,t1,50.0 / a,t2,61.0 / a,mean,55.5 / b,t3,failed / b,t4,failed / b,mean"
     ",- / c,t5,72.0 / c,t6,40.0 / c,mean,56.0 / all,mean (n=4),55.8",
     ("--average", "line 11=line 2,line 3,line 8,line 9",), {}),
    ("the same, counted as 0",
     "suite,task,score / a,t1,50.0 / a,t2,61.0 / a,mean,55.5 / b,t3,failed / b,t4,failed / b,mean"
     ",failed / c,t5,72.0 / c,t6,40.0 / c,mean,56.0 / all,mean,37.2",
     ("--average", "line 11=line 4,line 7,line 10",), {"BLK-001": ["mean / score"]}),
    ("the same with a count of the rows",
     "suite,task,score / a,t1,50.0 / a,t2,61.0 / a,mean,55.5 / b,t3,failed / b,t4,failed / b,mean"
     ",- / c,t5,72.0 / c,t6,40.0 / c,mean,56.0 / all,mean (n=6),55.8",
     ("--average", "line 11=line 2..line 9",), {"BLK-005": ["mean (n=6) / score"]}),
    ("a total of averages that is an average of totals",
     "item,Jan,Feb,Mar,n,Average / Rent,1000,1000,1000,3,1000 / Travel,,250,,1,250 / Food,300,310"
     ",290,3,300 / Total,1300,1560,1290,3,1383",
     (), {}),
    ("a 0 in the only row with a gap elsewhere",
     "model,A,B,C,D,Average / m1,71.2,80.1,60.0,0.0,70.4 / m2,61.0,70.2,65.0,-,65.4 / m3,60.4,65."
     "2,70.0,55.0,62.7",
     (), {"BLK-002": ["Average / m1"], "BLK-003": ["Average / m2"]}),
    ("many labels with brackets of their own",
     "setting,A,B / base,10.0,12.0 / other,11.0,13.0 / mean (d0),40.5,50.5 / mean (d1),41.5,49.5 "
     "/ mean (d2),42.5,48.5 / mean (d3),43.5,47.5 / mean (d4),44.5,46.5 / mean (d5),45.5,45.5 / m"
     "ean (d6),46.5,44.5 / mean (d7),47.5,43.5 / mean (d8),48.5,42.5 / mean (d9),49.5,41.5 / mean"
     " (d10),50.5,40.5 / mean (d11),51.5,39.5 / mean (d12),52.5,38.5 / mean (d13),53.5,37.5 / mea"
     "n (d14),54.5,36.5 / mean (d15),55.5,35.5",
     ("--label", "mean=data",), {}),
    ("model sizes with gaps before the scores",
     "Model,Params (B),MATH,CODE,QA,LOGIC,Average / a,-,71.2,65.4,80.3,55.0,68.0 / b,-,69.0,60.0,"
     "78.9,51.0,64.7 / c,70,70.1,64.0,75.0,54.2,65.8 / d,7,60.0,52.0,70.0,50.0,58.0",
     ("--average", "Average=MATH..LOGIC",), {}),
    ("prices with gaps and a free model behind the average",
     "Model,A,B,C,Average,Price in,Price out / p,70.0,60.0,50.0,60.0,3.00,15.00 / q,72.0,66.0,54."
     "0,64.0,2.50,10.00 / r,60.0,50.0,40.0,50.0,-,- / s,50.0,40.0,30.0,40.0,0,0",
     (), {}),
    ("a difference column that is empty for the baseline",
     "Setting,CoLA,SST,MRPC,RTE,Avg.,Delta / full,61.2,93.9,88.1,79.5,80.7,- / no training,22.4,8"
     "5.1,74.0,55.3,59.2,-21.5 / no norm,0.0,51.2,68.3,50.1,42.4,-38.3",
     (), {}),
    ("the best scores in bold",
     "task,m1,m2 / t1,71.2,**80.1** / t2,**75.0**,74.0 / t3,70.0,**73.0** / t4,66.0,**68.0** / t5"
     ",**64.0**,61.0 / mean,69.2,**71.2**",
     (), {}),
    ("a coverage report with an empty and a full file",
     "Name,Stmts,Miss,Cover / app,120,12,90% / db,80,0,100% / old,50,50,0% / util,30,3,90% / TOTA"
     "L,280,65,77%",
     (), {}),
    ("a total beside a rate with a gap",
     "site,patients,response_rate / O,40,55.0 / B,38,47.4 / T,20,- / D,20,50.0 / Total,118,51.0",
     (), {}),
    ("a total of all kinds beside a rate",
     "Item,Count,Failed,Rate / a,235,0,0.0% / b,336,130,- / c,143,58,- / d,209,0,0.0% / Total,923"
     ",188,20.4%",
     (), {}),
    ("All as the label of a total",
     "Item,Count,Failed,Rate / a,173,0,0.0% / b,171,119,69.6% / c,8,0,- / d,494,0,0.0% / All,846,"
     "119,14.1%",
     (), {}),
    ("the column of all patients in a clinical table",
     "Characteristic,Drug (N=120),Placebo (N=118),Total (N=238) / Age (years),61.2 (9.8),60.7 (10"
     ".1),61.0 (9.9) / Female,58 (48.3%),55 (46.6%),113 (47.5%) / BMI,27.9 (4.1),28.3 (4.4),28.1 "
     "(4.2) / Smoking,,, / Current,22 (18.3%),25 (21.2%),47 (19.7%) / Never,78 (65.0%),72 (61.0%)"
     ",150 (63.0%) / Missing,0 (0.0%),0 (0.0%),0 (0.0%)",
     (), {}),
    ("p-values that are empty for the levels of a factor",
     "Characteristic,Drug,Placebo,P value / Never smoker,50 (41.7%),48 (40.7%),0.88 / Former smok"
     "er,40 (33.3%),41 (34.7%), / Deaths,0 (0.0%),1 (0.8%),NA / Stage I,70 (58.3%),66 (55.9%),0.7"
     "1",
     (), {}),
    ("the export of a grid search",
     ",mean_fit_time,std_fit_time,mean_score_time,std_score_time,param_C,param_gamma,s0,s1,s2,mea"
     "n_test,rank / 0,0.012300,0.001100,0.004100,0.000400,0.1,,0.912,0.905,0.921,0.912667,4 / 1,0"
     ".016300,0.001100,0.005100,0.000400,1,,0.931,0.925,0.94,0.932000,3 / 2,0.020300,0.001100,0.0"
     "06100,0.000400,1,0.1,0.951,0.944,0.96,0.951667,1 / 3,0.024300,0.001100,0.007100,0.000400,10"
     ",0.1,0.948,0.94,0.957,0.948333,2 / 4,0.028300,0.001100,0.008100,0.000400,10,1,0.901,0.887,0"
     ".912,0.900000,5",
     ("--label", "mean_fit_time=data", "--label", "mean_score_time=data", "--average", "mean_test=s0..s2",),
     {}),
    ("a pooling method called mean, and a constant setting",
     "pooling,layers,acc,f1 / cls,12,71.2,- / max,12,60.1,58.0 / mean,12,75.3,74.0",
     ("--label", "mean=data",), {}),
    ("a feature set called all, and a constant setting",
     "features,seeds,acc,f1 / text,3,71.2,- / image,3,60.1,58.0 / all,3,75.3,74.0",
     ("--label", "all=data",), {}),
    ("averages over tasks that are not shown, and a setting that is always 0",
     "model,shots,params_b,average / a,0,7,6.1 / b,0,13,9.2 / c,0,70,55.4",
     ("--label", "average=data",), {}),
    ("a second line of names",
     "Method,SetX,SetX2,SetY,SetY2 / ,val,test,val,test / r1,70.1,70.3,36.2,33.5 / r2,72.4,72.6,3"
     "8.9,31.0 / r3,71.0,71.4,37.0,32.0 / mean,71.2,71.4,37.4,32.2",
     (), {}),
    ("a model size written as 8x7 beside a mean row that is empty there",
     "model,params,qa,code / a,7,70.1,60.0 / b,8x7,71.0,61.0 / c,13,72.0,62.0 / mean,,71.0,61.0",
     (), {}),
    ("the number of tasks in a column of any name",
     "Model,Tasks scored,A,B,C,D,Avg / m1,4,60.0,61.0,62.0,63.0,61.5 / m2,3,58.0,-,60.0,65.0,61.0"
     " / m3,4,51.0,40.0,42.0,45.0,44.5",
     ("--average", "Avg=A..D",), {}),
    ("the number of runs behind each average",
     "Task,A,B / t1,60.0,58.0 / t2,61.0,- / t3,62.0,60.0 / t4,63.0,65.0 / mean (n),61.5 (n=4),61."
     "0 (n=3)",
     (), {}),
    ("the best row in bold",
     "Method,A,B,C,D,Avg / base,71.0,60.2,55.5,50.1,59.2 / prior,73.1,62.0,57.0,52.0,61.0 / other"
     ",70.0,59.0,54.0,49.0,58.0 / ours,**75.0**,**66.0**,-,**57.0**,**49.5**",
     (), {"BLK-001": ["Avg / ours"]}),
    ("only the average in bold",
     "Method,A,B,C,D,Avg / base,71.0,60.2,55.5,50.1,59.2 / prior,73.1,62.0,57.0,52.0,61.0 / other"
     ",70.0,59.0,54.0,49.0,58.0 / ours,75.0,66.0,0.0,57.0,\\textbf{66.0}",
     (), {"BLK-002": ["Avg / ours"]}),
    ("bold cells in task columns",
     "Task,A,B,C / t1,71.0,**75.2**,55.5 / t2,**73.1**,,58.0 / t3,70.0,59.0,54.0 / t4,66.0,61.0,*"
     "*69.5** / mean,70.0,**48.8**,59.3",
     (), {"BLK-001": ["mean / B"]}),
    ("one row all in bold",
     "m,A,B,C,Average / m1,80.0,,70.0,50.0 / m2,**91.0**,**92.0**,**93.0**,**92.0** / m3,60.0,61."
     "0,62.0,61.0",
     (), {"BLK-001": ["Average / m1"]}),
    ("model sizes with gaps, and a real gap",
     "Model,Params,A,B,C,D,Average / a,-,71.2,65.4,80.3,55.0,68.0 / b,-,69.0,60.0,78.9,51.0,64.7 "
     "/ c,70,70.1,-,75.0,54.2,49.8 / d,7,60.0,52.0,70.0,50.0,58.0",
     ("--average", "Average=A..D",), {"BLK-001": ["Average / c"]}),
    ("two group averages at the end",
     "Model,E1,E2,H1,H2,H3,Easy Avg,Hard Avg / x,90.0,80.0,50.0,40.0,30.0,85.0,40.0 / y,88.0,78.0"
     ",48.0,-,24.0,83.0,24.0 / z,86.0,76.0,44.0,34.0,24.0,81.0,34.0",
     ("--average", "Easy Avg=E1,E2", "--average", "Hard Avg=H1..H3",), {"BLK-001": ["Hard Avg / y"]}),
    ("most tasks without a result",
     "task,a,b / t1,70,60 / t2,71,did not converge / t3,72,62 / t4,73,did not converge / t5,74,di"
     "d not converge / mean,72,24.4",
     (), {"BLK-001": ["mean / b"]}),
    ("an unknown mark in most cells",
     "model,cost,score / a,1.0,40.0 / b,2.0,zork / c,3.0,zork / d,4.0,zork / e,5.0,60.0 / mean,3."
     "0,20.0",
     (), {"BLK-001": ["mean / score"]}),
    ("a task that most models lack",
     "model,X,Y,Z,Average / a,70.0,60.0,zork,43.3 / b,71.0,59.0,49.0,59.7 / c,60.0,50.0,zork,36.7",
     (), {"BLK-001": ["Average / a", "Average / c"]}),
    ("ways to fill gaps, one of them the mean",
     "imputer,a,b / mean,70,60 / median,75, / knn,74,62 / forest,79,64 / mean,74.5,46.5",
     (), {"BLK-001": ["mean / b"]}),
    ("a mean of group means that counts a missing group",
     "group,item,x,y / a,1,10.0,20.0 / a,2,12.0,22.0 / a,mean,11.0,21.0 / b,1,20.0,- / b,2,22.0,-"
     " / b,mean,21.0,- / c,1,30.0,40.0 / c,2,32.0,42.0 / c,3,37.0,45.0 / c,mean,33.0,42.3 / overa"
     "ll,average,21.7,21.1",
     ("--average", "average=line 4,line 7,line 11",), {"BLK-001": ["average / y"]}),
    ("a mean of group means that leaves the group out",
     "group,item,x,y / a,1,10.0,20.0 / a,2,12.0,22.0 / a,mean,11.0,21.0 / b,1,20.0,- / b,2,22.0,-"
     " / b,mean,21.0,- / c,1,30.0,40.0 / c,2,32.0,42.0 / c,3,37.0,45.0 / c,mean,33.0,42.3 / overa"
     "ll,average,21.7,31.7",
     ("--average", "average=line 4,line 7,line 11",), {"BLK-003": ["average / y"]}),
    ("a task called sum with a mean of its own",
     "task,seed,acc / qa,1,60.0 / qa,2,62.0 / qa,mean,61.0 / sum,1,40.0 / sum,2, / sum,mean,20.0",
     ("--label", "line 5=data", "--average", "line 7=line 5,line 6",), {"BLK-001": ["mean / acc"]}),
    ("run times without the query that failed",
     "query,engine_a,engine_b / Q1,4.0,5.0 / Q2,2.0,3.0 / Q3,3.0,4.0 / Q4,30.0,timeout / Total,39"
     ".0,12.0",
     (), {}),
    ("a footnote under the table",
     "Task,A,B / t1,60.0,58.0 / t2,61.0,- / t3,62.0,60.0 / t4,63.0,65.0 / Average,61.5,45.8* / * "
     "mean over all tasks,,",
     (), {"BLK-001": ["Average / B"]}),
)

OPTION = re.compile(r'--(?:average|label) "[^"]*"')


class Layouts(TempCase):
    def subjects(self, report):
        found = {}
        for f in report.findings:
            if f["rule_id"] != "BLK-006":
                found.setdefault(f["rule_id"], []).append(f["subject"])
        return found

    def test_every_layout(self):
        for name, body, options, want in CASES:
            with self.subTest("%s: %s" % (name, body)):
                if options:
                    r = self.check(body)
                    self.assertEqual((r.summary["verdict"] == "unhealthy", r.code),
                                     ("BLK-001" in r.rules, 1 + ("BLK-001" in r.rules)))
                    offered = [shlex.split(o) for f in r.findings if f["rule_id"] == "BLK-012"
                               for o in OPTION.findall(f["hint"])]
                    self.assertIn(list(options[:2]), offered)
                self.assertEqual(self.subjects(self.check(body, *options)), want)

    def text(self, body, *args, name="t.csv"):
        return run_cli(self.write(body.replace(" / ", "\n") + "\n", name), *args).out

    def test_a_column_without_any_number_is_named(self):
        body = "model,A,B,C,New,Average / x,1.5,2.5,4.0,-,2.7 / y,2.5,3.5,5.0,-,3.7 / z,4.5,6.5,7.5,-,6.2"
        out = self.text(body, "--average", "Average=A..C")
        self.assertIn('no row has a number in New ("-"); no average that was placed counts it', out)
        self.assertNotIn("no gaps\n", out)
        self.assertEqual(self.subjects(self.check(body, "--average", "Average=A..New")),
                         {"BLK-003": ["Average / x", "Average / y", "Average / z"]})
        out = self.text('{"a":1.5,"error":null} / {"a":2.5,"error":null}', name="t.jsonl")
        self.assertIn("blankcheck: healthy", out)

    def test_null_in_every_record(self):
        r = self.check(" / ".join('{"m":"%s","A":%s,"B":null,"C":%s,"Average":%s}' % row for row in (
            ("a", 71.0, 62.0, 44.3), ("b", 61.0, 60.0, 40.3), ("c", 50.0, 54.0, 34.7))),
            "--average", "Average=A..C", name="t.jsonl")
        self.expect(r, 2, "BLK-001")

    def test_a_codebook_speaks_of_a_column_without_any_number(self):
        r = self.check("model,A,B,C,Average / a,70.0,60.0,failed,43.3 / b,64.0,58.0,failed,40.7 / "
                       "c,50.0,61.0,failed,37.0", "--average", "Average=A..C",
                       book={"blankcheck": 1, "marks": {"failed": "counts-as-zero"}})
        self.expect(r, 0)
        self.assertFalse([n for n in r.file["notes"] if "does not hold" in n])

    def test_a_task_in_which_every_result_is_0_may_have_been_left_out(self):
        for body, option in (("model,A,B,C,Avg / x,60.0,50.0,0.0,55.0 / y,70.0,60.0,0.0,65.0", "Avg=A..C"),
                             ("task,a,b / t1,60.0,50.0 / t2,70.0,60.0 / t3,0.0,0.0 / mean,65.0,55.0",
                              "mean=t1..t3")):
            r = self.expect(self.check(body), 1, "BLK-012")
            self.assertIn('--average "%s"' % option, r.findings[0]["hint"])
            self.expect(self.check(body, "--average", option), 2, "BLK-002")

    def test_the_header_line_counts_the_gaps_under_every_average(self):
        out = self.text("m,A,B,C,avg_a,D,E,avg_b / x,10.0,20.0,30.0,20.0,40.0,50.0,45.0 / "
                        "y,11.0,21.0,31.0,21.0,41.0,,20.5 / z,12.0,22.0,35.0,23.0,42.0,52.0,47.0")
        self.assertIn("gaps in 1 row", out)
        self.assertIn("1 of 2  1 blank", out)

    def test_rows_that_no_average_covers_are_named(self):
        for place in ("%s / mean,68.3,68.1", "mean,68.3,68.1 / %s"):
            for row in ("W/T/L,2/0/0,0/0/2", "W-T-L,2-0-0,-", "Size,7B,13B", "Venue,ACL,EMNLP"):
                with self.subTest((place, row)):
                    r = self.check("task,A,B / t1,71.2,70.1 / t2,65.4,66.0 / " + place % row)
                    self.assertTrue([n for n in self.expect(r, 0).file["notes"]
                                     if "(%s) holds no numbers but text" % row.split(",")[0] in n])
        out = self.text("m,A,B / Params (B),7,- / t1,71.0,80.0 / t2,61.0,50.0 / Average,66.0,65.0",
                        "--average", "Average=t1,t2")
        self.assertIn("no average row covers line 2 (Params (B))", out)

    def test_an_average_row_without_a_number_is_named(self):
        r = self.expect(self.check("task,A,B / t1,71.0,80.0 / t2,,70.0 / t3,50.0,52.0 / mean,NaN,67.3"), 0)
        self.assertTrue([n for n in r.file["notes"] if "mean in line 5 holds no number for A" in n],
                        r.file["notes"])


class PrintedAverages(TempCase):
    def test_what_is_no_number_is_not_passed_over(self):
        for text in ("[55.7]", "true", '{"v":55.7}'):
            with self.subTest(text):
                rows = '{"t":"a","A":71.2,"B":79.0} / {"t":"b","A":65.4,"B":null} / {"t":"c","A":80.3,"B":88.0} / '
                r = self.check(rows + '{"t":"mean","A":72.3,"B":%s}' % text, name="t.jsonl")
                if text[0] == "{":
                    self.assertTrue([n for n in r.file["notes"] if "holds no number for B" in n], r.file["notes"])
                else:
                    self.expect(r, 2, "BLK-000")
        rows = "t,A,B / a,71.2,79.0 / b,65.4, / c,80.3,88.0 / "
        self.expect(self.check(rows + "mean,72.3,<55.7"), 2, "BLK-000")
        self.expect(self.check(rows + "mean,<72.3,<55.7"), 1, "BLK-012")
        self.expect(self.check(rows + "mean,<72.3,<55.7", "--average", "mean=a..c"), 2, "BLK-000")


class Labels(TempCase):
    def test_letters_that_nobody_sees_or_that_look_alike(self):
        wide = "".join(chr(ord(c) + 0xFEE0) for c in "Mean")
        for label in ("Aver" + chr(0xAD) + "age", "me" + chr(0x200B) + "an", "m" + chr(0x435) + "an", wide):
            with self.subTest(ascii(label)):
                self.expect(self.check("task,A,B / t1,71.2,79.0 / t2,65.4, / t3,80.3,88.0 / %s,72.3,55.7"
                                       % label), 2, "BLK-001")
        self.expect(self.check("task,A,B,Aver" + chr(0xAD) + "age / t1,71.2,79.0,75.1 / t2,65.4,,32.7 / "
                               "t3,80.3,88.0,84.2"), 2, "BLK-001")

    def test_plurals_and_short_forms(self):
        for label in ("Averages", "Means", "Ave", "Ave."):
            with self.subTest(label):
                self.expect(self.check("task,a,b / x,80.0,70.0 / y,60.0, / z,40.0,50.0 / %s,60.0,40.0" % label),
                            2, "BLK-001")

    def test_the_count_in_a_label(self):
        for label, count in (("mean (n=7)", 7), ("mean n=7", 7), ("Avg of 7 tasks", 7), ("avg_over_7_tasks", 7),
                             ("Average (7)", 7), ("Avg (7 test sets)", 7), ("avg_2", None), ("Avg BLEU-4", None),
                             ("Recall@5", None), ("Mean (5 seeds)", None), ("mean n=5 runs", None), ("F1", None)):
            with self.subTest(label):
                self.assertEqual(words.count_in(label), count)

    def test_labels_of_count_rows(self):
        for label in ("#", "# tasks", "n_tasks", "Num. tasks", "No. of tasks", "number of tasks"):
            self.assertEqual(words.stat_of(label), "count", label)
        for label in ("N-gram", "no norm", "number one", "none", "nominal"):
            self.assertEqual(words.stat_of(label), "", label)

    def test_marks_of_unfinished_cells(self):
        for mark in ("TBD*", "TBD.", "TBD (Q3)", "[TBD]", "**TBD**", "\\textit{TBD}", "Running...", "coming soon!",
                     "pending review"):
            with self.subTest(mark):
                r = self.check("model,A,B,C,Average (n=2) / x,71.2,80.3,%s,75.8 / y,70.1,60.0,%s,65.0 / "
                               "z,60.1,62.3,57.0,59.8" % (mark, mark))
                self.expect(r, 1, "BLK-007")


class FirstLine(TempCase):
    def test_a_file_without_names(self):
        rows = "t1,71.2,79.0\nt2,65.4,\nt3,80.3,88.0\nmean,72.3,55.7\n"
        for body in (rows, ",,\n" + rows, "m1,71,NA,36\nm2,65,75,70\nm3,80,88,84\n",
                     "m1,71,failed\nm2,65,75\n", "m1,NA,-\nm2,65,75\nm3,66,77\n", "a,60.0\nb,70.0\nc,65.0\n",
                     "x,t1,60.0\nx,t2,70.0\n", "country,2020,2021\na,1.5,2.5\nb,2.5,3.5\n"):
            with self.subTest(body):
                r = self.refuse(self.write(body))
                self.assertIn("a label followed only by numbers and gaps", r.err)
                self.assertIn("pass --header-line ", r.out)

    def test_names_that_are_numbers_need_a_word_of_the_user(self):
        for body in ("m,0.5,0.75,0.95 / a,0.71,0.52,0.21 / b,0.66,0.48,0.19", "country,2020,2021 / a,1.5,2.5 / "
                     "b,2.5,3.5"):
            with self.subTest(body):
                self.expect(self.check(body, "--header-line", "1"), 0)

    def test_names_that_look_like_marks(self):
        for names in ("task,x", "task,A,X", "from,to", "suite,failed,skipped", "item,NO,SE", "Model,Error"):
            with self.subTest(names):
                n = names.count(",")
                self.expect(self.check(names + " / a" + ",1.5" * n + " / b" + ",2.5" * n), 0)

    def test_a_sparse_table_is_refused(self):
        body = "\n".join('{"k%d":%d}' % (i, i) for i in range(800))
        self.assertIn("only 800 filled cells", self.refuse(self.write(body, "t.jsonl")).err)


class ClaimsWithAComma(TempCase):
    BODY = "task;a / t1;71,234 / t2;65,4 / t3;80,3"

    def test_a_claim_is_read_as_the_file_is(self):
        for value in ("72,311", "72,31", "72.311"):
            with self.subTest(value):
                self.expect(self.check(self.BODY, "--claim", "a=" + value), 0)
        self.expect(self.check(self.BODY, "--claim", "a=73,311"), 1, "BLK-004")

    def test_a_decimal_comma_where_the_file_has_points(self):
        r = self.refuse(self.write("task,a\nx,71.2\ny,65.4\n"), "--claim", "a=68,3")
        self.assertIn("with a decimal point", r.err)


class ClosedStreams(TempCase):
    CODE = ("import sys; sys.%s = None; from blankcheck.cli import main; "
            "sys.exit(main(sys.argv[1:]))")

    def code(self, stream, *args):
        env = dict(os.environ, PYTHONPATH=PROJECT, PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run([sys.executable, "-c", self.CODE % stream, *args], env=env, cwd=self.tmp,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)

    def test_the_exit_code_does_not_depend_on_them(self):
        good = self.write("task,a\nx,71.2\ny,65.4\nmean,68.3\n")
        self.assertEqual(self.code("stderr", good).returncode, 0)
        for args in (["absent.csv"], ["--disable", "ZZ", good], ["--no-such-option"], []):
            with self.subTest(args):
                self.assertEqual(self.code("stderr", *args).returncode, 2)
        r = self.code("stdout", good)
        self.assertEqual(r.returncode, 2)
        self.assertIn(b"no standard output", r.stderr)


if __name__ == "__main__":
    unittest.main()
