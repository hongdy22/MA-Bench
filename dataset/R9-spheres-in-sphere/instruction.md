# Dense packings of equal spheres in a sphere: twelve numbers of spheres

## Objective

For each of twelve numbers N, place N equal, non-overlapping spheres inside a spherical
container so that the common radius of the spheres is as large as possible. The twelve
values of N are twelve independent problems.

## Requirements

### Problem

The container is the unit sphere centred at the origin. For sphere centres c_1, ..., c_N
the packing radius is

    r = min( min_{i<j} |c_i - c_j| / 2 ,  min_i (1 - |c_i|) ),

the largest radius for which N equal spheres with these centres are pairwise
non-overlapping and all inside the container. **For every N, a larger radius is better;
make each radius as large as you can.** Any arrangement is allowed; spheres that can move
without touching others ("rattlers") are allowed.

This is the problem of the densest finite packing of equal spheres under spherical
confinement (colloidal clusters formed in emulsion droplets, granular matter in a
container). The targets are N = 120, 140, 160, 180, 200, 224, 250, 274, 299, 326, 349
and 397.

### Validity and evaluation

A packing for N is a list of exactly N centres in Cartesian coordinates, each coordinate
of magnitude at most 1. Its radius r, computed in IEEE double precision by the formula
above, must be positive (all centres strictly inside the container and pairwise
distinct).

## Submission

Write one file per target, `/app/submission/S<N>.xyz` (for example `S120.xyz`), with one
centre per line given as three numbers `x y z`.

Each file must be a regular ASCII file (not a symbolic link) of at most 1 MiB. Blank lines
are ignored and text from `#` to the end of a line is ignored; numbers are plain decimal or
scientific notation (`0.25`, `-3e-2`). Only the files of the targets are read; a missing
or malformed file leaves that target without a packing and does not affect the others.
Only the final content of `/app/submission` is checked; no code of yours is run.

`python3 /app/targets/check.py` (or `python3 /app/targets/check.py <dir>`) reads the files
with the same parsing and radius computation as the final check and prints, for each
target, the radius (and the corresponding density N r^3) or the reason the file was not
accepted. The target list is also in `/app/targets/targets.txt`.

The packings must be your own work. Packings published for these N must not be
reproduced, and neither may packings obtained from them by rotation, reflection,
relabelling of the spheres or small perturbations.

## Environment

Installed: Python 3.12 with NumPy, SciPy, Numba, Cython, NetworkX, pandas, OR-Tools
(CP-SAT), HiGHS (`highspy`) and z3; gcc and g++ (with OpenMP); git. `highspy` and OR-Tools
bundle different HiGHS builds and cannot be imported into the same Python process. No
packing for any of the targets and no packing optimisation code is provided.

## Background

### State of the art

Optimal packings are proved only for very small N. For larger N the best known packings
come from heuristic searches and are collected by E. Specht (Packomania, "spheres in a
sphere", complete up to N = 1000). Contributions include H. Pfoertner's tables (2013),
W. Huang and L. Yu's serial symmetrical relocation algorithm (2012), and two independent
2024 improvements of most entries between N = 100 and N = 400: X. Lai, J.-K. Hao, D. Yue
and Y. Zhou (solution-space exploring and descent, Comput. Oper. Res. 164, 106522
(2024)) and J. Zhou, S. Ren, K. He, Y. Liu and C.-M. Li. The twelve targets are among the
entries last improved by the two 2024 groups.
