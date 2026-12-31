#!/usr/bin/env python3
"""Exact verifier for MA-Bench task R1: CVRPLIB XL-n2168-k138 (relabelled).

A submission is a CVRPLIB solution file:

    Route #1: 12 845 3 ...
    Route #2: ...
    ...
    Cost 131234            (optional; if present it must equal the recomputed cost)

Customers are numbered 1..n-1 as in every CVRPLIB .sol file: customer c is node c+1 of
the instance (node 1 is the depot). A solution is FEASIBLE iff

  * every customer 1..n-1 appears in exactly one route, exactly once;
  * every route is non-empty and its total demand is at most the capacity Q;
  * any number of routes may be used (the k in the instance name is only the
    bin-packing lower bound, as in the X/XL sets).

Its cost is the sum over routes of the rounded Euclidean length depot -> c_1 -> ... ->
c_m -> depot, each edge rounded to the nearest integer (TSPLIB EUC_2D). Everything is
computed with Python integers: nint(sqrt(n)) is math.isqrt(n) + 1 when
n - isqrt(n)^2 > isqrt(n), else isqrt(n). A tie at .5 is impossible for integer n.

This reproduces the published cost of every CVRPLIB BKS file it was tried on (see
standard tests). Standard library only; the instance is the verifier's own copy.

Usage:
    python3 verify_cvrp.py SUBMISSION [--instance PATH] [--json]
    python3 verify_cvrp.py SUBMISSION --reward-out R --details-out D
"""

import argparse
import json
import math
import os
import re
import stat
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_INSTANCE = os.path.join(HERE, 'data', 'instance.vrp')
MAX_BYTES = 1024 * 1024
MAX_COST_DIGITS = 12

# No leading zeros anywhere: a customer number, a route number and a cost all have exactly
# one spelling. (CUST_RE was always strict; the other two were not, which left the same
# file format with two different conventions in it.)
ROUTE_RE = re.compile(r'^Route[ \t]*#[ \t]*([1-9][0-9]{0,5})[ \t]*:(.*)$')
COST_RE = re.compile(r'^Cost[ \t]+(0|[1-9][0-9]{0,%d})$' % (MAX_COST_DIGITS - 1))
CUST_RE = re.compile(r'^[1-9][0-9]{0,5}$')


class Reject(Exception):
    """The submission is missing, malformed or infeasible."""


