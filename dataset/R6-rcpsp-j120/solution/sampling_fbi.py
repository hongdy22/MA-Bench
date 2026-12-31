#!/usr/bin/env python3
"""Oracle for R6: textbook priority-rule sampling with forward-backward improvement.

For every instance: serial schedule generation scheme (SGS) driven by the latest-finish-time
(LFT) priority rule, plus SAMPLES regret-biased random samples of the same rule (Kolisch &
Drexl style), each improved by forward-backward improvement (Tormos & Lova; Valls et al.).
The best schedule found is written to OUT/<name>.txt. Seeds are fixed, the number of samples
is fixed, so the output is the same on every machine; only the running time varies.

usage: sampling_fbi.py DATA_DIR OUT_DIR [SAMPLES]
"""
import os
import random
import sys
from multiprocessing import Pool

SAMPLES = 300


def parse(fn):
    L = open(fn).read().splitlines()
    i = [k for k, l in enumerate(L) if l.startswith('PRECEDENCE RELATIONS')][0] + 2
    succ = []
    while not L[i].startswith('*'):
        p = list(map(int, L[i].split()))
        succ.append([s - 1 for s in p[3:]])
        i += 1
    i = [k for k, l in enumerate(L) if l.startswith('REQUESTS/DURATIONS')][0] + 3
    dur, req = [], []
    while not L[i].startswith('*'):
        p = list(map(int, L[i].split()))
        dur.append(p[2])
        req.append(p[3:])
        i += 1
    i = [k for k, l in enumerate(L) if l.startswith('RESOURCEAVAILABILITIES')][0] + 2
    cap = list(map(int, L[i].split()))
    return succ, dur, req, cap


class Inst:
    def __init__(self, fn):
        self.succ, self.dur, self.req, self.cap = parse(fn)
        n = self.n = len(self.dur)
        self.pred = [[] for _ in range(n)]
        for j in range(n):
            for s in self.succ[j]:
                self.pred[s].append(j)
        self.H = sum(self.dur) + 1
        # latest finish times with precedence only (backward pass from the critical path)
        es = [0] * n
        for j in range(n):
            for s in self.succ[j]:
                es[s] = max(es[s], es[j] + self.dur[j])
        T = max(es[j] + self.dur[j] for j in range(n))
        lf = [T] * n
        for j in reversed(range(n)):
            for s in self.succ[j]:
                lf[j] = min(lf[j], lf[s] - self.dur[s])
        self.lft = lf

    def sgs(self, order, forward=True):
        """Serial SGS over an activity list; backward mode schedules the mirrored project."""
        n, dur, req, cap = self.n, self.dur, self.req, self.cap
        before = self.pred if forward else self.succ
        H = self.H
        avail = [[c] * (H + 1) for c in cap]
        st = [0] * n
        for j in order:
            t = 0
            for p in before[j]:
                f = st[p] + dur[p]
                if f > t:
                    t = f
            d = dur[j]
            if d:
                rj = req[j]
                ks = [k for k in range(len(cap)) if rj[k]]
                while True:
                    clash = -1
                    for k in ks:
                        a, need = avail[k], rj[k]
                        for tt in range(t + d - 1, t - 1, -1):
                            if a[tt] < need:
                                clash = tt
                                break
                        if clash >= 0:
                            break
                    if clash < 0:
                        break
                    t = clash + 1
                for k in ks:
                    a, need = avail[k], rj[k]
                    for tt in range(t, t + d):
                        a[tt] -= need
            st[j] = t
        return st

    def makespan(self, st):
        return max(st[j] + self.dur[j] for j in range(self.n))

    def biased_list(self, rng, greedy):
        """Activity list by LFT priority; regret-biased random choice unless greedy."""
        n = self.n
        indeg = [len(self.pred[j]) for j in range(n)]
        elig = [j for j in range(n) if indeg[j] == 0]
        out = []
        while elig:
            if greedy or len(elig) == 1:
                j = min(elig, key=lambda x: (self.lft[x], x))
            else:
                worst = max(self.lft[x] for x in elig)
                w = [(worst - self.lft[x] + 1) ** 2 for x in elig]
                j = rng.choices(elig, weights=w)[0]
            elig.remove(j)
            out.append(j)
            for s in self.succ[j]:
                indeg[s] -= 1
                if indeg[s] == 0:
                    elig.append(s)
        return out

    def fbi(self, st):
        """Forward-backward improvement until no gain."""
        dur, n = self.dur, self.n
        best = st
        bm = self.makespan(st)
        while True:
            fin = [st[j] + dur[j] for j in range(n)]
            back = sorted(range(n), key=lambda j: (-fin[j], -j))
            sb = self.sgs(back, forward=False)
            fb = [sb[j] + dur[j] for j in range(n)]
            fwd = sorted(range(n), key=lambda j: (-fb[j], j))
            st = self.sgs(fwd, forward=True)
            m = self.makespan(st)
            if m < bm:
                best, bm = st, m
            else:
                return best, bm


def solve(args):
    name, data, out, samples = args
    inst = Inst(os.path.join(data, name + '.sm'))
    rng = random.Random(f'r35-oracle-{name}')
    best, bm = None, None
    for s in range(samples + 1):
        order = inst.biased_list(rng, greedy=(s == 0))
        st, m = inst.fbi(inst.sgs(order))
        if bm is None or m < bm:
            best, bm = st, m
    with open(os.path.join(out, name + '.txt'), 'w') as fh:
        fh.write('\n'.join(map(str, best)) + '\n')
    return name, bm


def main():
    data, out = sys.argv[1], sys.argv[2]
    samples = int(sys.argv[3]) if len(sys.argv) > 3 else SAMPLES
    os.makedirs(out, exist_ok=True)
    names = open(os.path.join(data, 'instances.txt')).read().split()
    with Pool(min(16, os.cpu_count() or 1)) as pool:
        res = pool.map(solve, [(nm, data, out, samples) for nm in names], chunksize=1)
    print(f'{len(res)} instances, total makespan {sum(m for _, m in res)}')


if __name__ == '__main__':
    main()
