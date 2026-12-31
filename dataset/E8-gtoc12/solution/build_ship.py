#!/usr/bin/env python3
"""Oracle for E8: build ONE mining ship from scratch, with our own low-thrust legs.

Nothing here is taken from any published GTOC12 solution: the target asteroid is chosen
by a Lambert scan over a handful of low-energy near-Earth candidates, and every thrust
arc is found by Newton shooting through our own propagator. The ship

    launch (Earth) -> rendezvous A, deploy miner -> coast on A's orbit
                   -> rendezvous A again, collect -> thrust home -> Earth flyby, unload

A single-asteroid round trip is the lowest rung of the problem; it is what the oracle
has to prove the grader accepts, not a good solution.

The propagator follows the submission-format document: two-body dynamics plus thrust,
thrust given by the cubic Lagrange polynomial through the four nearest 1-day samples of
the burning arc, mass rate -|T|/(Isp g0). It is integrated with fixed-step RK4 (10 steps
per day, aligned with the samples).

usage: build_ship.py --catalogue GTOC12_Asteroids_Data.txt --out Result.txt [--ids 13270,...]
Deterministic. Runtime a few minutes on one core.
"""
import argparse
import math
import sys

import numpy as np

try:
    from numba import njit
except ImportError:  # works without numba, only slower
    def njit(*a, **k):
        if a and callable(a[0]):
            return a[0]
        return lambda f: f

MU = 1.32712440018e11          # km^3/s^2
AU = 1.49597870691e8           # km
DAY = 86400.0
YEAR = 365.25
G0 = 9.80665                   # m/s^2
ISP = 4000.0
VEX = ISP * G0                 # m/s
T0, TEND = 64328.0, 69807.0
EARTH = (1.49579151285e8, 1.65519129162e-2, 4.64389155500e-3, 1.98956406477e2,
         2.62960364700e2, 3.58039899470e2)   # a km, e, i/Om/om/M0 deg @ 64328


# ---------------------------------------------------------------- ephemerides
def kep2cart(a, e, inc, Om, om, M0, t, t0=T0):
    inc, Om, om, M0 = (math.radians(x) for x in (inc, Om, om, M0))
    n = math.sqrt(MU / a ** 3)
    M = M0 + n * (t - t0) * DAY
    M = math.fmod(M, 2 * math.pi)
    E = M if e < 0.8 else math.pi
    for _ in range(100):
        dE = (E - e * math.sin(E) - M) / (1 - e * math.cos(E))
        E -= dE
        if abs(dE) < 1e-15:
            break
    f = 2 * math.atan2(math.sqrt(1 + e) * math.sin(E / 2), math.sqrt(1 - e) * math.cos(E / 2))
    p = a * (1 - e * e)
    r = p / (1 + e * math.cos(f))
    cO, sO, co, so, ci, si = (math.cos(Om), math.sin(Om), math.cos(om), math.sin(om),
                              math.cos(inc), math.sin(inc))
    P = np.array([cO * co - sO * so * ci, sO * co + cO * so * ci, so * si])
    Q = np.array([-cO * so - sO * co * ci, -sO * so + cO * co * ci, co * si])
    rv = r * (P * math.cos(f) + Q * math.sin(f))
    vv = math.sqrt(MU / p) * (-P * math.sin(f) + Q * (e + math.cos(f)))
    return rv, vv


def earth(t):
    return kep2cart(*EARTH, t)


def load_catalogue(path):
    cat = {}
    with open(path) as fh:
        next(fh)
        for line in fh:
            f = line.split()
            if len(f) == 8:
                cat[int(f[0])] = (float(f[2]) * AU, float(f[3]), float(f[4]), float(f[5]),
                                  float(f[6]), float(f[7]))
    return cat