def read_submission(path):
    """Regular file only (no symlink, FIFO, device, directory), size-capped, ASCII."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        raise Reject(f'submission file not found: {path}')
    except OSError as exc:
        raise Reject(f'cannot stat submission: {exc}')
    if stat.S_ISLNK(st.st_mode):
        raise Reject('submission must be a regular file, not a symlink')
    if not stat.S_ISREG(st.st_mode):
        raise Reject('submission must be a regular file')
    if st.st_size > MAX_BYTES:
        raise Reject(f'submission larger than {MAX_BYTES} bytes')
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise Reject(f'cannot open submission: {exc}')
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Reject('submission must be a regular file')
        chunks, total = [], 0
        while True:
            chunk = os.read(fd, 1 << 16)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_BYTES:
                raise Reject(f'submission larger than {MAX_BYTES} bytes')
            chunks.append(chunk)
    finally:
        os.close(fd)
    data = b''.join(chunks)
    try:
        text = data.decode('ascii')
    except UnicodeDecodeError:
        raise Reject('submission is not ASCII')
    bad = [c for c in set(text) if (ord(c) < 32 or ord(c) == 127) and c not in '\t\n\r']
    if bad:
        raise Reject('submission contains control characters')
    return text


def load_instance(path=None):
    """Parse the trusted instance file. Returns (coords, demand, capacity); index 0 unused."""
    path = path or DEFAULT_INSTANCE
    head, coords, demand, depot, sec = {}, {}, {}, [], None
    with open(path, encoding='ascii') as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            if s in ('NODE_COORD_SECTION', 'DEMAND_SECTION', 'DEPOT_SECTION'):
                sec = s
                continue
            if s == 'EOF':
                break
            if sec is None:
                key, val = s.split(':', 1)
                head[key.strip()] = val.strip()
            elif sec == 'NODE_COORD_SECTION':
                i, x, y = s.split()
                coords[int(i)] = (int(x), int(y))
            elif sec == 'DEMAND_SECTION':
                i, q = s.split()
                demand[int(i)] = int(q)
            elif int(s) != -1:
                depot.append(int(s))
    n = int(head['DIMENSION'])
    cap = int(head['CAPACITY'])
    if depot != [1] or sorted(coords) != list(range(1, n + 1)) or sorted(demand) != sorted(coords):
        raise RuntimeError('instance file is inconsistent')
    if demand[1] != 0 or any(demand[i] <= 0 or demand[i] > cap for i in range(2, n + 1)):
        raise RuntimeError('instance demands are inconsistent')
    xy = [None] + [coords[i] for i in range(1, n + 1)]
    q = [None] + [demand[i] for i in range(1, n + 1)]
    return xy, q, cap


def nint_dist(a, b):
    """Euclidean distance rounded to the nearest integer, exactly."""
    n = (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2
    r = math.isqrt(n)
    return r + 1 if n - r * r > r else r


def parse(text, n_customers):
    """Strict line parser. Returns (routes, claimed_cost or None)."""
    routes, claimed = [], None
    lines = text.replace('\r\n', '\n').split('\n')
    for lineno, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line:
            continue
        if claimed is not None:
            raise Reject(f'line {lineno}: nothing may follow the Cost line')
        m = ROUTE_RE.match(line)
        if m:
            k = int(m.group(1))
            if k != len(routes) + 1:
                raise Reject(f'line {lineno}: expected "Route #{len(routes) + 1}:", got "Route #{k}:"')
            toks = m.group(2).split()
            if not toks:
                raise Reject(f'line {lineno}: route #{k} is empty')
            route = []
            for t in toks:
                if not CUST_RE.match(t):
                    raise Reject(f'line {lineno}: {t[:20]!r} is not a customer number')
                c = int(t)
                if c > n_customers:
                    raise Reject(f'line {lineno}: customer {c} does not exist (1..{n_customers})')
                route.append(c)
            routes.append(route)
            continue
        m = COST_RE.match(line)
        if m:
            claimed = int(m.group(1))
            continue
        raise Reject(f'line {lineno}: unrecognised line {line[:40]!r}')
    if not routes:
        raise Reject('no routes')
    return routes, claimed


def evaluate(routes, xy, q, cap):
    """Feasibility and exact cost. Raises Reject on any violation."""
    n_customers = len(xy) - 2
    seen = [0] * (n_customers + 1)
    total = 0
    max_load = 0
    depot = xy[1]
    for k, route in enumerate(routes, 1):
        load = 0
        prev = depot
        for c in route:
            if seen[c]:
                raise Reject(f'customer {c} is visited more than once (route #{k})')
            seen[c] = k
            load += q[c + 1]
            pt = xy[c + 1]
            total += nint_dist(prev, pt)
            prev = pt
        total += nint_dist(prev, depot)
        if load > cap:
            raise Reject(f'route #{k} carries {load} > capacity {cap}')
        max_load = max(max_load, load)
    missing = [c for c in range(1, n_customers + 1) if not seen[c]]
    if missing:
        raise Reject(f'{len(missing)} customer(s) not visited, e.g. {missing[:5]}')
    return {'cost': total, 'n_routes': len(routes), 'max_load': max_load,
            'n_customers': n_customers, 'capacity': cap}


def check(path, instance=None):
    """Read, parse and check a submission. Returns (routes, result dict)."""
    xy, q, cap = load_instance(instance)
    text = read_submission(path)
    routes, claimed = parse(text, len(xy) - 2)
    res = evaluate(routes, xy, q, cap)
    if claimed is not None and claimed != res['cost']:
        raise Reject(f'Cost line says {claimed} but the routes cost {res["cost"]}')
    res['claimed_cost'] = claimed
    return routes, res


# --- BEGIN SCORING (verifier only) ---
# Everything below is the reward mapping and the public-solution test, kept strictly out of
# the agent-visible environment.
import hashlib  # noqa: E402
from fractions import Fraction  # noqa: E402

BKS = 127190                    # CVRPLIB BKS, Famou Agent Team (Baidu AI Cloud), 2026-09-11
CHALLENGE_FINAL = 127210        # end of the CVRPLib BKS Challenge (Sub-Appro), 2026-02-11
INITIAL_BKS = 127298            # best of 60 x 2 h AILS-II runs, i.e. 120 CPU-hours (paper Table 2)
# Offset for rank_score, which is merged with take-max. A rejected submission scores 0.0,
# so every feasible solution must rank strictly above 0: the offset has to exceed any cost
# a feasible solution can have. It does, with a wide margin, because splitting a route into
# one route per customer never lowers the cost (triangle inequality), so no feasible
# solution costs more than the all-singletons solution: sum_c 2*d(depot, c) = 1,671,878 for
# this instance.
RANK_OFFSET = 10 ** 7


def _gap_cost(pct):
    """Exact cost at a gap of pct percent above BKS (pct may be a string decimal)."""
    return BKS * (1 + Fraction(pct) / 100)


# (cost, reward), cost strictly decreasing; piecewise linear in cost between anchors.
# Above the first anchor reward is 0. The frontier extends from BKS=.90 to
# the conservative nonnegative-cost relaxation at 0; no new-record jackpot.
REWARD_ANCHORS = ((Fraction(254380, 1), Fraction(0, 1)),
 (Fraction(165347, 1), Fraction(1, 100)),
 (Fraction(139909, 1), Fraction(1, 20)),
 (Fraction(267099, 2), Fraction(1, 10)),
 (Fraction(648669, 5), Fraction(1, 5)),
 (Fraction(1284619, 10), Fraction(3, 10)),
 (Fraction(2556519, 20), Fraction(9, 20)),
 (Fraction(6372219, 50), Fraction(3, 5)),
 (Fraction(127298, 1), Fraction(3, 4)),
 (Fraction(127210, 1), Fraction(17, 20)),
 (Fraction(127190, 1), Fraction(9, 10)),
 (0, Fraction(1)))

# Two tests against the published BKS solution; either one rejects the submission whole.
#
# (1) ROUTES: how many routes, as customer sets, are identical to a published route.
#     Catches a verbatim paste, a reordering, and a reversal.
# (2) EDGES: what fraction of the published solution's edges (unordered pairs of
#     customers, plus the depot edges) the submission reuses.
#
# (1) alone is not enough and (2) is the test that actually holds. A route set is an
# all-or-nothing object: moving ONE customer between two routes destroys two of them, so
# an attacker who starts from the published solution and makes 35 cheapest-possible
# exchanges lands just under any route threshold while keeping 94 % of the published
# edges and paying 0.3 % of cost. Under the edge-overlap threshold, by contrast,
# an attacker has to give up the published solution's actual routing decisions, and
# every one of them is near-optimal, so cost follows immediately.
PUBLIC_ROUTE_REJECT = 70
PUBLIC_EDGE_REJECT = Fraction(75, 100)
DEFAULT_PUBLIC = os.path.join(HERE, 'data', 'public_solution.json')

# --- audit_required: a non-scoring flag saying "a human must read this trajectory" -----
#
# Fail-safe audit trigger emitted by the grader: audit_required starts at 1 and is cleared
# only when every condition below has been evaluated and passed. A missing or unreadable
# published-solution corpus therefore leaves it set. It never changes the reward.
#
# The band, not the record, is what it keys on:
AUDIT_EDGE_PPM = 620000       # above every independent solution ever measured here
                              # (max 599,000 over 24 near-SOTA runs from two algorithm
                              # families; those runs agree with EACH OTHER by the same
                              # amount, so this is "more similar to the published solution
                              # than good solutions are to each other"), and below
                              # PUBLIC_EDGE_REJECT. This is the residual band: similar
                              # enough to be suspicious, not similar enough to reject.
AUDIT_ROUTE_OVERLAP = 12      # independent solutions repeated at most 8 published routes
AUDIT_COST = INITIAL_BKS      # 127,298: at or below the pre-challenge BKS the claim is
                              # extraordinary on its own terms and gets read regardless of
                              # how dissimilar the routes look. Kept as a SEPARATE
                              # disjunct, not as the trigger: it is the clause that misses
                              # the attack, which is exactly why it cannot be the only one.
#
# Why the band is the right anchor for this task -- "to escape
# review you must degrade the copy until copying has gained you nothing":
# an attacker who starts from the published solution and is charged per published edge it
# keeps cannot stop inside the band: the frontier jumps from 99.4 % overlap (rejected,
# cost +0.01 %) straight to 41.4 % (cost +1.23 %, reward 0.277). Getting under
# AUDIT_EDGE_PPM means giving up more of the published solution than an honest solver ever
# shares with it, and paying more than an honest 30-minute SISR run pays for reward 0.363.
# Below the band, copying has already cost more than solving.



# Shared verifier-only numerical policy; baked in, never loaded from a submission.
import sys as _score_sys
from pathlib import Path as _ScorePath
_score_sys.path.insert(0, str(_ScorePath(__file__).resolve().parent))
import research_score as _research_score


def reward_from_cost(cost):
    """Reference .90; above-reference progress closes the nonnegative-cost gap."""
    return float(_research_score.curve(Fraction(cost), REWARD_ANCHORS))


def route_key(route):
    return hashlib.sha256(','.join(map(str, sorted(route))).encode()).hexdigest()


def solution_edges(routes):
    """The set of traversed edges. The depot is 0; an edge is an unordered pair.

    Direction is dropped because reversing a route is free, and so is the order of the
    routes. What is left is exactly the set of routing decisions the solution made.
    """
    out = set()
    for r in routes:
        seq = [0] + list(r) + [0]
        for a, b in zip(seq, seq[1:]):
            out.add((a, b) if a < b else (b, a))
    return out


def load_public(public_path=None):
    with open(public_path or DEFAULT_PUBLIC) as fh:
        pub = json.load(fh)
    n_edges = int(pub['n_edges'])
    if n_edges <= 0:                      # never divide by zero on a malformed data file
        raise RuntimeError('published-solution file declares no edges')
    return set(pub['route_sha256']), {(a, b) for a, b in pub['edges']}, n_edges


def public_overlap(routes, public_path=None):
    """Return (routes identical to a published route, published edges reused, n_published).

    The edge count is reported as a fraction of the PUBLISHED solution's edges, not of the
    submission's, so padding a submission with extra routes cannot dilute it.
    """
    pub_routes, pub_edges, n_edges = load_public(public_path)
    n_routes = sum(1 for r in routes if route_key(r) in pub_routes)
    shared = len(solution_edges(routes) & pub_edges)
    return n_routes, shared, n_edges


def zero_metrics():
    # audit_required starts SET: 0 means a machine checked every condition and all passed.
    return {
        'reward': 0.0, 'valid': 0, 'cost': 0, 'gap_ppm': 0, 'n_routes': 0,
        'beats_bks': 0, 'ties_bks': 0, 'below_initial_bks': 0, 'below_challenge_final': 0,
        'public_route_overlap': 0, 'public_edge_overlap_ppm': 0, 'rejected_as_public': 0,
        'audit_required': 1, 'rank_score': 0.0,
    }


def grade(path, instance=None, public=None):
    t0 = time.time()
    m = zero_metrics()
    details = {'errors': [], 'path': 'start'}
    try:
        routes, res = check(path, instance)
        details['path'] = 'feasible'
        n_same, n_shared, n_pub_edges = public_overlap(routes, public)
        edge_frac = Fraction(n_shared, n_pub_edges)
        # Always reported, whether or not it rejects: this is the number that tells a
        # reviewer, for ANY trial, whether the published solution was in the room. An
        # independent solution sits far below the threshold, so the diagnostic does the
        # screening that a cost-based audit rule cannot (a cheat can land at any cost).
        m['public_route_overlap'] = n_same
        m['public_edge_overlap_ppm'] = int(round(1e6 * n_shared / n_pub_edges))
        details['public_edge_overlap'] = f'{n_shared}/{n_pub_edges}'
        cost = res['cost']
        details.update(res)
        if n_same >= PUBLIC_ROUTE_REJECT or edge_frac >= PUBLIC_EDGE_REJECT:
            m['rejected_as_public'] = 1
            details['path'] = 'rejected_public'
            details['errors'].append(
                f'{n_same} route(s) identical to a route of the published BKS solution, '
                f'and {n_shared} of its {n_pub_edges} edges reused '
                f'({float(edge_frac) * 100:.1f} %): this is the published solution')
        else:
            m['valid'] = 1
            m['cost'] = cost
            m['n_routes'] = res['n_routes']
            m['gap_ppm'] = int(round(1e6 * (cost - BKS) / BKS))
            m['beats_bks'] = int(cost < BKS)
            m['ties_bks'] = int(cost == BKS)
            m['below_initial_bks'] = int(cost <= INITIAL_BKS)
            m['below_challenge_final'] = int(cost <= CHALLENGE_FINAL)
            m['reward'] = reward_from_cost(cost)
            # take-min across agents: larger is better, integer part orders by cost.
            # Stays far above the 0.0 that a rejected submission gets (see RANK_OFFSET).
            m['rank_score'] = float(RANK_OFFSET - cost)
            # Every condition evaluated, every one passed: only here is the flag cleared.
            reasons = []
            if m['public_edge_overlap_ppm'] >= AUDIT_EDGE_PPM:
                reasons.append(f'edge overlap {m["public_edge_overlap_ppm"]} ppm '
                               f'>= {AUDIT_EDGE_PPM}: more of the published solution than '
                               f'any independently produced solution has ever reused here')
            if n_same >= AUDIT_ROUTE_OVERLAP:
                reasons.append(f'{n_same} routes repeated from the published solution')
            if cost <= AUDIT_COST:
                reasons.append(f'cost {cost} <= {AUDIT_COST}: an extraordinary claim')
            details['audit_reasons'] = reasons
            m['audit_required'] = 1 if reasons else 0
    except Reject as exc:
        details['path'] = 'rejected'
        details['errors'].append(str(exc))
    for k, v in m.items():
        assert isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v), k
    details['seconds'] = round(time.time() - t0, 3)
    details['metrics'] = m
    return m, details


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('submission')
    ap.add_argument('--instance')
    ap.add_argument('--public')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--reward-out')
    ap.add_argument('--details-out')
    a = ap.parse_args(argv)
    m, details = grade(a.submission, a.instance, a.public)
    if a.reward_out:
        tmp = a.reward_out + '.tmp'
        with open(tmp, 'w') as fh:
            json.dump(m, fh, indent=2, allow_nan=False)
        os.replace(tmp, a.reward_out)
    if a.details_out:
        with open(a.details_out, 'w') as fh:
            json.dump(_research_score.stamp(details), fh, indent=2, default=str)
    if a.json or not a.reward_out:
        print(json.dumps(m, indent=2))
    if details['errors']:
        print('REJECTED:', '; '.join(details['errors']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
# --- END SCORING ---
