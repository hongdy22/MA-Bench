# Thomson problem: twelve numbers of charges on the sphere

## Objective

For each of twelve numbers of points N, find N points on the unit sphere whose Coulomb
energy is as low as possible. The twelve values of N are twelve independent problems.

## Requirements

### Problem

N unit point charges p_1, ..., p_N lie on the unit sphere in three dimensions. Their energy
is

    E = sum_{1 <= i < j <= N} 1 / |p_i - p_j|.

**For every N, lower energy is better; get each energy as low as you can.** Any
configuration on the sphere is allowed; it does not have to have any symmetry.

The targets are N = 470, 510, 550, 582, 672, 752, 842, 942, 1152, 1382, 1632 and 2000.

### Validity and evaluation

A configuration for N is a list of exactly N points, each given by three Cartesian
coordinates. Every point is first divided by its Euclidean length, so it is projected
radially onto the unit sphere; a point of length below 1e-6 is not accepted. After the
projection, no two points may be closer than 0.001. The energy is computed in IEEE double
precision from the projected points, with exactly rounded summation of the pair terms
(Python `math.fsum`).

## Submission

Write one file per target, `/app/submission/N<N>.xyz` (for example `N470.xyz`,
`N2000.xyz`), with one point per line given as three numbers `x y z`.

Each file must be a regular ASCII file (not a symbolic link) of at most 1 MiB. Blank lines
are ignored and text from `#` to the end of a line is ignored; numbers are plain decimal or
scientific notation (`1.25`, `-3e-2`) with absolute value at most 1000. Only the files of
the targets are read; a missing or malformed file leaves that target without a
configuration and does not affect the others. Only the final content of `/app/submission`
is checked; no code of yours is run.

`python3 /app/targets/check.py` (or `python3 /app/targets/check.py <dir>`) reads the files
with the same parsing and energy computation as the final check and prints, for each
target, the energy or the reason the file was not accepted. The target list is also in
`/app/targets/targets.txt`.

The configurations must be your own work. Configurations published for these targets must
not be reproduced, and neither may configurations obtained from them by rotation,
reflection, translation, relabelling of the particles or small perturbations.

## Environment

Installed: Python 3.12 with NumPy, SciPy, Numba, Cython, NetworkX, pandas, OR-Tools
(CP-SAT), HiGHS (`highspy`) and z3; gcc and g++ (with OpenMP); git. `highspy` and OR-Tools
bundle different HiGHS builds and cannot be imported into the same Python process. No
configuration for any of the targets and no global-optimisation code for this problem is
provided.

## Background

### State of the art

The problem was posed by J. J. Thomson in 1904. Optimality is proved only for N <= 6 and
N = 12 (N = 5 by Schwartz, computer-assisted, 2013). For larger N only putative global
minima from numerical searches exist. Basin-hopping searches (Wales and Ulker, Phys. Rev.
B 74, 212101 (2006), all N <= 400 and selected larger N; Wales, McKay and Altschuler, Phys.
Rev. B 79, 224115 (2009), selected N up to 4352) produced the lowest configurations tabulated
in the Cambridge Cluster Database; constructions from icosadeltahedral lattices with added
dislocation defects (Altschuler, Pérez-Garrido and others) gave many of the earlier values.
The number of local minima grows exponentially with N, and for N in the hundreds and
thousands the low-energy configurations differ by the arrangement of the defects (scars)
in an otherwise hexagonal lattice.