# ---------------------------------------------------------------- Lambert (universal variables)
def _stumpff(z):
    if z > 1e-8:
        s = math.sqrt(z)
        return (1 - math.cos(s)) / z, (s - math.sin(s)) / s ** 3
    if z < -1e-8:
        s = math.sqrt(-z)
        return (math.cosh(s) - 1) / (-z), (math.sinh(s) - s) / s ** 3
    return 0.5, 1 / 6


def lambert(r1, r2, tof):
    """Prograde, zero-revolution. tof in seconds. Returns (v1, v2) or None."""
    n1, n2 = np.linalg.norm(r1), np.linalg.norm(r2)
    cth = float(np.dot(r1, r2) / (n1 * n2))
    dth = math.acos(max(-1.0, min(1.0, cth)))
    if np.cross(r1, r2)[2] < 0:
        dth = 2 * math.pi - dth
    A = math.sin(dth) * math.sqrt(n1 * n2 / (1 - math.cos(dth)))
    if abs(A) < 1e-12:
        return None

    def F(z):
        C, S = _stumpff(z)
        y = n1 + n2 + A * (z * S - 1) / math.sqrt(C)
        if y < 0:
            return None, None
        x = math.sqrt(y / C)
        return (x ** 3 * S + A * math.sqrt(y)) / math.sqrt(MU), y

    lo, hi = -4 * math.pi ** 2, 4 * math.pi ** 2 - 1e-6
    # move lo up until y >= 0
    while F(lo)[0] is None:
        lo = (lo + hi) / 2 if lo < 0 else lo + 0.1
        if lo >= hi:
            return None
    t_lo, t_hi = F(lo)[0], F(hi)[0]
    if t_hi is None or not (t_lo <= tof <= t_hi):
        return None
    for _ in range(200):
        z = 0.5 * (lo + hi)
        t, _y = F(z)
        if t is None or t < tof:
            lo = z
        else:
            hi = z
        if hi - lo < 1e-12:
            break
    _t, y = F(0.5 * (lo + hi))
    f = 1 - y / n1
    g = A * math.sqrt(y / MU)
    gd = 1 - y / n2
    v1 = (r2 - f * r1) / g
    v2 = (gd * r2 - r1) / g
    return v1, v2


# ---------------------------------------------------------------- propagation
@njit(cache=False)
def _thrust(t, ts, Ts):
    n = ts.shape[0]
    k = 0
    # ts is a uniform 1-day grid from ts[0]
    k = int(math.floor(t - ts[0]))
    if k < 0:
        k = 0
    if k > n - 2:
        k = n - 2
    lo = k - 1
    if lo > n - 4:
        lo = n - 4
    if lo < 0:
        lo = 0
    hi = lo + 4
    if hi > n:
        hi = n
    out = np.zeros(3)
    for i in range(lo, hi):
        w = 1.0
        for j in range(lo, hi):
            if j != i:
                w *= (t - ts[j]) / (ts[i] - ts[j])
        out += w * Ts[i]
    return out


@njit(cache=False)
def _rhs(t_day, y, ts, Ts):
    r = y[0:3]
    rn = math.sqrt(r[0] ** 2 + r[1] ** 2 + r[2] ** 2)
    T = _thrust(t_day, ts, Ts)
    Tm = math.sqrt(T[0] ** 2 + T[1] ** 2 + T[2] ** 2)
    out = np.empty(7)
    out[0:3] = y[3:6]
    out[3:6] = -MU * r / rn ** 3 + (T / 1000.0) / y[6]
    out[6] = -Tm / VEX
    return out * DAY  # per day


@njit(cache=False)
def propagate_arc(y0, ts, Ts, sub):
    """Integrate across a burning arc whose samples sit on a 1-day grid ts (days)."""
    y = y0.copy()
    for k in range(ts.shape[0] - 1):
        h = (ts[k + 1] - ts[k]) / sub
        t = ts[k]
        for _ in range(sub):
            k1 = _rhs(t, y, ts, Ts)
            k2 = _rhs(t + h / 2, y + h / 2 * k1, ts, Ts)
            k3 = _rhs(t + h / 2, y + h / 2 * k2, ts, Ts)
            k4 = _rhs(t + h, y + h * k3, ts, Ts)
            y = y + h / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
            t += h
    return y


