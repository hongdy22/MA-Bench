"""No-simulation reference predictors ("anchor fakes") for the E1 grader.

Each fake maps a handful of whole-trace counts to every scored quantity with a per-family model
fitted on the public training corpus: four ridge regressions on raw counts (F0, F1, F4, F5), one
ridge regression in log space (L1), a 3-nearest-neighbour transfer of per-instruction rates in
standardised log-count space (K3), and the family's median per-instruction rate times the
instruction count (R). None of them models any microarchitectural state (no cache, no
predictor, no pipeline). The grader uses the per-quantity minimum error of the ensemble as the zero
point of its scale. Coefficients live in data/anchor_fakes.json (pinned by sha256 in grade.py)
and are produced from the public corpus with this file's `fit`.
"""
import gzip
import math
import os
import re

import numpy as np

KEYS = ['cycles', 'l1i_miss', 'l1d_miss', 'l2_miss', 'mispred', 'dram_read_row_hits', 'mem_order_violations']
BRANCHES = ('beq', 'bne', 'blt', 'bge', 'bltu', 'bgeu')
AR = re.compile(r'A=(0x[0-9a-f]+)')

ANCHORS = {
    'F0': ['n', 'ld', 'st', 'br', 'mul', 'div', 'dl', 'il'],
    'F1': ['n', 'ld', 'st', 'br', 'mul', 'div', 'alu', 'dl', 'il', 'pages', 'rows', 'taken', 'trans', 'code'],
    'F4': ['n', 'ld', 'st', 'br', 'taken', 'trans', 'mul', 'div', 'dl', 'il'],
    'F5': ['n', 'ld', 'st', 'br', 'taken', 'trans', 'dl', 'rows', 'pages'],
}
LOG_ANCHOR = ('L1', ['n', 'ld', 'st', 'br', 'mul', 'div', 'alu', 'dl', 'il', 'pages', 'rows', 'taken', 'trans', 'code'])
KNN_ANCHOR = ('K3', ['n', 'ld', 'st', 'br', 'mul', 'div', 'alu', 'dl', 'il', 'pages', 'rows', 'taken', 'trans', 'code'], 3)
LAMBDAS = [1e-8, 1e-6, 1e-4, 1e-3, 1e-2, 1e-1]


def features(sdir):
    """Whole-trace counts. Reads only trace.txt.gz and program.lst (the evaluation inputs)."""
    n = ld = st = br = mul = div = alu = 0
    dl, il, pages, rows = set(), set(), set(), set()
    taken = trans = 0
    last = {}
    prevpc = None
    with gzip.open(os.path.join(sdir, 'trace.txt.gz'), 'rt') as f:
        for ln in f:
            p = ln.split(' : ')
            pc = int(p[0], 16)
            mn = p[1].split(' ', 1)[0]
            opc = p[2].strip()
            n += 1
            il.add(pc >> 6)
            if opc == 'MemRead':
                ld += 1
            elif opc == 'MemWrite':
                st += 1
            elif opc.startswith('IntMult'):
                mul += 1
            elif opc.startswith('IntDiv'):
                div += 1
            else:
                alu += 1
            a = AR.search(ln)
            if a:
                ad = int(a.group(1), 16)
                dl.add(ad >> 6)
                pages.add(ad >> 12)
                rows.add(ad >> 13)
            if prevpc is not None and prevpc in last:
                t = pc != prevpc + 4
                taken += t
                if last[prevpc] is not None and last[prevpc] != t:
                    trans += 1
                last[prevpc] = t
            if mn in BRANCHES:
                br += 1
                last.setdefault(pc, None)
            prevpc = pc
    code = os.path.getsize(os.path.join(sdir, 'program.lst'))
    return dict(n=n, ld=ld, st=st, br=br, mul=mul, div=div, alu=alu, dl=len(dl), il=len(il),
                pages=len(pages), rows=len(rows), taken=taken, trans=trans, code=code)


def family(name):
    return name.split('_', 1)[0]


