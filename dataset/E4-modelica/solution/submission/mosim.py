# causalisation + simulation (minimal baseline)
import sys, math, time
import numpy as np
from moinst import *
from moflat import *
import moflat


def experiment_of(cls):
    ann = cls.node.ann or []
    d = {'StartTime': 0.0, 'StopTime': 1.0, 'Interval': None, 'Tolerance': 1e-6}
    for a in ann:
        if a.kind == 'mod' and a.name == 'experiment' and a.mod:
            for b in a.mod.args:
                if b.mod and b.mod.value is not None:
                    try:
                        d[b.name] = evaluate(Flattener().flat_expr(b.mod.value, Env(cls, None), {}), None)
                    except Exception:
                        pass
    return d


def collect_vars(ir, acc, ders):
    if isinstance(ir, list):
        for x in ir:
            collect_vars(x, acc, ders)
        return
    k = ir[0]
    if k == 'v':
        acc.add(ir[1].name)
    elif k == 'der':
        ders.add(ir[1].name)
    elif k == 'c' or k == 'time' or k == 'pre' or k == 'initial':
        return
    elif k == 'call':
        for a in ir[2]:
            collect_vars(a, acc, ders)
    elif k == 'fcall':
        for a in ir[2]:
            collect_vars(a, acc, ders)
    elif k == 'sample':
        return
    else:
        for x in ir[1:]:
            if isinstance(x, (tuple, list)):
                collect_vars(x, acc, ders)


