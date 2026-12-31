#!/usr/bin/env python3
"""Self-check for a CVRP solution file.

    python3 /app/cvrp/check.py [SOLUTION] [--instance PATH]
    (defaults: /app/submission.sol and /app/cvrp/instance.vrp)

1. Reads the file (regular file, ASCII, at most 1 MiB).
2. Parses every line strictly: "Route #k: c1 c2 ..." with k = 1, 2, 3, ... in order,
   customers numbered 1..n-1 (customer c is node c+1 of the instance), optionally one
   final "Cost <integer>" line.
3. Checks feasibility: every customer exactly once, no empty route, every route load at
   most the capacity.
4. Computes the exact cost (sum of edge lengths, each rounded to the nearest integer)
   and, if a Cost line is present, checks that it equals the computed cost.

Prints ACCEPTED with the number of routes and the cost, or REJECTED with the reason.
Exit code 0 if accepted, 1 if rejected.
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
DEFAULT_INSTANCE = os.path.join(HERE, 'instance.vrp')
MAX_BYTES = 1024 * 1024
MAX_COST_DIGITS = 12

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


def main(argv=None):
    ap = argparse.ArgumentParser(description='CVRP solution self-check')
    ap.add_argument('solution', nargs='?', default='/app/submission.sol')
    ap.add_argument('--instance')
    a = ap.parse_args(argv)
    try:
        routes, res = check(a.solution, a.instance)
    except Reject as exc:
        print('REJECTED:', exc)
        return 1
    print(f"ACCEPTED: {res['n_routes']} routes, cost {res['cost']}, "
          f"max route load {res['max_load']} / {res['capacity']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
