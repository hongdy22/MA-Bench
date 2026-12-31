#!/usr/bin/env python3
"""Oracle for MA-Bench R11: for each N, the N sites of a triangular lattice nearest to a
lattice site, scaled so that N equal circles of the largest radius fit in the unit circle
(so every graded circle fits). No optimisation, nothing published is used. Deterministic.

    python3 oracle.py OUT_DIR
"""
import math
import os
import sys

TARGETS = [{"id": "D104", "n": 104}, {"id": "D113", "n": 113}, {"id": "D120", "n": 120}, {"id": "D128", "n": 128}, {"id": "D136", "n": 136}, {"id": "D145", "n": 145}, {"id": "D152", "n": 152}, {"id": "D160", "n": 160}, {"id": "D166", "n": 166}, {"id": "D175", "n": 175}, {"id": "D184", "n": 184}, {"id": "D196", "n": 196}]


def hex_disc(n):
    m = int(math.ceil(math.sqrt(n))) + 3
    sites = []
    for i in range(-2 * m, 2 * m + 1):
        for j in range(-2 * m, 2 * m + 1):
            x, y = i + 0.5 * j, j * math.sqrt(3) / 2
            sites.append((round(x * x + y * y, 9), i, j, x, y))
    sites.sort()
    p = [(x, y) for _, _, _, x, y in sites[:n]]
    rmax = max(math.hypot(x, y) for x, y in p)
    # nearest-neighbour distance 1 -> equal circles of radius 1/2 before scaling
    s = 1.0 / (0.5 + rmax) * (1 - 1e-12)
    return [(s * x, s * y) for x, y in p]


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else '/app/submission'
    os.makedirs(out, exist_ok=True)
    for t in TARGETS:
        with open(os.path.join(out, t['id'] + '.txt'), 'w') as fh:
            for x, y in hex_disc(t['n']):
                fh.write(f'{x:.16f} {y:.16f}\n')


if __name__ == '__main__':
    main()
