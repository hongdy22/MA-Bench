#!/usr/bin/env python3
"""Oracle for MA-Bench R8: one textbook starting configuration per target, relaxed once
to the nearest local minimum. Deterministic; no search, nothing published is used.

Each N: generalised spiral points (Rakhmanov, Saff and Zhou 1994), relaxed with
L-BFGS on the projected energy.

    python3 oracle.py OUT_DIR
"""
import math
import os
import sys

import numpy as np
from scipy.optimize import minimize

SYSTEM = 'thomson'
TARGETS = [{"id": "N470", "n": 470}, {"id": "N510", "n": 510}, {"id": "N550", "n": 550}, {"id": "N582", "n": 582}, {"id": "N672", "n": 672}, {"id": "N752", "n": 752}, {"id": "N842", "n": 842}, {"id": "N942", "n": 942}, {"id": "N1152", "n": 1152}, {"id": "N1382", "n": 1382}, {"id": "N1632", "n": 1632}, {"id": "N2000", "n": 2000}]
RHO = 14.0


def spiral(n):
    """Generalised spiral points on the unit sphere (Rakhmanov, Saff and Zhou)."""
    pts = np.zeros((n, 3))
    phi = 0.0
    for k in range(n):
        h = -1.0 + 2.0 * k / (n - 1)
        theta = math.acos(h)
        if k in (0, n - 1):
            phi = 0.0 if k == 0 else phi
        else:
            phi = (phi + 3.6 / math.sqrt(n * (1.0 - h * h))) % (2.0 * math.pi)
        pts[k] = (math.sin(theta) * math.cos(phi), math.sin(theta) * math.sin(phi), h)
    return pts


def fcc_ball(n, spacing):
    """The n sites of a face-centred cubic lattice nearest to a lattice site (ties broken
    lexicographically), nearest-neighbour distance `spacing`."""
    m = int(math.ceil((2 * n) ** (1 / 3))) + 3
    sites = []
    for i in range(-m, m + 1):
        for j in range(-m, m + 1):
            for k in range(-m, m + 1):
                if (i + j + k) % 2 == 0:
                    sites.append((i * i + j * j + k * k, i, j, k))
    sites.sort()
    a = spacing / math.sqrt(2.0)
    return np.array([[i * a, j * a, k * a] for _, i, j, k in sites[:n]], dtype=float)


def energy_grad(x, n, sig2=None):
    p = x.reshape(n, 3)
    if SYSTEM == 'thomson':
        r = np.linalg.norm(p, axis=1)
        u = p / r[:, None]
        d = u[:, None, :] - u[None, :, :]
        d2 = (d * d).sum(-1)
        np.fill_diagonal(d2, 1.0)
        inv = 1.0 / np.sqrt(d2)
        np.fill_diagonal(inv, 0.0)
        e = inv.sum() / 2.0
        gu = -(d * (inv ** 3)[:, :, None]).sum(1)
        # chain rule through u = p / |p|
        g = (gu - (gu * u).sum(1)[:, None] * u) / r[:, None]
        return e, g.ravel()
    d = p[:, None, :] - p[None, :, :]
    d2 = (d * d).sum(-1)
    np.fill_diagonal(d2, 1.0)
    if SYSTEM == 'morse':
        r = np.sqrt(d2)
        ex = np.exp(RHO * (1.0 - r))
        v = ex * (ex - 2.0)
        dv = -2.0 * RHO * ex * (ex - 1.0)
        np.fill_diagonal(v, 0.0)
        np.fill_diagonal(dv, 0.0)
        e = v.sum() / 2.0
        g = ((dv / r)[:, :, None] * d).sum(1)
        return e, g.ravel()
    s2 = np.ones_like(d2) if sig2 is None else sig2
    q = (s2 / d2) ** 3
    v = 4.0 * (q * q - q)
    dv_d2 = 4.0 * (-6.0 * q * q + 3.0 * q) / d2
    np.fill_diagonal(v, 0.0)
    np.fill_diagonal(dv_d2, 0.0)
    e = v.sum() / 2.0
    g = (2.0 * dv_d2[:, :, None] * d).sum(1)
    return e, g.ravel()


def relax(p, sig2=None):
    n = len(p)
    res = minimize(energy_grad, p.ravel(), args=(n, sig2), jac=True, method='L-BFGS-B',
                   options={'maxiter': 20000, 'maxcor': 20, 'gtol': 1e-10, 'ftol': 1e-15})
    out = res.x.reshape(n, 3)
    if SYSTEM == 'thomson':
        out = out / np.linalg.norm(out, axis=1)[:, None]
    return out


def build(target):
    n = target['n']
    if SYSTEM == 'thomson':
        return relax(spiral(n)), None
    spacing = 1.0 if SYSTEM == 'morse' else 2.0 ** (1.0 / 6.0)
    kinds = ['A'] * n if SYSTEM == 'blj' else None
    return relax(fcc_ball(n, spacing)), kinds


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else '/app/submission'
    os.makedirs(out, exist_ok=True)
    for t in TARGETS:
        p, kinds = build(t)
        lines = []
        for i, (x, y, z) in enumerate(p):
            pre = f'{kinds[i]} ' if kinds else ''
            lines.append(f'{pre}{x:.15f} {y:.15f} {z:.15f}')
        with open(os.path.join(out, t['id'] + '.xyz'), 'w') as fh:
            fh.write('\n'.join(lines) + '\n')
        print(t['id'], 'written', flush=True)


if __name__ == '__main__':
    main()