def hat_basis(ndays, K):
    """(ndays+1) x K piecewise-linear hat functions on K evenly spaced knots."""
    x = np.linspace(0.0, 1.0, ndays + 1)
    knots = np.linspace(0.0, 1.0, K)
    B = np.zeros((ndays + 1, K))
    for j in range(K):
        B[:, j] = np.interp(x, knots, np.eye(K)[j])
    return B


# ---------------------------------------------------------------- shooting
def solve_leg(y0_fn, x0, ndays, t_start, target, K, free_v=True, iters=60, sub=10,
              tmax=0.5, verbose=False):
    """Newton least-norm shooting.

    x = [dv (3, km/s, only if free_v), c (3K, N)]; thrust samples T = B @ c.
    y0_fn(dv) gives the initial state. target(y) gives the residual vector (scaled).
    """
    ts = t_start + np.arange(ndays + 1, dtype=float)
    B = hat_basis(ndays, K)
    nv = 3 if free_v else 0

    def unpack(x):
        c = x[nv:].reshape(K, 3)
        return x[:nv], B @ c

    def run(x):
        dv, Ts = unpack(x)
        return propagate_arc(y0_fn(dv), ts, Ts, sub)

    # variable scaling: keep launch v-inf corrections small; the thrust does the work
    scale = np.concatenate([np.full(nv, 0.01), np.full(3 * K, 0.1)])
    x = np.array(x0, float)
    for it in range(iters):
        y = run(x)
        F = target(y)
        nF = np.linalg.norm(F)
        if verbose:
            print(f'    it {it:2d} |F| {nF:.3e}', file=sys.stderr)
        if nF < 1e-4:
            return x, ts, unpack(x)[1], y, True
        J = np.zeros((F.size, x.size))
        for j in range(x.size):
            h = 1e-6 * scale[j]
            xp = x.copy(); xp[j] += h
            J[:, j] = (target(run(xp)) - F) / h
        Js = J * scale
        step = -scale * (np.linalg.pinv(Js, rcond=1e-12) @ F)
        # damp if needed
        lam = 1.0
        xn = x + step
        for _ in range(4):
            xn = x + lam * step
            if np.linalg.norm(target(run(xn))) < nF:
                break
            lam *= 0.5
        x = xn
    y = run(x)
    return x, ts, unpack(x)[1], y, np.linalg.norm(target(y)) < 1e-4


# ---------------------------------------------------------------- leg builders
def outbound(el, t0, t1, m0, K=8, verbose=False):
    """Earth launch at t0 -> rendezvous with asteroid (elements el) at t1 (integer days)."""
    rE, vE = earth(t0)
    rA, vA = kep2cart(*el, t1)
    lam = lambert(rE, rA, (t1 - t0) * DAY)
    if lam is None:
        return None
    vinf0 = lam[0] - vE

    def y0_fn(dv):
        return np.concatenate([rE, vE + vinf0 + dv, [m0]])

    def target(y):
        return np.concatenate([(y[0:3] - rA) / 1000.0, (y[3:6] - vA) / 1e-3])  # 1000 km, m/s

    x0 = np.zeros(3 + 3 * K)
    x, ts, Ts, y, ok = solve_leg(y0_fn, x0, int(t1 - t0), t0, target, K, verbose=verbose)
    vinf = vinf0 + x[:3]
    return dict(ok=ok, ts=ts, Ts=Ts, y_end=y, y0=y0_fn(x[:3]), vE=vE, vinf=vinf,
                tmax=float(np.max(np.linalg.norm(Ts, axis=1))), rA=rA, vA=vA)


