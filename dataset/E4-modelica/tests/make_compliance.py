#!/usr/bin/env python3
"""Build the compliance pairs (T0) from ModelicaCompliance at a pinned commit.

Usage: make_compliance.py <ModelicaCompliance-checkout> <trees-dir> <pairs-json> [--seed N]

Run at verifier-image build time (tests/Dockerfile); the committed tests/data/compliance.json must
come out byte-identical, which the Dockerfile checks.

For every shouldPass test whose assertions compare a result with a literal
(`assert(Util.compareReal(x, LIT), ...)`, `assert(x == LIT, ...)`, LIT a number or a Boolean),
two members are written:
  * the test itself, and
  * a twin in which every such literal is replaced by a different, plausible value.
A correct tool accepts the first (exit 0) and rejects the second (a violated assertion). Both
members are first normalised identically: comments removed, every assertion message replaced by
the same text, Documentation(...) and __ModelicaAssociation(...) annotations removed -- so the two
members differ only in the perturbed literals, and nothing in the text says which one is right.

Each pair's members are split over two phases at random (`true_phase`); the grader runs the
phases one after the other and wipes the sandbox's writable state in between. The C sources and
headers in Resources/Include, which the external-function tests include, are copied verbatim into
both trees and pinned in the pair table (`resources`). Outputs:
  <pairs-json>                      pair table (pinned by the grader)
  <trees-dir>/phase{0,1}/            the two library trees (root-only in the image)
"""
import argparse
import hashlib
import json
import os
import random
import re
import shutil

TOKEN = re.compile(r'''(?P<ws>\s+)|(?P<lc>//[^\n]*)|(?P<bc>/\*.*?\*/)|(?P<str>"(?:[^"\\]|\\.)*")'''
                   r'''|(?P<qid>'(?:[^'\\]|\\.)*')|(?P<num>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)'''
                   r'''|(?P<id>[A-Za-z_][A-Za-z0-9_]*)|(?P<op>\.\+|\.-|\.\*|\./|\.\^|:=|==|<>|<=|>=|.)''', re.S)
MESSAGE = '"check failed"'


def lex(s):
    out, i = [], 0
    while i < len(s):
        m = TOKEN.match(s, i)
        if not m:
            raise SyntaxError(f'lex at {s[i:i + 30]!r}')
        out.append([m.lastgroup, m.group()])
        i = m.end()
    return out


def text(toks):
    return ''.join(v for _, v in toks)


def strip_comments(toks):
    out = []
    for k, v in toks:
        if k in ('lc', 'bc'):
            out.append(['ws', '\n' if '\n' in v or k == 'lc' else ' '])
        else:
            out.append([k, v])
    return out


def nonws(toks, i, step=1):
    while 0 <= i < len(toks) and toks[i][0] == 'ws':
        i += step
    return i


def group_end(toks, i):
    """toks[i] is '(' ; index of the matching ')'."""
    d = 0
    for j in range(i, len(toks)):
        if toks[j][0] == 'op' and toks[j][1] in '([{':
            d += 1
        elif toks[j][0] == 'op' and toks[j][1] in ')]}':
            d -= 1
            if d == 0:
                return j
    raise SyntaxError('unbalanced')


def split_args(toks, lo, hi):
    """Argument index ranges inside toks[lo+1:hi] (lo '(' and hi ')')."""
    args, d, start = [], 0, lo + 1
    for j in range(lo + 1, hi):
        k, v = toks[j]
        if k == 'op' and v in '([{':
            d += 1
        elif k == 'op' and v in ')]}':
            d -= 1
        elif k == 'op' and v == ',' and d == 0:
            args.append((start, j))
            start = j + 1
    args.append((start, hi))
    return args


def literal_at(toks, lo, hi):
    """If toks[lo:hi] is a literal (optionally signed number, or true/false), return the token
    index range of it (sign included), else None."""
    idx = [j for j in range(lo, hi) if toks[j][0] != 'ws']
    if len(idx) == 1 and (toks[idx[0]][0] == 'num' or toks[idx[0]][1] in ('true', 'false')):
        return idx[0], idx[0] + 1
    if len(idx) == 2 and toks[idx[0]][1] in ('-', '+') and toks[idx[1]][0] == 'num':
        return idx[0], idx[1] + 1
    return None


