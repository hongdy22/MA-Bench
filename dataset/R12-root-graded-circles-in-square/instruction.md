# Dense packings of graded circles in a square: twelve numbers of circles

## Objective

For each of twelve numbers N, place N circles whose radii are proportional to
sqrt(1), sqrt(2), ..., sqrt(N) inside a square container, without overlap, so that the circles are as large
as possible. The twelve values of N are twelve independent problems.

## Requirements

### Problem

The container is the unit square [-1/2, 1/2] x [-1/2, 1/2] centred at the origin of the
plane. Circle k (k = 1, ..., N) has radius sqrt(k) s for a common scale s. For centres
c_1, ..., c_N the largest admissible scale is

    s = min( min_{i<j} |c_i - c_j| / (sqrt(i) + sqrt(j)) ,  min_k g(c_k) / sqrt(k) ),

where g(c) = 1/2 - max(|x|, |y|) is the distance from c = (x, y) to the boundary of the
square, and the packing is measured by the radius of its largest circle, r = sqrt(N) s.
**For every N, a larger r is better; make each r as large as you can.** Any arrangement is
allowed; circles that can move without touching others ("rattlers") are allowed.

This is the densest packing of a polydisperse set of hard discs, with disc areas
proportional to 1, 2, ..., N, in a square cell (jammed packings of broadly polydisperse
two-dimensional granular and colloidal mixtures). Equivalently, with circle k of radius
exactly sqrt(k), it asks for the smallest enclosing square, of side 1 / s. The targets are N = 67, 70, 73, 76, 79, 82, 85, 88, 91, 94, 97 and 100.

### Validity and evaluation

A packing for N is a list of exactly N centres in Cartesian coordinates, circle 1 (the
smallest) first and circle N (the largest) last, each coordinate of magnitude at most 1.
Its radius r, computed in IEEE double precision by the formula above, must be positive
(all centres strictly inside the container and pairwise distinct).

## Submission

Write one file per target, `/app/submission/P<N>.txt` (for example `P67.txt`), with one
centre per line given as two numbers `x y`, in the order of the circles.

Each file must be a regular ASCII file (not a symbolic link) of at most 1 MiB. Blank lines
are ignored and text from `#` to the end of a line is ignored; numbers are plain decimal or
scientific notation (`0.25`, `-3e-2`). Only the files of the targets are read; a missing
or malformed file leaves that target without a packing and does not affect the others.
Only the final content of `/app/submission` is checked; no code of yours is run.

`python3 /app/targets/check.py` (or `python3 /app/targets/check.py <dir>`) reads the files
with the same parsing and radius computation as the final check and prints, for each
target, r, the scale s, 1 / s and the area fraction, or the reason the file was not
accepted. The target list is also in `/app/targets/targets.txt`.

The packings must be your own work. Packings published for these N must not be
reproduced, and neither may packings obtained from them by rotation, reflection or small
perturbations.

## Environment

Installed: Python 3.12 with NumPy, SciPy, Numba, Cython, NetworkX, pandas, OR-Tools
(CP-SAT), HiGHS (`highspy`) and z3; gcc and g++ (with OpenMP); git. `highspy` and OR-Tools
bundle different HiGHS builds and cannot be imported into the same Python process. No
packing for any of the targets and no packing optimisation code is provided.

## Background

### State of the art

Packing circles with radii proportional to sqrt(1), sqrt(2), ..., sqrt(N) (circle areas
proportional to 1, 2, ..., N) into the smallest square is one of the standard polydisperse
instance families of unequal-circle packing, studied with formulation space search,
quasi-physical and iterated local searches (2013-2015). The best known packings are
collected by E. Specht (Packomania, "circles in a square, r_i = i^(1/2)"). A. Mueller's
packings (published December 2025) set new records for almost every N above 30 and
extended the table to N = 100; E. Specht then improved most of them slightly by exchanging
circles (July 2026). All twelve targets are entries of that December 2025 / July 2026 round.
