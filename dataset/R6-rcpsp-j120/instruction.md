# Resource-constrained project scheduling: the 272 open PSPLIB j120 instances

## Objective

Find feasible schedules with makespans as small as possible for the 272 instances of the PSPLIB
j120 set (single-mode resource-constrained project scheduling problem, RCPSP, 120 activities)
whose optimal makespan is still unknown. The quantity of interest is the sum of the 272
makespans; smaller is better.

## Requirements

### Problem

Each instance has n = 122 jobs numbered 1..122: job 1 is a dummy source and job 122 a dummy sink
(both with duration 0 and no resource use); jobs 2..121 are the 120 real activities. Job j has an
integer duration d_j and uses r_jk units of each of 4 renewable resources k = 1..4 while it is in
process; resource k has a constant capacity R_k. Precedence relations "j before i" are
finish-to-start without lag.

A schedule assigns every job an integer start time S_j >= 0. Job j occupies the half-open time
interval [S_j, S_j + d_j). The schedule is feasible if

- for every precedence relation j -> i: S_i >= S_j + d_j;
- for every resource k and every integer time t: the sum of r_jk over the jobs in process at t
  (S_j <= t < S_j + d_j) is at most R_k.

There is no preemption, a single mode per job, and no release dates or deadlines. The makespan of
a schedule is max_j (S_j + d_j).

## Submission

Write one file per instance, `/app/submission/<instance>.txt` (for example
`/app/submission/j12011_4.txt`), containing the start times S_1, ..., S_122 in job order, dummies
included: exactly 122 non-negative decimal integers (no sign, no leading zeros, at most 1000000),
separated by whitespace; one per line is customary. A `#` starts a comment that runs to the end
of its line. Each file must be a regular file (not a symlink), ASCII, at most 65536 bytes.

All 272 files are required. The submission is valid only if every instance file is present and
its schedule is feasible; if any instance is missing, malformed or infeasible, the submission as
a whole is invalid. Files in `/app/submission` with other names are not read.

`python3 /app/check.py` (or `python3 /app/check.py <dir>`) applies exactly these rules to a
directory and prints one JSON object: whether the whole submission is valid, the sum of the
makespans, the first errors, and the makespan of every feasible instance.

## Environment

### Data (in the container)

- `/app/data/instances.txt`: the 272 instance names, one per line (`j12011_4` is PSPLIB j120
  parameter set 11, instance 4).
- `/app/data/<instance>.sm`: the unmodified PSPLIB file in the standard `.sm` format:
  - `RESOURCES`: 4 renewable, 0 nonrenewable, 0 doubly constrained;
  - `PRECEDENCE RELATIONS`: one line per job: `jobnr  #modes(=1)  #successors  successors...`;
  - `REQUESTS/DURATIONS`: after a header and a dashed line, one line per job:
    `jobnr  mode(=1)  duration  R1 R2 R3 R4`;
  - `RESOURCEAVAILABILITIES`: after a header line, the 4 capacities;
  - `PROJECT INFORMATION` holds `MPM-Time`, the critical-path length (the precedence-only lower
    bound); `horizon`, `duedate` and `tardcost` are not used here.
  Jobs are numbered topologically (every successor has a larger number than its predecessor).
- `/app/data/bounds.json`: for every instance the best published lower bound (`lower_bound`),
  a value only: no schedule reaching it is published.

The 272 instances are those of the 600 in j120 that are still open, i.e. no published schedule
matches the best published lower bound. The lower bounds come from the OR&S RCPLIB data sheet
(Ghent University, version of February 2025) and from Heinz, Hanzalek & Vilim (arXiv:2508.20056,
2025); the instance list follows the PSPLIB lists as served on 2026-10-04.

Python 3.12 with NumPy, SciPy (including `scipy.optimize.milp`), Numba, Cython, NetworkX, pandas,
OR-Tools (including CP-SAT) and z3; gcc/g++, make, git.