def inbound(el, t2, t3, m2, K=8, verbose=False):
    """Depart asteroid at t2 (state = asteroid) -> Earth flyby at t3, position match only."""
    rA, vA = kep2cart(*el, t2)
    rE, vE = earth(t3)
    y0 = np.concatenate([rA, vA, [m2]])
    lam = lambert(rA, rE, (t3 - t2) * DAY)
    if lam is None:
        return None
    ndays = int(t3 - t2)
    # warm start: the departure impulse of the Lambert arc spread over the first 30 days
    dv_dep = lam[0] - vA
    acc = dv_dep * 1000 / (30 * DAY)                       # m/s^2
    Tguess = acc * m2                                       # N
    K_first = max(1, int(round((K - 1) * 30 / ndays)))
    c0 = np.zeros((K, 3)); c0[:K_first + 1] = Tguess

    def target(y):
        return (y[0:3] - rE) / 1000.0

    x, ts, Ts, y, ok = solve_leg(lambda dv: y0, c0.ravel(), ndays, t2, target, K,
                                 free_v=False, verbose=verbose)
    vinf = np.linalg.norm(y[3:6] - vE)
    return dict(ok=ok, ts=ts, Ts=Ts, y_end=y, y0=y0, vinf=vinf, rE=rE, vE=vE,
                tmax=float(np.max(np.linalg.norm(Ts, axis=1))))


# ---------------------------------------------------------------- search
def scan_out(el, m0):
    best = None
    for t0 in np.arange(T0 + 1, T0 + 500, 5.0):
        rE, vE = earth(t0)
        for tof in range(120, 600, 10):
            rA, vA = kep2cart(*el, t0 + tof)
            lam = lambert(rE, rA, tof * DAY)
            if lam is None:
                continue
            vinf = np.linalg.norm(lam[0] - vE)
            if vinf > 5.0:
                continue
            dva = np.linalg.norm(lam[1] - vA)
            # arrival dv must be delivered by 0.6 N over the leg; prefer short + cheap
            cost = dva + 0.0005 * (t0 + tof - T0)
            if best is None or cost < best[0]:
                best = (cost, t0, t0 + tof, vinf, dva)
    return best


def scan_in(el, m2):
    best = None
    for t3 in np.arange(TEND - 5, TEND - 400, -5.0):
        rE, vE = earth(t3)
        for tof in range(150, 700, 10):
            t2 = t3 - tof
            rA, vA = kep2cart(*el, t2)
            lam = lambert(rA, rE, tof * DAY)
            if lam is None:
                continue
            vinf = np.linalg.norm(lam[1] - vE)
            if vinf > 4.5:
                continue
            dvd = np.linalg.norm(lam[0] - vA)
            cost = dvd + 0.0005 * (TEND - t2)
            if best is None or cost < best[0]:
                best = (cost, t2, t3, vinf, dvd)
    return best


# ---------------------------------------------------------------- output
def fmt(x):
    return repr(float(x))


def ev_line(ship, ev, t, r, v, m):
    return ' '.join([str(ship), str(ev), fmt(t)] + [fmt(c) for c in r] + [fmt(c) for c in v] + [fmt(m)])


def arc_lines(ship, ts, Ts):
    L = [' '.join([str(ship), '-1', fmt(ts[0]), '0.0', '0.0', '0.0'])]
    for t, T in zip(ts, Ts):
        L.append(' '.join([str(ship), '-1', fmt(t)] + [fmt(c) for c in T]))
    L.append(' '.join([str(ship), '-1', fmt(ts[-1]), '0.0', '0.0', '0.0']))
    return L