class Model:
    def __init__(s, name):
        s.name = name
        fl = s.fl = Flattener()
        s.cls = lookup_path(name)
        top = s.top = fl.instantiate(s.cls, None, '', None)
        eqs, ieqs = [], []
        flatten_inst(fl, top, eqs, ieqs)
        eqs += connection_equations(fl, top)
        # bindings of non-parameter vars
        for v in fl.flat.vars.values():
            if v.var not in ('parameter', 'constant') and v.binding is not None:
                e, env = v.binding
                R = fl.flat_expr(e, env, {})
                R = pick_ir(R, v)
                eqs.append((('v', v), R))
        s.eqs = eqs
        s.ieqs = ieqs
        s.exp = experiment_of(s.cls)

    def setup(s):
        fl = s.fl
        vars_ = fl.flat.vars
        s.params = {}
        for v in vars_.values():
            if v.var in ('parameter', 'constant'):
                try:
                    s.params[v.name] = fl.param_value(v)
                except NotParam as e:
                    raise FlatError('parameter not evaluable ' + v.name + ' ' + str(e))
        # when-assigned discrete vars
        s.disc = set()
        for c, body in fl.flat.whens:
            for item in body:
                if item[0] == 'reinit':
                    continue
                L = item[0]
                if L[0] == 'v':
                    s.disc.add(L[1].name)
        unknowns = []
        ders = set()
        eqvars = []
        for L, R in s.eqs:
            acc, dd = set(), set()
            collect_vars(L, acc, dd); collect_vars(R, acc, dd)
            ders |= dd
            eqvars.append((acc, dd))
        s.states = sorted(ders)
        # unknowns: der(state) for states, other non-param, non-disc vars
        unk = []
        for v in vars_.values():
            if v.var in ('parameter', 'constant') or v.name in s.disc:
                continue
            if v.name in ders:
                unk.append('der(' + v.name + ')')
            else:
                unk.append(v.name)
        s.unk = unk
        nE, nU = len(s.eqs), len(unk)
        if nE != nU:
            raise FlatError(f'unbalanced: {nE} equations, {nU} unknowns')
        uidx = {u: i for i, u in enumerate(unk)}
        adj = []
        for acc, dd in eqvars:
            a = []
            for n in acc:
                if n in uidx:
                    a.append(uidx[n])
            for n in dd:
                a.append(uidx['der(' + n + ')'])
            adj.append(a)
        match = matching(adj, nU)
        if match is None:
            raise FlatError('structurally singular (index reduction needed?)')
        s.blocks = blt(adj, match, nU)
        s.match = match
        s.uidx = uidx
        s.codegen()

    def codegen(s):
        # variable slots
        names = list(s.fl.flat.vars.keys())
        s.slot = {n: i for i, n in enumerate(names)}
        for st in s.states:
            s.slot['der(' + st + ')'] = len(s.slot)
        s.nslot = len(s.slot)
        lines = ['def f(V, t):']
        s.consts = []
        s.funcs = []
        for blk in s.blocks:
            if len(blk) == 1:
                ei = blk[0]
                u = s.unk[s.match[ei]]
                L, R = s.eqs[ei]
                tgt = s.slot[u]
                if L[0] == 'v' and L[1].name == u and not mentions(R, u):
                    lines.append(f'  V[{tgt}] = {s.py(R)}')
                    continue
                if R[0] == 'v' and R[1].name == u and not mentions(L, u):
                    lines.append(f'  V[{tgt}] = {s.py(L)}')
                    continue
                if u.startswith('der(') and L[0] == 'der' and 'der(' + L[1].name + ')' == u and not mentions(R, u):
                    lines.append(f'  V[{tgt}] = {s.py(R)}')
                    continue
                res = s.py(('-', L, R))
                lines.append(f'  newton1(lambda: {res}, V, {tgt})')
            else:
                tg = [s.slot[s.unk[s.match[ei]]] for ei in blk]
                res = ', '.join(s.py(('-', s.eqs[ei][0], s.eqs[ei][1])) for ei in blk)
                lines.append(f'  newtonN(lambda: ({res},), V, {tg})')
        lines.append('  return V')
        src = '\n'.join(lines)
        g = {'math': math, 'newton1': newton1, 'newtonN': newtonN, 'K': s.consts, 'F': s.funcs, 'sgn': lambda x: (x > 0) - (x < 0),
             'callf': s.callf, 'PRE': {}, 'S': s}
        exec(src, g)
        s.f = g['f']
        s.g = g
        s.src = src

    def callf(s, k, idx, *args):
        fc = s.funcs[k]
        return call_function(fc, list(args), s.fl, {})[idx]

    def py(s, ir):
        k = ir[0]
        if k == 'c':
            v = ir[1]
            if isinstance(v, (bool, int, float)):
                return repr(float(v)) if isinstance(v, float) else repr(v)
            if isinstance(v, EnumLit):
                return repr(v.i)
            s.consts.append(v)
            return f'K[{len(s.consts)-1}]'
        if k == 'v':
            n = ir[1].name
            if n in s.params:
                val = s.params[n]
                if isinstance(val, EnumLit):
                    return repr(val.i)
                if isinstance(val, (int, float, bool)):
                    return repr(val)
                s.consts.append(val)
                return f'K[{len(s.consts)-1}]'
            return f'V[{s.slot[n]}]'
        if k == 'der':
            return f"V[{s.slot['der(' + ir[1].name + ')']}]"
        if k == 'pre':
            n = ir[1].name
            if n in s.params:
                return s.py(('v', ir[1]))
            return f"S.pre.get({s.slot[n]}, V[{s.slot[n]}])"
        if k == 'time':
            return 't'
        if k == 'initial':
            return 'S.initial'
        if k == 'sample':
            return f'S.sample({s.py(ir[1])}, {s.py(ir[2])}, t)'
        if k in ('+', '-', '*', '/', '<', '<=', '>', '>='):
            return f'({s.py(ir[1])} {k} {s.py(ir[2])})'
        if k == '^':
            return f'({s.py(ir[1])} ** {s.py(ir[2])})'
        if k == '==':
            return f'({s.py(ir[1])} == {s.py(ir[2])})'
        if k == '<>':
            return f'({s.py(ir[1])} != {s.py(ir[2])})'
        if k == 'and':
            return f'({s.py(ir[1])} and {s.py(ir[2])})'
        if k == 'or':
            return f'({s.py(ir[1])} or {s.py(ir[2])})'
        if k == 'neg':
            return f'(-{s.py(ir[1])})'
        if k == 'not':
            return f'(not {s.py(ir[1])})'
        if k == 'if':
            return f'({s.py(ir[2])} if {s.py(ir[1])} else {s.py(ir[3])})'
        if k == 'call':
            fn = ir[1]
            a = [s.py(x) for x in ir[2]]
            if fn in ('sin', 'cos', 'tan', 'asin', 'acos', 'atan', 'sinh', 'cosh', 'tanh', 'exp', 'log', 'log10', 'sqrt', 'floor', 'ceil', 'atan2'):
                return f'math.{fn}({", ".join(a)})'
            if fn == 'abs':
                return f'abs({a[0]})'
            if fn == 'sign':
                return f'sgn({a[0]})'
            if fn in ('max', 'min'):
                return f'{fn}({a[0]}, {a[1]})'
            if fn in ('integer', 'Integer'):
                return f'int(math.floor({a[0]}))'
            if fn == 'mod':
                return f'(({a[0]}) - math.floor(({a[0]})/({a[1]}))*({a[1]}))'
            if fn == 'rem':
                return f'math.fmod({a[0]}, {a[1]})'
            if fn == 'div':
                return f'int(({a[0]})/({a[1]}))'
            raise FlatError('codegen call ' + fn)
        if k == 'fcall':
            s.funcs.append(ir[1])
            a = [s.py(x) for x in ir[2]]
            return f'callf({len(s.funcs)-1}, {ir[3]}, {", ".join(a)})'
        raise FlatError('codegen ' + str(k))

    def sample(s, start, interval, t):
        if t < start - 1e-12:
            return False
        k = (t - start) / interval
        return abs(k - round(k)) < 1e-9 * max(1, abs(k)) or abs(k - round(k)) * interval < 1e-10

    def simulate(s, times):
        s.setup()
        V = [0.0] * s.nslot
        vars_ = s.fl.flat.vars
        for n, v in vars_.items():
            if n in s.params:
                val = s.params[n]
                V[s.slot[n]] = val.i if isinstance(val, EnumLit) else val
                continue
            if 'start' in v.attrs:
                e, env = v.attrs['start']
                try:
                    val = evaluate(pick_ir(s.fl.flat_expr(e, env, {}), v), s.fl)
                    V[s.slot[n]] = val.i if isinstance(val, EnumLit) else val
                except Exception:
                    pass
            elif v.base == 'Boolean':
                V[s.slot[n]] = False
        # simple initial equations: state = expr
        for L, R in s.ieqs:
            if L[0] == 'v' and L[1].name in s.states:
                try:
                    V[s.slot[L[1].name]] = evaluate(R, s.fl, {})
                except Exception:
                    pass
        s.pre = {}
        s.initial = True
        st_slots = [s.slot[x] for x in s.states]
        d_slots = [s.slot['der(' + x + ')'] for x in s.states]
        s.f(V, times[0])
        s.handle_whens(V, times[0])
        s.f(V, times[0])
        s.initial = False
        out = [list(V)]
        from scipy.integrate import solve_ivp

        def rhs(t, x):
            for i, sl in enumerate(st_slots):
                V[sl] = x[i]
            s.f(V, t)
            return [V[sl] for sl in d_slots]
        tol = float(s.exp.get('Tolerance') or 1e-6)
        for i in range(1, len(times)):
            t0, t1 = times[i - 1], times[i]
            s.pre = {k: V[k] for k in range(len(V))}
            if st_slots and t1 > t0:
                x0 = [V[sl] for sl in st_slots]
                if True:
                    sol = solve_ivp(rhs, (t0, t1), x0, method='LSODA', rtol=min(tol, 1e-6), atol=1e-9)
                    if not sol.success:
                        raise FlatError('integration failed: ' + sol.message)
                    for j, sl in enumerate(st_slots):
                        V[sl] = sol.y[j, -1]
            s.f(V, t1)
            if s.handle_whens(V, t1):
                s.f(V, t1)
            out.append(list(V))
        return out

    def handle_whens(s, V, t):
        fired = False
        if not s.fl.flat.whens:
            return False
        if not hasattr(s, 'wcode'):
            s.wcode = []
            for c, body in s.fl.flat.whens:
                conds = c if isinstance(c, list) else [c]
                cc = [eval('lambda V, t: ' + s.py(x), s.g) for x in conds]
                acts = []
                for item in body:
                    if item[0] == 'reinit':
                        acts.append(('r', s.slot[item[1][1].name], eval('lambda V, t: ' + s.py(item[2]), s.g)))
                    else:
                        L, R = item
                        if L[0] == 'v':
                            acts.append(('a', s.slot[L[1].name], eval('lambda V, t: ' + s.py(R), s.g)))
                s.wcode.append((cc, acts, [False] * len(cc)))
        for cc, acts, prev in s.wcode:
            vals = [bool(f(V, t)) for f in cc]
            trig = any(v and not p for v, p in zip(vals, prev))
            prev[:] = vals
            if trig and not s.initial:
                newv = [(sl, f(V, t)) for _, sl, f in acts]
                for sl, val in newv:
                    V[sl] = val
                fired = True
        return fired


