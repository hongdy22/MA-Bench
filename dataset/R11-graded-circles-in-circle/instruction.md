# Dense packings of graded circles in a circle: twelve numbers of circles

## Objective

For each of twelve numbers N, place N circles whose radii are proportional to 1, 2, ...,
N inside a circular container, without overlap, so that the circles are as large as
possible. The twelve values of N are twelve independent problems.

## Requirements

### Problem

The container is the unit circle (disc) centred at the origin of the plane. Circle k
(k = 1, ..., N) has radius k s for a common scale s. For centres c_1, ..., c_N the largest
admissible scale is

    s = min( min_{i<j} |c_i - c_j| / (i + j) ,  min_k (1 - |c_k|) / k ),

and the packing is measured by the radius of its largest circle, r = N s. **For every N,
a larger r is better; make each r as large as you can.** Any arrangement is allowed;
circles that can move without touching others ("rattlers") are allowed.

This is the densest packing of a polydisperse set of hard discs in a circular container
(cross-sections of bundles of fibres, cables or pipes of graded diameters; polydisperse
two-dimensional granular layers). Equivalently, with circle k of radius exactly k, it asks
for the smallest enclosing circle, of radius 1 / s. The targets are N = 104, 113, 120, 128,
136, 145, 152, 160, 166, 175, 184 and 196.

### Validity and evaluation

A packing for N is a list of exactly N centres in Cartesian coordinates, circle 1 (the
smallest) first and circle N (the largest) last, each coordinate of magnitude at most 1.
Its radius r, computed in IEEE double precision by the formula above, must be positive
(all centres strictly inside the container and pairwise distinct).

## Submission

Write one file per target, `/app/submission/D<N>.txt` (for example `D104.txt`), with one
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

Packing circles with radii proportional to 1, 2, ..., N into the smallest circle was the
subject of A. Zimmermann's 2005 circle-packing contest (N up to 50, 155 participants) and
has since been a standard benchmark of unequal-circle packing heuristics (quasi-physical
and quasi-human algorithms, iterated tabu and perturbation searches by W. Huang, K. He,
J.-K. Hao, Z. Zeng and co-workers, 2010-2024). The best known packings are collected by E.
Specht (Packomania, "circles in a circle, r_i = i"). A. Mueller's packings (2015, published
December 2025) improved almost every entry above N = 50 by a large margin; in July and
September 2026 W. Heap improved over a hundred of them again. All twelve targets are
entries improved in 2026.