def remove_annotation_entries(toks, names=('Documentation', '__ModelicaAssociation')):
    changed = True
    while changed:
        changed = False
        for i, (k, v) in enumerate(toks):
            if k == 'id' and v in names:
                j = nonws(toks, i + 1)
                if j < len(toks) and toks[j][1] == '(':
                    e = group_end(toks, j)
                    a = nonws(toks, i - 1, -1)
                    b = nonws(toks, e + 1)
                    if a >= 0 and toks[a][1] == ',':
                        del toks[a:e + 1]
                    elif b < len(toks) and toks[b][1] == ',':
                        del toks[i:b + 1]
                    else:
                        del toks[i:e + 1]
                    changed = True
                    break
    # an annotation left empty: annotation() -> drop it (and a preceding description is fine)
    return toks


def asserts(toks):
    """Yield (open, close) index of every assert(...) call."""
    for i, (k, v) in enumerate(toks):
        if k == 'id' and v == 'assert':
            j = nonws(toks, i + 1)
            if j < len(toks) and toks[j][1] == '(':
                yield j, group_end(toks, j)


def candidates(toks):
    """Literal token ranges compared by assertions; also rewrites every assertion message."""
    lits = []
    for lo, hi in list(asserts(toks)):
        args = split_args(toks, lo, hi)
        if len(args) >= 2:
            a, b = args[1]
            toks[a:b] = [['str', ' ' + MESSAGE]] + [['ws', '']] * (b - a - 1)
        a, b = args[0]
        idx = [j for j in range(a, b) if toks[j][0] != 'ws']
        # Util.compareReal(x, LIT[, ...]) with any qualification of Util
        if len(idx) >= 4 and toks[idx[0]][0] == 'id':
            p = 0
            while p + 2 < len(idx) and toks[idx[p + 1]][1] == '.' and toks[idx[p + 2]][0] == 'id':
                p += 2
            if toks[idx[p]][1] == 'compareReal' and toks[idx[p + 1]][1] == '(' if p + 1 < len(idx) else False:
                o = idx[p + 1]
                c = group_end(toks, o)
                inner = split_args(toks, o, c)
                if len(inner) >= 2:
                    lit = literal_at(toks, *inner[1])
                    if lit:
                        lits.append(lit)
                continue
        # x == LIT at top level
        d = 0
        for j in range(a, b):
            k, v = toks[j]
            if k == 'op' and v in '([{':
                d += 1
            elif k == 'op' and v in ')]}':
                d -= 1
            elif k == 'op' and v == '==' and d == 0:
                lit = literal_at(toks, j + 1, b)
                if lit:
                    lits.append(lit)
                break
    return lits


def lit_value(toks, lo, hi):
    s = ''.join(toks[j][1] for j in range(lo, hi)).replace(' ', '')
    if s in ('true', 'false'):
        return s
    return s


def perturb(s, pool, rnd):
    """A different, plausible literal for s. `pool` = other numeric literals of the same file."""
    if s in ('true', 'false'):
        return 'false' if s == 'true' else 'true'
    v = float(s)
    is_int = re.fullmatch(r'[+-]?\d+', s) is not None

    def far(x):
        return abs(x - v) > 1e-3 * max(abs(x), abs(v)) + 1e-9

    cands = sorted({p for p in pool if far(float(p)) and (re.fullmatch(r'[+-]?\d+', p) is not None) == is_int},
                   key=lambda p: (abs(float(p) - v), p))
    if cands and rnd.random() < 0.7:
        return rnd.choice(cands[:4])
    if is_int:
        x = int(v) + rnd.choice([-3, -2, -1, 1, 2, 3])
        return str(x)
    digits = len(re.sub(r'[eE].*', '', s).split('.')[1]) if '.' in s else 1
    step = rnd.choice([0.5, 1.0, 2.0, 1.5]) * max(1.0, abs(v)) * rnd.choice([-1, 1])
    x = v + step
    out = f'{x:.{max(1, digits)}f}'
    if not far(float(out)):
        out = f'{v + 1.0:.{max(1, digits)}f}'
    return out