def build(cat, ids, m0, verbose=False):
    for aid in ids:
        el = cat[aid]
        so = scan_out(el, m0)
        if so is None:
            print(f'{aid}: no outbound window', file=sys.stderr); continue
        _, t0, t1, vinf0, dva = so
        print(f'{aid}: outbound {t0:.0f}->{t1:.0f}  vinf {vinf0:.2f}  arrival dv {dva:.2f} km/s',
              file=sys.stderr)
        leg1 = outbound(el, t0, t1, m0, verbose=verbose)
        if not leg1 or not leg1['ok'] or leg1['tmax'] > 0.55 or np.linalg.norm(leg1['vinf']) > 5.8:
            print(f'   outbound failed: {leg1 and (leg1["ok"], leg1["tmax"], np.linalg.norm(leg1["vinf"]))}',
                  file=sys.stderr)
            continue
        m1 = leg1['y_end'][6]
        si = scan_in(el, m1 - 40)
        if si is None:
            print('   no inbound window', file=sys.stderr); continue
        _, t2, t3, vinf3, dvd = si
        print(f'   inbound {t2:.0f}->{t3:.0f}  vinf {vinf3:.2f}  departure dv {dvd:.2f} km/s',
              file=sys.stderr)
        if t2 - t1 < YEAR + 1:
            continue
        collected = math.floor(10.0 * (t2 - t1) / YEAR * 1e6) / 1e6
        m2 = m1 - 40 + collected
        leg2 = inbound(el, t2, t3, m2, verbose=verbose)
        if not leg2 or not leg2['ok'] or leg2['tmax'] > 0.55 or leg2['vinf'] > 5.8:
            print(f'   inbound failed: {leg2 and (leg2["ok"], leg2["tmax"], leg2["vinf"])}',
                  file=sys.stderr)
            continue
        m3 = leg2['y_end'][6]
        print(f'   OK: collected {collected:.6f} kg, final mass {m3 - collected:.3f}',
              file=sys.stderr)
        return aid, (t0, t1, t2, t3), leg1, leg2, collected
    return None


def ship_lines(S, cat, res, m0):
    aid, (t0, t1, t2, t3), leg1, leg2, collected = res
    L = []
    y0 = leg1['y0']
    L.append(ev_line(S, 0, t0, y0[0:3], leg1['vE'], m0))
    L.append(ev_line(S, 0, t0, y0[0:3], y0[3:6], m0))
    L += arc_lines(S, leg1['ts'], leg1['Ts'])
    rA, vA = kep2cart(*cat[aid], t1)
    m1 = leg1['y_end'][6]
    L.append(ev_line(S, aid, t1, rA, vA, m1))
    L.append(ev_line(S, aid, t1, rA, vA, m1 - 40.0))
    rA2, vA2 = kep2cart(*cat[aid], t2)
    L.append(ev_line(S, aid, t2, rA2, vA2, m1 - 40.0))
    L.append(ev_line(S, aid, t2, rA2, vA2, m1 - 40.0 + collected))
    L += arc_lines(S, leg2['ts'], leg2['Ts'])
    y3 = leg2['y_end']
    rE, _vE = earth(t3)
    m3 = y3[6]
    L.append(ev_line(S, -3, t3, rE, y3[3:6], m3))
    L.append(ev_line(S, -3, t3, rE, y3[3:6], m3 - collected))
    return L


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--catalogue', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--ids', default='13270,58514,197,9238,46609',
                    help='candidate asteroid IDs in the catalogue given (tried in order)')
    ap.add_argument('--ships', type=int, default=1,
                    help='number of ships (one asteroid each, first candidates that work)')
    ap.add_argument('--m0', type=float, default=700.0)
    ap.add_argument('-v', action='store_true')
    a = ap.parse_args()
    cat = load_catalogue(a.catalogue)
    todo = [int(x) for x in a.ids.split(',')]
    L = []
    got = []
    while todo and len(got) < a.ships:
        res = build(cat, todo, a.m0, verbose=a.v)
        if res is None:
            break
        todo = todo[todo.index(res[0]) + 1:]
        got.append(res[0])
        L += ship_lines(len(got), cat, res, a.m0)
    if len(got) < a.ships:
        sys.exit(f'only {len(got)} of {a.ships} ships found')
    with open(a.out, 'w') as fh:
        fh.write('\n'.join(L))
    print(f'wrote {a.out}: asteroids {got}, {len(L)} lines', file=sys.stderr)


if __name__ == '__main__':
    main()
