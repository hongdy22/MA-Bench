#!/usr/bin/env python3
"""Oracle for MA-Bench R9: for each N, the N sites of a face-centred cubic lattice nearest
to a lattice site, scaled as large as fits in the unit sphere. No optimisation, nothing
published is used. Deterministic.

    python3 oracle.py OUT_DIR
"""
import math
import os
import sys

TARGETS = [{"id": "S120", "n": 120}, {"id": "S140", "n": 140}, {"id": "S160", "n": 160}, {"id": "S180", "n": 180}, {"id": "S200", "n": 200}, {"id": "S224", "n": 224}, {"id": "S250", "n": 250}, {"id": "S274", "n": 274}, {"id": "S299", "n": 299}, {"id": "S326", "n": 326}, {"id": "S349", "n": 349}, {"id": "S397", "n": 397}]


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
