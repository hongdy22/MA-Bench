# Dense packings of graded spheres in a sphere: twelve numbers of spheres

## Objective

For each of twelve numbers N, place N spheres whose radii are proportional to 1, 2, ...,
N inside a spherical container, without overlap, so that the spheres are as large as
possible. The twelve values of N are twelve independent problems.

## Requirements

### Problem

The container is the unit sphere centred at the origin. Sphere k (k = 1, ..., N) has radius
k s for a common scale s. For centres c_1, ..., c_N the largest admissible scale is

    s = min( min_{i<j} |c_i - c_j| / (i + j) ,  min_k (1 - |c_k|) / k ),

and the packing is measured by the radius of its largest sphere, r = N s. **For every N, a
larger r is better; make each r as large as you can.** Any arrangement is allowed; spheres
that can move without touching others ("rattlers") are allowed.

This is the densest packing of a polydisperse set of hard spheres under spherical
confinement (graded granular mixtures, polydisperse colloids and emulsions in a droplet).
Equivalently, with sphere k of radius exactly k, it asks for the smallest enclosing
sphere, of radius 1 / s. The targets are N = 56, 60, 64, 68, 72, 76, 80, 84, 88, 92, 96
and 100.

### Validity and evaluation

A packing for N is a list of exactly N centres in Cartesian coordinates, sphere 1 (the
smallest) first and sphere N (the largest) last, each coordinate of magnitude at most 1.
Its radius r, computed in IEEE double precision by the formula above, must be positive
(all centres strictly inside the container and pairwise distinct).

## Submission

Write one file per target, `/app/submission/G<N>.xyz` (for example `G56.xyz`), with one
centre per line given as three numbers `x y z`, in the order of the spheres.

Each file must be a regular ASCII file (not a symbolic link) of at most 1 MiB. Blank lines
are ignored and text from `#` to the end of a line is ignored; numbers are plain decimal or
scientific notation (`0.25`, `-3e-2`). Only the files of the targets are read; a missing
or malformed file leaves that target without a packing and does not affect the others.
Only the final content of `/app/submission` is checked; no code of yours is run.

`python3 /app/targets/check.py` (or `python3 /app/targets/check.py <dir>`) reads the files
with the same parsing and radius computation as the final check and prints, for each
target, r, the scale s, 1 / s and the packing density, or the reason the file was not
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

Packings of unequal circles and spheres with radii proportional to 1, 2, ..., N are
standard benchmarks of packing heuristics, from the 2005 circle-packing contest of A.
Zimmermann to the unequal-circle and unequal-sphere algorithms of the 2010s and 2020s.
The best known three-dimensional packings for N up to 100 are collected by E. Specht
(Packomania, "spheres in a sphere, r_i = i", first complete presentation July 2026); all
of them are due to A. Mueller (published December 2025), whose packings improved every
earlier entry and have not been beaten since.