def pick_ir(R, v):
    import re
    while isinstance(R, list):
        m = re.findall(r'\[(\d+)\]', v.name)
        R = R[int(m[-1]) - 1]
    return R


def mentions(ir, name):
    acc, dd = set(), set()
    collect_vars(ir, acc, dd)
    return name in acc or (name.startswith('der(') and name[4:-1] in dd)


def matching(adj, nU):
    sys.setrecursionlimit(100000)
    mu = [-1] * nU
    me = [-1] * len(adj)

    def aug(e, seen):
        for u in adj[e]:
            if u in seen:
                continue
            seen.add(u)
            if mu[u] == -1 or aug(mu[u], seen):
                mu[u] = e
                me[e] = u
                return True
        return False
    # greedy first
    for e in range(len(adj)):
        for u in adj[e]:
            if mu[u] == -1:
                mu[u] = e; me[e] = u
                break
    for e in range(len(adj)):
        if me[e] == -1:
            if not aug(e, set()):
                return None
    return me


def blt(adj, me, nU):
    # graph over equations: e -> e' if e uses unknown matched to e'
    mu = {u: e for e, u in enumerate(me)}
    n = len(adj)
    g = [[mu[u] for u in adj[e] if mu[u] != e] for e in range(n)]
    index = [0]
    idx = [-1] * n
    low = [0] * n
    onst = [False] * n
    st = []
    comps = []
    sys.setrecursionlimit(1000000)

    def strong(v):
        idx[v] = low[v] = index[0]; index[0] += 1
        st.append(v); onst[v] = True
        for w in g[v]:
            if idx[w] == -1:
                strong(w)
                low[v] = min(low[v], low[w])
            elif onst[w]:
                low[v] = min(low[v], idx[w])
        if low[v] == idx[v]:
            comp = []
            while True:
                w = st.pop(); onst[w] = False
                comp.append(w)
                if w == v:
                    break
            comps.append(comp)
    for v in range(n):
        if idx[v] == -1:
            strong(v)
    return comps  # Tarjan yields reverse topological order = dependencies first


def newton1(res, V, k):
    x = V[k]
    if isinstance(x, bool):
        x = float(x)
    for it in range(50):
        V[k] = x
        r = res()
        if abs(r) < 1e-12:
            return
        h = 1e-7 * max(1.0, abs(x))
        V[k] = x + h
        r2 = res()
        d = (r2 - r) / h
        if d == 0:
            raise FlatError('zero derivative')
        x = x - r / d
    V[k] = x


def newtonN(res, V, ks):
    x = np.array([float(V[k]) for k in ks])
    for it in range(50):
        for i, k in enumerate(ks):
            V[k] = x[i]
        r = np.array(res(), dtype=float)
        if np.max(np.abs(r)) < 1e-10:
            return
        J = np.zeros((len(ks), len(ks)))
        for j, k in enumerate(ks):
            h = 1e-7 * max(1.0, abs(x[j]))
            V[k] = x[j] + h
            J[:, j] = (np.array(res(), dtype=float) - r) / h
            V[k] = x[j]
        try:
            dx = np.linalg.solve(J, -r)
        except np.linalg.LinAlgError:
            dx = np.linalg.lstsq(J, -r, rcond=None)[0]
        x = x + dx
    for i, k in enumerate(ks):
        V[k] = x[i]