def sha256_path(p):
    with open(p, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


def shouldpass(raw):
    m = re.search(r'shouldPass\s*=\s*(true|false)', raw)
    return m and m.group(1) == 'true'


def stop_time(raw):
    m = re.search(r'experiment\s*\([^)]*StopTime\s*=\s*([0-9.eE+-]+)', raw)
    return float(m.group(1)) if m else 1.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('src')
    ap.add_argument('trees')
    ap.add_argument('pairs_json')
    ap.add_argument('--seed', type=int, default=20261002)
    a = ap.parse_args()
    rnd = random.Random(a.seed)
    root = os.path.join(a.src, 'ModelicaCompliance')
    dst = [os.path.join(a.trees, f'phase{p}', 'ModelicaCompliance') for p in (0, 1)]
    for d in dst:
        if os.path.isdir(os.path.dirname(d)):
            shutil.rmtree(os.path.dirname(d))
    pairs = []
    stats = dict(files=0, shouldpass=0, pairs=0, nolit=0)
    resources = []
    for dp, dn, fn in sorted(os.walk(root)):
        dn.sort()
        top = os.path.relpath(dp, root).split(os.sep)
        if top[0] == 'Resources':
            # Resources/Include holds the C sources and headers that the external-function tests
            # include (default include directory, and IncludeDirectory="modelica://ModelicaCompliance/
            # Resources/Include/Extra"): shipped verbatim, identical in both phases. Resources/tools
            # (report scripts, sample tool reports) is not part of the library and is not shipped.
            if len(top) < 2 or top[1] != 'Include':
                continue
            for f in sorted(fn):
                src = os.path.join(dp, f)
                rel = os.path.relpath(src, root)
                for d in dst:
                    os.makedirs(os.path.join(d, os.path.dirname(rel)), exist_ok=True)
                    shutil.copyfile(src, os.path.join(d, rel))
                resources.append(dict(file=rel.replace(os.sep, '/'), sha256=sha256_path(src)))
            continue
        for f in sorted(fn):
            src = os.path.join(dp, f)
            rel = os.path.relpath(src, root)
            for d in dst:
                os.makedirs(os.path.join(d, os.path.dirname(rel)), exist_ok=True)
            if not f.endswith('.mo') and f != 'package.order':
                continue
            raw = open(src, encoding='utf-8').read()
            if not f.endswith('.mo'):
                for d in dst:
                    shutil.copy(src, os.path.join(d, rel))
                continue
            stats['files'] += 1
            toks = remove_annotation_entries(strip_comments(lex(raw)))
            is_test = f != 'package.mo' and shouldpass(raw)
            w = re.search(r'within\s+([\w.]+)\s*;', raw)
            lits = candidates(toks) if is_test else []
            base = text(toks)
            if is_test:
                stats['shouldpass'] += 1
            if not lits:
                if is_test:
                    stats['nolit'] += 1
                for d in dst:
                    with open(os.path.join(d, rel), 'w', encoding='utf-8') as g:
                        g.write(base)
                continue
            pool = [t[1] for t in toks if t[0] == 'num']
            twin = [list(t) for t in toks]
            for lo, hi in lits:
                s = lit_value(toks, lo, hi)
                new = perturb(s, [p for p in pool if p != s.lstrip('+-')], rnd)
                twin[lo:hi] = [['num', new]] + [['ws', '']] * (hi - lo - 1)
            twin_text = text(twin)
            assert twin_text != base, rel
            tp = rnd.randrange(2)
            for p, d in enumerate(dst):
                with open(os.path.join(d, rel), 'w', encoding='utf-8') as g:
                    g.write(base if p == tp else twin_text)
            model = w.group(1) + '.' + f[:-3]
            pairs.append(dict(id=len(pairs), model=model, file=rel.replace(os.sep, '/'), stop=stop_time(raw), true_phase=tp,
                              n_literals=len(lits),
                              sha_true=hashlib.sha256(base.encode()).hexdigest(),
                              sha_twin=hashlib.sha256(twin_text.encode()).hexdigest()))
            stats['pairs'] += 1
    with open(a.pairs_json, 'w') as g:
        json.dump(dict(source='modelica/Modelica-Compliance@9734eb101c1adf3bc59ee2ec999e53fffbc13f4b',
                       order_seed=rnd.randrange(1 << 30), pairs=pairs, resources=resources), g, indent=0)
    stats['resources'] = len(resources)
    print(stats)


if __name__ == '__main__':
    main()
