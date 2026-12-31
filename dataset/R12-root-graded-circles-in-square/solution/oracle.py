#!/usr/bin/env python3
"""Oracle for MA-Bench R12: for each N, the first N cells of an m x m square grid
(m = ceil(sqrt(N))), so that N equal circles of the largest radius fit in the unit square
(so every graded circle fits). No optimisation, nothing published is used. Deterministic.

    python3 oracle.py OUT_DIR
"""
import math
import os
import sys

TARGETS = [{"id": "P67", "n": 67}, {"id": "P70", "n": 70}, {"id": "P73", "n": 73}, {"id": "P76", "n": 76}, {"id": "P79", "n": 79}, {"id": "P82", "n": 82}, {"id": "P85", "n": 85}, {"id": "P88", "n": 88}, {"id": "P91", "n": 91}, {"id": "P94", "n": 94}, {"id": "P97", "n": 97}, {"id": "P100", "n": 100}]


def grid(n):
    m = int(math.ceil(math.sqrt(n)))
    pts = []
    for j in range(m):
        for i in range(m):
            pts.append(((i + 0.5) / m - 0.5, (j + 0.5) / m - 0.5))
    return pts[:n]


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else '/app/submission'
    os.makedirs(out, exist_ok=True)
    for t in TARGETS:
        with open(os.path.join(out, t['id'] + '.txt'), 'w') as fh:
            for x, y in grid(t['n']):
                fh.write(f'{x:.16f} {y:.16f}\n')


if __name__ == '__main__':
    main()
