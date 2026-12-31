#!/usr/bin/env python3
"""Oracle for R1: Clarke-Wright parallel savings, then 2-opt inside every route.

    python3 savings.py INSTANCE.vrp OUT.sol

A textbook construction (Clarke & Wright 1964), written from scratch here and run on
the shipped instance inside the agent container; nothing is taken from any published
solution. Standard library only, deterministic, about 20 s for 2,167 customers.
"""
import math
import sys


def read_vrp(path):
    head, xy, q, sec = {}, {}, {}, None
    for line in open(path):
        s = line.strip()
        if not s:
            continue
        if s in ('NODE_COORD_SECTION', 'DEMAND_SECTION', 'DEPOT_SECTION'):
            sec = s
            continue
        if s == 'EOF':
            break
        if sec is None:
            k, v = s.split(':', 1)
            head[k.strip()] = v.strip()
        elif sec == 'NODE_COORD_SECTION':
            i, x, y = s.split()
            xy[int(i)] = (int(x), int(y))
        elif sec == 'DEMAND_SECTION':
            i, d = s.split()
            q[int(i)] = int(d)
    return xy, q, int(head['CAPACITY'])


def main(inst, out):
    xy, q, cap = read_vrp(inst)
    depot = 1

    def d(a, b):
        return int(math.floor(math.hypot(xy[a][0] - xy[b][0], xy[a][1] - xy[b][1]) + 0.5))

    cust = sorted(i for i in xy if i != depot)
    d0 = {i: d(depot, i) for i in cust}
    sav = []
    for a, i in enumerate(cust):
        for j in cust[a + 1:]:
            s = d0[i] + d0[j] - d(i, j)
            if s > 0:
                sav.append((-s, i, j))
    sav.sort()
    route_of = {i: [i] for i in cust}
    load = {id(r): q[r[0]] for r in route_of.values()}
    for _, i, j in sav:
        ri, rj = route_of[i], route_of[j]
        if ri is rj or load[id(ri)] + load[id(rj)] > cap:
            continue
        if ri[0] == i:
            ri.reverse()
        elif ri[-1] != i:
            continue
        if rj[-1] == j:
            rj.reverse()
        elif rj[0] != j:
            continue
        new = ri + rj
        load[id(new)] = load[id(ri)] + load[id(rj)]
        for k in new:
            route_of[k] = new
    routes, seen = [], set()
    for i in cust:
        r = route_of[i]
        if id(r) not in seen:
            seen.add(id(r))
            routes.append(r)

    def two_opt(r):
        p = [depot] + r + [depot]
        improved = True
        while improved:
            improved = False
            for a in range(1, len(p) - 2):
                for b in range(a + 1, len(p) - 1):
                    if d(p[a - 1], p[b]) + d(p[a], p[b + 1]) < d(p[a - 1], p[a]) + d(p[b], p[b + 1]):
                        p[a:b + 1] = p[a:b + 1][::-1]
                        improved = True
        return p[1:-1]

    routes = [two_opt(r) for r in routes]
    total = sum(d(a, b) for r in routes for a, b in zip([depot] + r, r + [depot]))
    with open(out, 'w') as fh:
        for k, r in enumerate(routes, 1):
            # CVRPLIB numbering: customer c is node c+1
            fh.write(f"Route #{k}: {' '.join(str(i - 1) for i in r)}\n")
        fh.write(f'Cost {total}\n')
    print(f'{len(routes)} routes, cost {total}')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
