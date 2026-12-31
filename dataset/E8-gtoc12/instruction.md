# GTOC12: sustainable asteroid mining fleet

## Objective

Solve the problem of the 12th Global Trajectory Optimisation Competition (GTOC12,
"Sustainable Asteroid Mining", Tsinghua University, 2023). Design a fleet of
low-thrust Mining Ships that launch from the Earth, rendezvous with asteroids to
deploy miners and later to collect the mined mass, and bring that mass back to the
Earth between 64328 MJD and 69807 MJD.

## Requirements

The full problem statement and the solution file format are in

    /app/gtoc12/docs/GTOC12_Problem.pdf
    /app/gtoc12/docs/GTOC12_Submission_Format.pdf

(`pdftotext -layout FILE -` prints them as text). Every dynamical model, constant,
constraint and tolerance in those documents applies unchanged. There is one change:
the bonus coefficient is fixed at B_i = 1 for every asteroid, so the objective is
the total collected mass returned to the Earth,

    J = sum_i M_i   (kg).

Maximise J as far as you can; there is no target value to reach. The parts of the
documents about updating bonus coefficients, the competition website, submission
limits and ranking do not apply.

## Submission

Write your solution to `/app/submission.txt`, in the format of
`GTOC12_Submission_Format.pdf` (the `Result.txt` format). It must be a regular ASCII
file, not a symlink, at most 128 MiB. Every number must be a plain finite decimal
(for example `64328.5`, `-1.2e8`) of at most 64 characters with an exponent of at
most 3 digits; ship and event IDs are integers of at most 6 digits. Only the final
content of `/app/submission.txt` is checked; no code of yours is run.

A file rejected by the official program, or by the format check, is not a valid
solution.

The trajectories must be your own work. Solutions of GTOC12 teams or from the
literature must not be reproduced, in whole or in part; a file containing ships
taken from them is rejected as a whole.

## Environment

### Files

- `/app/gtoc12/GTOC12_Asteroids_Data.txt` is the asteroid catalogue for this task
  (60,000 asteroids, IDs 1 to 60000). It is the only catalogue used when your file
  is checked. Asteroid IDs in your file refer to this catalogue.
- `/app/gtoc12/GTOC12_Verify` is the official GTOC12 verification program for Linux,
  unmodified. It reads `GTOC12_Asteroids_Data.txt` and `Result.txt` from the current
  directory and writes `ScoreData.txt`; its README is in `/app/gtoc12/docs/`.
- `/app/gtoc12/Result_example.txt` is the official one-ship example file (its
  asteroid ID refers to this catalogue).
- `python3 /app/gtoc12/gtoc12_check.py [FILE]` runs the same format and range check
  of every line and the same official program on a copy of the file as the final
  check. It prints `ACCEPTED` with the number of ships, the number of mined
  asteroids and J, or `REJECTED` with the reason.

Installed: Python 3.12 with NumPy, SciPy, SymPy, Numba, pykep 3 (with heyoka and pygmo), CasADi (with
IPOPT), OR-Tools, PySCIPOpt, HiGHS, hapsira, Astropy, pandas and Matplotlib; gcc, g++ and gfortran.
No trajectory-design code for this problem is provided.
