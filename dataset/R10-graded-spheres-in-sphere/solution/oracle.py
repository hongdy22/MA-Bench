#!/usr/bin/env python3
"""Oracle for MA-Bench R10: for each N, the N sites of a face-centred cubic lattice nearest
to a lattice site, scaled so that N equal spheres of the largest radius fit in the unit
sphere (so every graded sphere fits). No optimisation, nothing published is used.
Deterministic.

    python3 oracle.py OUT_DIR
"""
import math
import os
import sys

TARGETS = [{"id": "G56", "n": 56}, {"id": "G60", "n": 60}, {"id": "G64", "n": 64}, {"id": "G68", "n": 68}, {"id": "G72", "n": 72}, {"id": "G76", "n": 76}, {"id": "G80", "n": 80}, {"id": "G84", "n": 84}, {"id": "G88", "n": 88}, {"id": "G92", "n": 92}, {"id": "G96", "n": 96}, {"id": "G100", "n": 100}]


def fcc_ball(n):
    m = int(math.ceil((2 * n) ** (1 / 3))) + 3
    sites = sorted((i * i + j * j + k * k, i, j, k) for i in range(-m, m + 1)
                   for j in range(-m, m + 1) for k in range(-m, m + 1) if (i + j + k) % 2 == 0)
    return [(i, j, k) for _, i, j, k in sites[:n]]


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else '/app/submission'
    os.makedirs(out, exist_ok=True)
    for t in TARGETS:
        p = fcc_ball(t['n'])
        # nearest-neighbour distance sqrt(2); radius of the ball of centres
        rmax = max(math.sqrt(x * x + y * y + z * z) for x, y, z in p)
        s = 1.0 / (math.sqrt(2) / 2 + rmax) * (1 - 1e-12)
        with open(os.path.join(out, t['id'] + '.xyz'), 'w') as fh:
            for x, y, z in p:
                fh.write(f'{s * x:.16f} {s * y:.16f} {s * z:.16f}\n')


if __name__ == '__main__':
    main()
