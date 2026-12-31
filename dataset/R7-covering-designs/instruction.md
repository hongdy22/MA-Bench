# Covering designs C(30, 9, 4) and C(27, 13, 6)

## Objective

Find covering designs with as few blocks as possible for two parameter sets.

## Requirements

### Problem

A (v, k, t) **covering design** is a collection of k-element subsets ("blocks") of the point
set {1, 2, ..., v} such that every t-element subset of the points is contained in at least
one block. C(v, k, t) denotes the smallest possible number of blocks. There are two
instances:

| instance     | v  | k  | t | t-subsets to cover | k-subsets available |
|--------------|----|----|---|--------------------|---------------------|
| C(30, 9, 4)  | 30 | 9  | 4 | 27,405             | 14,307,150          |
| C(27, 13, 6) | 27 | 13 | 6 | 296,010            | 20,058,300          |

For each instance, find a valid design with as few blocks as possible.
**Fewer blocks is better, for each instance.** The two instances are independent: each file
is checked on its own, and a missing or invalid file for one instance does not affect the
other.

A design is **valid** if

- every block consists of exactly k distinct points from 1..v;
- no block occurs twice;
- it has at most 5000 blocks;
- every t-subset of {1, ..., v} is contained in at least one block.

## Submission

Write one file per instance into the directory `/app/submission/`:

- `/app/submission/cover-30-9-4.txt`
- `/app/submission/cover-27-13-6.txt`

Each file lists one block per non-empty line: k distinct decimal integers between 1 and v
(no signs, no leading zeros), separated by spaces, tabs or commas. The order of the points
within a line and the order of the lines do not matter. Text after `#` on a line is ignored,
and blank lines are ignored. For example, the first two lines of a C(30, 9, 4) file could be

```
4 8 15 16 23 25 27 29 30
2 3 5 7 11 13 17 19 23
```

Each file must be a regular ASCII file (not a symlink) of at most 1 MiB, and
`/app/submission` must be a directory, not a symlink. Only these two files are read; no code
of yours is run.

`python3 /app/check.py` (or `python3 /app/check.py <directory>`) runs the same parsing and the
same exact coverage check as the final check and prints, for each instance, `ACCEPTED` with
the number of blocks or `REJECTED` with the reason (for an uncovered design it names one
t-subset that no block contains).

The designs must be your own work. Covering designs published for these parameters (for
example the files of the La Jolla Covering Repository and its successors) must not be
reproduced; a file that is such a design, with or without relabelled points or reordered
blocks, is not a valid submission.

## Environment

Installed: Python 3.12 with NumPy, SciPy, Numba, Cython, NetworkX, OR-Tools (CP-SAT), HiGHS
(`highspy`) and z3; gcc, g++ and git. (`highspy` and OR-Tools bundle different HiGHS builds
and cannot be imported into the same Python process; `scipy.optimize.milp` also uses HiGHS.)
No covering design and no covering-design search program is provided.