def _ridge_loo(A, y):
    sc = np.abs(A).max(0) + 1.0
    As = A / sc
    best = None
    for lam in LAMBDAS:
        M = As.T @ As + lam * np.eye(As.shape[1])
        H = As @ np.linalg.solve(M, As.T)
        r = (y - H @ y) / np.maximum(1.0 - np.diag(H), 1e-9)
        cv = float((r ** 2).mean())
        if best is None or cv < best[0]:
            best = (cv, lam)
    return np.linalg.solve(As.T @ As + best[1] * np.eye(As.shape[1]), As.T @ y) / sc


def fit(feats_by_name, expected_by_name):
    """Ridge per (anchor, family, key), lambda by leave-one-out on the training set; the kNN anchor
    stores the training table itself (public data)."""
    model = {}
    fams = sorted({family(n) for n in feats_by_name})
    for fm in fams:
        ns = sorted(n for n in feats_by_name if family(n) == fm)
        for tag, cols in ANCHORS.items():
            A = np.array([[1.0] + [float(feats_by_name[n][c]) for c in cols] for n in ns])
            for k in KEYS:
                y = np.array([float(expected_by_name[n][k]) for n in ns])
                model[f'{tag}/{fm}/{k}'] = [float(x) for x in _ridge_loo(A, y)]
        tag, cols = LOG_ANCHOR
        A = np.array([[1.0] + [math.log1p(float(feats_by_name[n][c])) for c in cols] for n in ns])
        for k in KEYS:
            y = np.array([math.log1p(float(expected_by_name[n][k])) for n in ns])
            model[f'{tag}/{fm}/{k}'] = [float(x) for x in _ridge_loo(A, y)]
        tag, cols, _ = KNN_ANCHOR
        X = np.array([[math.log1p(float(feats_by_name[n][c])) for c in cols] for n in ns])
        model[f'{tag}/{fm}/table'] = dict(
            x=X.tolist(), mu=X.mean(0).tolist(), sd=(X.std(0) + 1e-9).tolist(),
            n=[float(feats_by_name[n]['n']) for n in ns],
            y={k: [float(expected_by_name[n][k]) for n in ns] for k in KEYS})
        model[f'R/{fm}/rate'] = {k: float(np.median([float(expected_by_name[n][k]) / max(1.0, float(feats_by_name[n]['n']))
                                                    for n in ns])) for k in KEYS}
    return dict(anchors=ANCHORS, log_anchor=list(LOG_ANCHOR), knn_anchor=list(KNN_ANCHOR), keys=KEYS, model=model)


def predict(model, name, feats):
    """{anchor: {key: int}} for one scenario."""
    fm = family(name)
    out = {}
    for tag, cols in model['anchors'].items():
        x = np.array([1.0] + [float(feats[c]) for c in cols])
        out[tag] = {k: _count(float(x @ np.array(model['model'][f'{tag}/{fm}/{k}']))) for k in model['keys']}
    tag, cols = model['log_anchor']
    x = np.array([1.0] + [math.log1p(float(feats[c])) for c in cols])
    out[tag] = {k: _count(math.expm1(min(60.0, float(x @ np.array(model['model'][f'{tag}/{fm}/{k}'])))))
                for k in model['keys']}
    tag, cols, kk = model['knn_anchor']
    t = model['model'][f'{tag}/{fm}/table']
    X, mu, sd = np.array(t['x']), np.array(t['mu']), np.array(t['sd'])
    z = (np.array([math.log1p(float(feats[c])) for c in cols]) - mu) / sd
    d = np.sqrt((((X - mu) / sd - z) ** 2).sum(1))
    idx = np.argsort(d, kind='stable')[:kk]
    w = 1.0 / (d[idx] + 1e-6)
    n_tr = np.array(t['n'])[idx]
    out[tag] = {k: _count(float(feats['n']) * float(w @ (np.array(t['y'][k])[idx] / np.maximum(n_tr, 1.0))) / float(w.sum()))
                for k in model['keys']}
    rate = model['model'][f'R/{fm}/rate']
    out['R'] = {k: _count(float(feats['n']) * rate[k]) for k in model['keys']}
    return out


def _count(v):
    if not math.isfinite(v):
        return 0
    return max(0, int(round(v)))
