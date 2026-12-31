# expression / equation flattening, functions, connections
import math
from moinst import *
from moinst import _BUSY


def resolve_subs(fl, subs, env, loop, dimlen):
    out = []
    for i, sb in enumerate(subs):
        if sb[0] == 'colon':
            out.append(None)
            continue
        lp = dict(loop)
        lp['__end__'] = dimlen[i] if i < len(dimlen) else 0
        v = evaluate(fl.flat_expr(sb, env, lp), fl)
        out.append(v)
    return out


def index_obj(obj, idx):
    if not idx:
        return obj
    i = idx[0]
    if i is None:
        return [index_obj(o, idx[1:]) for o in obj]
    if isinstance(i, list):
        return [index_obj(obj[int(j) - 1], idx[1:]) for j in i]
    if isinstance(i, bool):
        raise FlatError('bool index')
    return index_obj(obj[int(i) - 1], idx[1:])


def objshape(o):
    sh = []
    while isinstance(o, list):
        sh.append(len(o))
        if not o:
            break
        o = o[0]
    return sh


def obj_to_ir(o):
    if isinstance(o, list):
        return [obj_to_ir(x) for x in o]
    if isinstance(o, Var):
        if o.var == 'constant' or (o.var == 'parameter' and False):
            pass
        return ('v', o)
    return ('inst', o)


def get_member(o, name):
    if isinstance(o, list):
        return [get_member(x, name) for x in o]
    if isinstance(o, Inst):
        if name not in o.comps:
            raise FlatError(f'no member {name} in {o.name}')
        return o.comps[name]
    raise FlatError(f'member {name} of non-instance')


def flat_ref(fl, parts, env, loop):
    name, subs = parts[0]
    if name in loop and len(parts) == 1:
        v = loop[name]
        r = amap(C, v) if isinstance(v, list) else C(v)
        if subs:
            idx = resolve_subs(fl, subs, env, loop, objshape(v))
            r = index_obj(r, idx)
        return r
    if name == 'time' and len(parts) == 1:
        return ('time',)
    inst = env.inst
    obj = None
    if inst is not None and name not in inst.comps and name in getattr(inst, 'pending', {}):
        fl.ensure(inst, name)
    if inst is not None and name in inst.comps:
        obj = inst.comps[name]
        if obj is None:
            raise FlatError('reference to disabled conditional component ' + name)
    if obj is None and inst is not None and isinstance(inst, FuncCtx):
        pass
    if obj is None:
        # static lookup: package constant or enum literal
        r = lookup_first(env.scope, name)
        if r is None:
            raise FlatError(f'name {name} not found in {env.scope.full}')
        if r[0] == 'class':
            c = r[1]
            rest = list(parts[1:])
            while rest:
                nm, sb = rest[0]
                if getattr(c, 'enum', None) is not None or (hasattr(c, 'node') and c.node.enum is not None):
                    lits = c.enum if isinstance(c, BuiltinCls) else c.node.enum
                    if nm in lits:
                        return C(EnumLit(c.full, nm, lits.index(nm) + 1))
                cc = find_member_class(c, nm)
                if cc is not None:
                    c = cc
                    rest.pop(0)
                    continue
                # enum type through short class
                ti = fl.type_info(c) if not isinstance(c, BuiltinCls) else None
                if ti and ti[0] == 'enum' and nm in ti[3]:
                    return C(EnumLit(c.full, nm, ti[3].index(nm) + 1))
                cm = find_member_comp(c, nm)
                if cm is None:
                    raise FlatError(f'{nm} not in {c.full}')
                val = const_value(fl, cm[0], cm[1])
                rest.pop(0)
                if sb:
                    val = index_obj(val, resolve_subs(fl, sb, env, loop, objshape(val)))
                for nm2, sb2 in rest:
                    val = val[nm2] if isinstance(val, dict) else (_ for _ in ()).throw(FlatError('const member'))
                    if sb2:
                        val = index_obj(val, resolve_subs(fl, sb2, env, loop, objshape(val)))
                return amap(C, val) if isinstance(val, list) else C(val)
            raise FlatError('class used as value ' + c.full)
        else:
            el, D = r[1]
            val = const_value(fl, el, D)
            if subs:
                val = index_obj(val, resolve_subs(fl, subs, env, loop, objshape(val)))
            if len(parts) > 1:
                for nm2, sb2 in parts[1:]:
                    if isinstance(val, dict):
                        val = val[nm2]
                    else:
                        raise FlatError('const member access')
            return amap(C, val) if isinstance(val, list) else C(val)
    if subs:
        obj = index_obj(obj, resolve_subs(fl, subs, env, loop, objshape(obj)))
    for nm, sb in parts[1:]:
        obj = get_member(obj, nm)
        if sb:
            obj = index_obj(obj, resolve_subs(fl, sb, env, loop, objshape(obj)))
    return obj_to_ir(obj)


class EnumLit:
    __slots__ = ('t', 'n', 'i')

    def __init__(s, t, n, i):
        s.t, s.n, s.i = t, n, i

    def __eq__(s, o):
        return isinstance(o, EnumLit) and o.i == s.i or (isinstance(o, int) and o == s.i)

    def __hash__(s):
        return s.i

    def __lt__(s, o):
        return s.i < (o.i if isinstance(o, EnumLit) else o)

    def __le__(s, o):
        return s.i <= (o.i if isinstance(o, EnumLit) else o)

    def __gt__(s, o):
        return s.i > (o.i if isinstance(o, EnumLit) else o)

    def __ge__(s, o):
        return s.i >= (o.i if isinstance(o, EnumLit) else o)

    def __int__(s):
        return s.i

    def __index__(s):
        return s.i

    def __repr__(s):
        return s.n


def const_value(fl, el, D):
    key = (id(el), id(D))
    if key in fl.pcache:
        v = fl.pcache[key]
        if v is _BUSY:
            raise FlatError('cyclic constant')
        return v
    fl.pcache[key] = _BUSY
    try:
        if el.mod is None or el.mod.value is None:
            # record constant or no binding
            tcls = lookup_class(D, el.type)
            raise FlatError(f'constant {el.name} without binding')
        val = evaluate(fl.flat_expr(el.mod.value, Env(D, None), {}), fl)
    except Exception:
        del fl.pcache[key]
        raise
    fl.pcache[key] = val
    return val


class FuncCtx(dict):
    pass


def flat_call(fl, fname, args, env, loop):
    pos, named = args[0], args[1]
    reduction = len(args) > 2
    if isinstance(fname, tuple):
        fname = '.'.join(n for n, _ in fname)
    f = lambda e: fl.flat_expr(e, env, loop)
    if reduction:
        body, idx = pos[0][1], pos[0][2]
        vals = flat_comprehension(fl, body, idx, env, loop)
        items = flatten_list(vals)
        if fname == 'sum':
            return fold('+', items)
        if fname == 'product':
            return fold('*', items) if items else C(1)
        if fname in ('max', 'min'):
            return fold_minmax(fname, items)
        raise FlatError('reduction ' + fname)
    fname = NAME_MAP.get(fname, fname)
    if fname in ('der',):
        a = f(pos[0])
        return amap(lambda x: der_of(x), a)
    if fname == 'pre':
        return amap(lambda x: ('pre', x[1]) if x[0] == 'v' else x, f(pos[0]))
    if fname == 'edge':
        return amap(lambda x: ('and', x, ('not', ('pre', x[1]))) if x[0] == 'v' else C(False), f(pos[0]))
    if fname == 'change':
        return amap(lambda x: ('<>', x, ('pre', x[1])) if x[0] == 'v' else C(False), f(pos[0]))
    if fname == 'initial':
        return ('initial',)
    if fname == 'terminal':
        return C(False)
    if fname in ('noEvent', 'smooth'):
        return f(pos[-1])
    if fname == 'homotopy':
        d = dict(named)
        return f(d['actual'] if 'actual' in d else pos[0])
    if fname == 'sample':
        return ('sample', f(pos[0]), f(pos[1]))
    if fname == 'delay':
        return f(pos[0])
    if fname == 'size':
        a = f(pos[0])
        sh = objshape(a)
        if len(pos) > 1:
            return C(sh[int(evaluate(f(pos[1]), fl)) - 1])
        return [C(x) for x in sh]
    if fname == 'ndims':
        return C(len(objshape(f(pos[0]))))
    if fname in ('sum', 'product'):
        items = flatten_list(f(pos[0]))
        return fold('+' if fname == 'sum' else '*', items) if items else C(0 if fname == 'sum' else 1)
    if fname in ('max', 'min'):
        if len(pos) == 1:
            return fold_minmax(fname, flatten_list(f(pos[0])))
        return fold_minmax(fname, [f(pos[0]), f(pos[1])])
    if fname in ('zeros', 'ones'):
        dims = [int(evaluate(f(p), fl)) for p in pos]
        return make_filled(C(0 if fname == 'zeros' else 1), dims)
    if fname == 'fill':
        dims = [int(evaluate(f(p), fl)) for p in pos[1:]]
        return make_filled(f(pos[0]), dims)
    if fname == 'identity':
        n = int(evaluate(f(pos[0]), fl))
        return [[C(1 if i == j else 0) for j in range(n)] for i in range(n)]
    if fname == 'diagonal':
        v = f(pos[0])
        return [[v[i] if i == j else C(0) for j in range(len(v))] for i in range(len(v))]
    if fname == 'linspace':
        a, b, n = [evaluate(f(p), fl) for p in pos]
        n = int(n)
        return [C(a + (b - a) * i / (n - 1)) for i in range(n)]
    if fname == 'vector':
        return flatten_list(f(pos[0]))
    if fname == 'scalar':
        return flatten_list(f(pos[0]))[0]
    if fname == 'transpose':
        a = f(pos[0])
        return [list(r) for r in zip(*a)]
    if fname == 'cat':
        k = int(evaluate(f(pos[0]), fl))
        arrs = [f(p) for p in pos[1:]]
        return concat(arrs, k)
    if fname == 'cross':
        x, y = f(pos[0]), f(pos[1])
        return [binop('-', binop('*', x[1], y[2]), binop('*', x[2], y[1])),
                binop('-', binop('*', x[2], y[0]), binop('*', x[0], y[2])),
                binop('-', binop('*', x[0], y[1]), binop('*', x[1], y[0]))]
    if fname == 'skew':
        x = f(pos[0])
        z = C(0)
        return [[z, ('neg', x[2]), x[1]], [x[2], z, ('neg', x[0])], [('neg', x[1]), x[0], z]]
    if fname in ('String',):
        return C('')
    if fname in ('assert', 'terminate', 'print', 'Modelica.Utilities.Streams.print'):
        return C(None)
    if fname == 'cardinality':
        return C(1)
    if fname == 'Integer' and len(pos) == 1:
        a = f(pos[0])
        return amap(lambda x: C(int(x[1])) if is_c(x) else ('call', 'Integer', [x]), a)
    if fname in MATH1 and len(pos) == 1:
        a = f(pos[0])
        return amap(lambda x: mkcall(fname, [x]), a)
    if fname in MATH2 and len(pos) == 2:
        a, b = f(pos[0]), f(pos[1])
        if isinstance(a, list) or isinstance(b, list):
            n = len(a) if isinstance(a, list) else len(b)
            return [mkcall(fname, [a[i] if isinstance(a, list) else a, b[i] if isinstance(b, list) else b]) for i in range(n)]
        return mkcall(fname, [a, b])
    # user function or record constructor
    fc = fl.lookup_class_env(env, fname)
    if fc is None:
        raise FlatError('function not found ' + fname)
    if fc.kind == 'record':
        raise FlatError('record constructor ' + fname)
    return user_call(fl, fc, pos, named, env, loop)


def mkcall(fname, args):
    if all(is_c(a) for a in args):
        try:
            return C((MATH1.get(fname) or MATH2.get(fname))(*[a[1] for a in args]))
        except Exception:
            pass
    return ('call', fname, args)


def fold_minmax(fname, items):
    r = items[0]
    for x in items[1:]:
        r = mkcall(fname, [r, x])
    return r


def make_filled(v, dims):
    if not dims:
        return v
    return [make_filled(v, dims[1:]) for _ in range(dims[0])]


def concat(arrs, k):
    if k == 1:
        out = []
        for a in arrs:
            out.extend(a if isinstance(a, list) else [a])
        return out
    return [concat([a[i] for a in arrs], k - 1) for i in range(len(arrs[0]))]


def der_of(x):
    if x[0] == 'v':
        return ('der', x[1])
    if is_c(x):
        return C(0)
    raise FlatError('der of expression')


def flat_comprehension(fl, body, idx, env, loop):
    name, rng = idx[0]
    r = evaluate(fl.flat_expr(rng, env, loop), fl)
    if isinstance(r, bool) or not isinstance(r, list):
        r = list(range(1, int(r) + 1)) if not isinstance(r, list) else r
    out = []
    for v in r:
        lp = dict(loop)
        lp[name] = v
        if len(idx) > 1:
            out.append(flat_comprehension(fl, body, idx[1:], env, lp))
        else:
            out.append(fl.flat_expr(body, env, lp))
    return out


def func_info(fc):
    """inputs/outputs of function class (incl inherited)"""
    ins, outs, prot = [], [], []
    for b, _ in fc.extends():
        i2, o2, p2 = func_info(b)
        ins += i2; outs += o2; prot += p2
    for el in fc.node.elements:
        if el.el == 'comp':
            io = (el.prefix or {}).get('io')
            if el.vis == 'protected':
                prot.append((el, fc))
            elif io == 'input':
                ins.append((el, fc))
            elif io == 'output':
                outs.append((el, fc))
    return ins, outs, prot


def user_call(fl, fc, pos, named, env, loop):
    ins, outs, prot = func_info(fc)
    args = [fl.flat_expr(p, env, loop) for p in pos]
    nd = {n: fl.flat_expr(e, env, loop) if not (isinstance(e, tuple) and e[0] == 'funcarg') else ('funcarg', e) for n, e in named}
    full = []
    for i, (el, D) in enumerate(ins):
        if i < len(args):
            full.append(args[i])
        elif el.name in nd:
            full.append(nd[el.name])
        else:
            full.append(None)  # default
    try:
        vals = [evaluate(a, fl) if a is not None else None for a in full]
        r = call_function(fc, vals, fl, {})
        r0 = r[0]
        return amap(C, r0) if isinstance(r0, list) else C(r0)
    except NotParam:
        pass
    # runtime call: scalar output assumed; try array output via shape probe
    return ('fcall', fc, [a if a is not None else C(None) for a in full], 0)


# ---------------------------------------------------------------- function interpreter
class Ret(Exception):
    pass


class Brk(Exception):
    pass


def call_function(fc, args, fl, extra):
    import os
    return _call_function(fc, args, fl, extra)


def _call_function(fc, args, fl, extra):
    ins, outs, prot = func_info(fc)
    if fc.node.ext is not None or any(b.node.ext is not None for b, _ in fc.extends()):
        return call_external(fc, args, ins, outs)
    loc = {}
    scope = fc
    for (el, D), a in zip(ins, args):
        if a is None:
            if el.mod and el.mod.value is not None:
                a = feval(el.mod.value, D, loc, fl)
            else:
                raise FlatError('missing input ' + el.name)
        loc[el.name] = a
    for el, D in outs + prot:
        if el.mod and el.mod.value is not None:
            try:
                loc[el.name] = feval(el.mod.value, D, loc, fl)
            except Exception:
                loc[el.name] = None
        else:
            dims = [feval(d, D, loc, fl) for d in (el.subs or []) if d[0] != 'colon']
            loc[el.name] = make_filled(0.0, [int(d) for d in dims]) if dims else 0.0
    algs = []
    for b, _ in fc.extends():
        algs += b.node.algs
    algs += fc.node.algs
    try:
        for alg in algs:
            exec_stmts(alg, fc, loc, fl)
    except Ret:
        pass
    return [loc[el.name] for el, D in outs]


def call_external(fc, args, ins, outs):
    raise FlatError('external function ' + fc.full)


def exec_stmts(stmts, sc, loc, fl):
    for st in stmts:
        k = st[0]
        if k == 'assign':
            val = feval(st[2], sc, loc, fl)
            assign(st[1], val, sc, loc, fl)
        elif k == 'massign':
            r = feval(st[2], sc, loc, fl, multi=True)
            for o, v in zip(st[1], r):
                if o is not None:
                    assign(o, v, sc, loc, fl)
        elif k == 'if':
            for c, body in st[1]:
                if feval(c, sc, loc, fl):
                    exec_stmts(body, sc, loc, fl)
                    break
            else:
                exec_stmts(st[2], sc, loc, fl)
        elif k == 'for':
            name, rng = st[1][0]
            r = feval(rng, sc, loc, fl)
            try:
                for v in (r if isinstance(r, list) else range(1, int(r) + 1)):
                    loc[name] = v
                    exec_stmts(st[2], sc, loc, fl)
            except Brk:
                pass
        elif k == 'while':
            try:
                while feval(st[1], sc, loc, fl):
                    exec_stmts(st[2], sc, loc, fl)
            except Brk:
                pass
        elif k == 'break':
            raise Brk()
        elif k == 'return':
            raise Ret()
        elif k == 'call':
            pass  # assert etc.
        elif k == 'when':
            pass
        else:
            raise FlatError('stmt ' + k)


def assign(lhs, val, sc, loc, fl):
    parts = lhs[1]
    name, subs = parts[0]
    if len(parts) > 1:
        raise FlatError('record assign')
    if subs:
        idx = [feval(sb, sc, loc, fl) if sb[0] != 'colon' else None for sb in subs]
        cur = loc[name]
        for i in idx[:-1]:
            cur = cur[int(i) - 1]
        if idx[-1] is None:
            cur[:] = val
        else:
            cur[int(idx[-1]) - 1] = val
    else:
        loc[name] = val if not isinstance(val, list) else [list(x) if isinstance(x, list) else x for x in val]


import numpy as _np


def feval(e, sc, loc, fl, multi=False):
    k = e[0]
    if k in ('int', 'real', 'bool', 'str'):
        return e[1]
    if k == 'ref':
        parts = e[1]
        name, subs = parts[0]
        if name in loc:
            v = loc[name]
            if subs:
                idx = []
                for i, sb in enumerate(subs):
                    if sb[0] == 'colon':
                        idx.append(None)
                    else:
                        lp = dict(loc); lp['__end__'] = objshape(v)[i]
                        idx.append(feval(sb, sc, lp, fl))
                v = index_obj(v, idx)
            if len(parts) > 1:
                raise FlatError('record field in function')
            return v
        if name == '__end__':
            return loc['__end__']
        if name == 'end':
            return loc['__end__']
        ir = flat_ref(fl, parts, Env(sc, None), {})
        return evaluate(ir, fl)
    if k == 'end':
        return loc['__end__']
    if k in PYOPS or k in ('e+', 'e-', 'e*', 'e/', 'e^'):
        a = feval(e[1], sc, loc, fl)
        if k == 'and' and not a:
            return False
        if k == 'or' and a:
            return True
        b = feval(e[2], sc, loc, fl)
        return pyop(k, a, b)
    if k == 'neg':
        a = feval(e[1], sc, loc, fl)
        return amap(lambda x: -x, a)
    if k == 'not':
        return not feval(e[1], sc, loc, fl)
    if k == 'if':
        return feval(e[2] if feval(e[1], sc, loc, fl) else e[3], sc, loc, fl)
    if k == 'range':
        a = feval(e[1], sc, loc, fl)
        st = feval(e[2], sc, loc, fl) if e[2] is not None else 1
        b = feval(e[3], sc, loc, fl)
        out = []
        x = a
        if st > 0:
            while x <= b + 1e-12:
                out.append(x); x += st
        else:
            while x >= b - 1e-12:
                out.append(x); x += st
        return out
    if k == 'array':
        return [feval(x, sc, loc, fl) for x in e[1]]
    if k == 'matrix':
        rows = [concat_rows([feval(x, sc, loc, fl) for x in row]) for row in e[1]]
        out = []
        for r in rows:
            if r and isinstance(r[0], list):
                out.extend(r)
            else:
                out.append(r)
        return out
    if k == 'arrcomp':
        name, rng = e[2][0]
        r = feval(rng, sc, loc, fl)
        out = []
        for v in (r if isinstance(r, list) else range(1, int(r) + 1)):
            lp = dict(loc); lp[name] = v
            out.append(feval(e[1], sc, lp, fl))
        return out
    if k == 'call':
        return fcall_eval(e, sc, loc, fl, multi)
    if k == 'tuple':
        return [feval(x, sc, loc, fl) for x in e[1]]
    if k == '__index__':
        v = feval(e[1], sc, loc, fl)
        return v[e[2]] if isinstance(v, list) else v
    raise FlatError('feval ' + str(k))


def concat_rows(items):
    # horizontal concatenation of row items
    if all(not isinstance(x, list) for x in items):
        return items
    return items


def pyop(k, a, b):
    if isinstance(a, list) or isinstance(b, list):
        if k == '*' and isinstance(a, list) and isinstance(b, list):
            A, B = _np.array(a, dtype=float), _np.array(b, dtype=float)
            r = A @ B
            return r.tolist()
        o = k[1] if k[0] == 'e' and len(k) == 2 else k
        if isinstance(a, list) and isinstance(b, list):
            return [pyop(k, x, y) for x, y in zip(a, b)]
        if isinstance(a, list):
            return [pyop(k, x, b) for x in a]
        return [pyop(k, a, y) for y in b]
    o = k[1] if k[0] == 'e' and len(k) == 2 else k
    if o == '/' and isinstance(a, int) and isinstance(b, int):
        return a / b
    return PYOPS[o](a, b)


def fcall_eval(e, sc, loc, fl, multi):
    fname = e[1]
    if isinstance(fname, tuple):
        fname = '.'.join(n for n, _ in fname)
    pos, named = e[2][0], e[2][1]
    fname = NAME_MAP.get(fname, fname)
    if len(e[2]) > 2:
        body, idx = pos[0][1], pos[0][2]
        vals = feval(('arrcomp', body, idx), sc, loc, fl)
        items = flatten_list(vals)
        if fname == 'sum': return sum(items)
        if fname == 'product': return math.prod(items)
        if fname == 'max': return max(items)
        if fname == 'min': return min(items)
    args = [feval(p, sc, loc, fl) for p in pos]
    if fname in MATH1 and len(args) == 1:
        return amap(MATH1[fname], args[0])
    if fname in MATH2 and len(args) == 2:
        return MATH2[fname](*args)
    if fname in ('max', 'min') and len(args) == 1:
        return (max if fname == 'max' else min)(flatten_list(args[0]))
    if fname == 'size':
        sh = objshape(args[0])
        return sh[int(args[1]) - 1] if len(args) > 1 else sh
    if fname == 'sum': return sum(flatten_list(args[0]))
    if fname == 'product': return math.prod(flatten_list(args[0]))
    if fname in ('zeros', 'ones'): return make_filled(0.0 if fname == 'zeros' else 1.0, [int(a) for a in args])
    if fname == 'fill': return make_filled(args[0], [int(a) for a in args[1:]])
    if fname == 'identity': return [[1.0 if i == j else 0.0 for j in range(int(args[0]))] for i in range(int(args[0]))]
    if fname == 'vector': return flatten_list(args[0])
    if fname == 'scalar': return flatten_list(args[0])[0]
    if fname == 'transpose': return [list(r) for r in zip(*args[0])]
    if fname == 'cat': return concat(args[1:], int(args[0]))
    if fname == 'cross':
        x, y = args
        return [x[1]*y[2]-x[2]*y[1], x[2]*y[0]-x[0]*y[2], x[0]*y[1]-x[1]*y[0]]
    if fname == 'linspace':
        a, b, n = args; n = int(n)
        return [a + (b - a) * i / (n - 1) for i in range(n)]
    if fname in ('String',): return ''
    if fname in ('assert', 'terminate', 'noEvent', 'smooth'):
        return args[-1] if args else None
    if fname == 'homotopy':
        d = dict(named)
        return feval(d['actual'], sc, loc, fl) if 'actual' in d else args[0]
    if fname == 'Integer': return int(args[0])
    if fname == 'ndims': return len(objshape(args[0]))
    if fname == 'diagonal': return [[args[0][i] if i == j else 0.0 for j in range(len(args[0]))] for i in range(len(args[0]))]
    if fname == 'skew':
        x = args[0]
        return [[0, -x[2], x[1]], [x[2], 0, -x[0]], [-x[1], x[0], 0]]
    fc = lookup_class(sc, fname)
    if fc is None:
        raise FlatError('function not found ' + fname)
    ins, outs, prot = func_info(fc)
    full = list(args) + [None] * (len(ins) - len(args))
    for n, ex in named:
        for i, (el, D) in enumerate(ins):
            if el.name == n:
                full[i] = feval(ex, sc, loc, fl)
    r = call_function(fc, full, fl, {})
    return r if multi else r[0]


# ---------------------------------------------------------------- flat_expr
def flat_expr(fl, e, env, loop):
    k = e[0]
    if k in ('int', 'real', 'bool', 'str'):
        return C(e[1])
    if k == 'ref':
        return flat_ref(fl, e[1], env, loop)
    if k == 'end':
        return C(loop['__end__'])
    if k == '__index__':
        v = fl.flat_expr(e[1], env, loop)
        return v[e[2]] if isinstance(v, list) else v
    if k in BINOPS:
        return binop(k, fl.flat_expr(e[1], env, loop), fl.flat_expr(e[2], env, loop))
    if k == 'neg':
        return amap(lambda x: C(-x[1]) if is_c(x) else ('neg', x), fl.flat_expr(e[1], env, loop))
    if k == 'not':
        return amap(lambda x: C(not x[1]) if is_c(x) else ('not', x), fl.flat_expr(e[1], env, loop))
    if k == 'if':
        c = fl.flat_expr(e[1], env, loop)
        try:
            cv = evaluate(c, fl)
            return fl.flat_expr(e[2] if cv else e[3], env, loop)
        except (NotParam, FlatError):
            pass
        a = fl.flat_expr(e[2], env, loop)
        b = fl.flat_expr(e[3], env, loop)
        if isinstance(a, list):
            return [ifx(c, x, y) for x, y in zip(a, b)]
        return ifx(c, a, b)
    if k == 'range':
        a = evaluate(fl.flat_expr(e[1], env, loop), fl)
        st = evaluate(fl.flat_expr(e[2], env, loop), fl) if e[2] is not None else 1
        b = evaluate(fl.flat_expr(e[3], env, loop), fl)
        out = []
        if isinstance(a, EnumLit):
            return [C(x) for x in range(a.i, b.i + 1)]
        x = a
        while (st > 0 and x <= b + 1e-12) or (st < 0 and x >= b - 1e-12):
            out.append(C(x)); x += st
        return out
    if k == 'array':
        return [fl.flat_expr(x, env, loop) for x in e[1]]
    if k == 'matrix':
        rows = []
        for row in e[1]:
            items = [fl.flat_expr(x, env, loop) for x in row]
            if all(not isinstance(x, list) for x in items):
                rows.append(items)
            else:
                # horizontal concat of column blocks
                blocks = [x if isinstance(x, list) else [[x]] for x in items]
                blocks = [[r if isinstance(r, list) else [r] for r in b] for b in blocks]
                for i in range(len(blocks[0])):
                    r = []
                    for b in blocks:
                        r.extend(b[i])
                    rows.append(r)
        if len(rows) == 1 and len(e[1]) == 1:
            return rows
        return rows
    if k == 'arrcomp':
        return flat_comprehension(fl, e[1], e[2], env, loop)
    if k == 'call':
        return flat_call(fl, e[1], e[2], env, loop)
    if k == 'tuple':
        return [fl.flat_expr(x, env, loop) for x in e[1]]
    raise FlatError('expr ' + str(k))


def ifx(c, a, b):
    if is_c(c):
        return a if c[1] else b
    return ('if', c, a, b)


Flattener.flat_expr = flat_expr


# ---------------------------------------------------------------- equations
def flatten_inst(fl, inst, out_eqs, out_ieqs, top=True):
    for cls, env in getattr(inst, 'eqsrc', []):
        for eq in cls.node.eqs:
            flatten_eq(fl, eq, env, {}, out_eqs, False)
        for eq in cls.node.ieqs:
            flatten_eq(fl, eq, env, {}, out_ieqs, True)
        for alg in cls.node.algs:
            fl.flat.algs.append((alg, env))
    for nm, c in inst.comps.items():
        for o in flatten_list(c) if isinstance(c, list) else [c]:
            if isinstance(o, Inst) and o.parent is inst:
                flatten_inst(fl, o, out_eqs, out_ieqs, False)
            elif isinstance(o, Var) and o.inst_parent is inst:
                pass


def flatten_eq(fl, eq, env, loop, out, initial):
    k = eq[0]
    if k == 'eq':
        if eq[1][0] == 'tuple':
            rhs = eq[2]
            r = fl.flat_expr(rhs, env, loop)
            if r[0] == 'fcall' if isinstance(r, tuple) else False:
                for i, l in enumerate(eq[1][1]):
                    if l is None:
                        continue
                    L = fl.flat_expr(l, env, loop)
                    out.append((L, ('fcall', r[1], r[2], i)))
                return
            raise FlatError('tuple equation')
        L = fl.flat_expr(eq[1], env, loop)
        R = fl.flat_expr(eq[2], env, loop)
        add_eq(out, L, R)
    elif k == 'connect':
        a = flat_ref_obj(fl, eq[1], env, loop)
        b = flat_ref_obj(fl, eq[2], env, loop)
        if a is None or b is None:
            return
        ao = is_outside(eq[1], env)
        bo = is_outside(eq[2], env)
        pair_connect(fl, a, ao, b, bo)
    elif k == 'for':
        name, rng = eq[1][0]
        r = fl.flat_expr(rng, env, loop)
        vals = [evaluate(x, fl) for x in (r if isinstance(r, list) else [r])]
        if len(vals) == 1 and not isinstance(r, list):
            vals = list(range(1, int(vals[0]) + 1))
        for v in vals:
            lp = dict(loop); lp[name] = v
            if len(eq[1]) > 1:
                flatten_eq(fl, ('for', eq[1][1:], eq[2]), env, lp, out, initial)
            else:
                for e2 in eq[2]:
                    flatten_eq(fl, e2, env, lp, out, initial)
    elif k == 'if':
        conds = []
        for c, body in eq[1]:
            cv = fl.flat_expr(c, env, loop)
            try:
                val = evaluate(cv, fl)
                if val:
                    for e2 in body:
                        flatten_eq(fl, e2, env, loop, out, initial)
                    return
                continue
            except (NotParam, FlatError):
                conds.append((cv, body))
                break
        else:
            for e2 in eq[2]:
                flatten_eq(fl, e2, env, loop, out, initial)
            return
        # dynamic if: build branches
        idx = [i for i, (c, b) in enumerate(eq[1]) if c is not None]
        start = len(eq[1]) - len([1 for _ in eq[1]])
        branches = []
        # remaining branches from first dynamic one
        di = [i for i, (c, b) in enumerate(eq[1])]
        first = None
        for i, (c, b) in enumerate(eq[1]):
            cv = fl.flat_expr(c, env, loop)
            try:
                val = evaluate(cv, fl)
                if not val:
                    continue
                cv = C(True)
            except (NotParam, FlatError):
                pass
            sub = []
            for e2 in b:
                flatten_eq(fl, e2, env, loop, sub, initial)
            branches.append((cv, sub))
            if is_c(cv) and cv[1]:
                break
        else:
            sub = []
            for e2 in eq[2]:
                flatten_eq(fl, e2, env, loop, sub, initial)
            branches.append((C(True), sub))
        n = len(branches[0][1])
        if any(len(b) != n for c, b in branches):
            raise FlatError('if-equation branches differ in size')
        for j in range(n):
            res = ('-', branches[-1][1][j][0], branches[-1][1][j][1])
            for c, b in reversed(branches[:-1]):
                res = ('if', c, ('-', b[j][0], b[j][1]), res)
            out.append((res, C(0)))
    elif k == 'when':
        for c, body in eq[1]:
            cv = fl.flat_expr(c, env, loop)
            sub = []
            for e2 in body:
                if e2[0] == 'call' and e2[1][0] == 'call' and e2[1][1] == 'reinit':
                    args = e2[1][2][0]
                    sub.append(('reinit', fl.flat_expr(args[0], env, loop), fl.flat_expr(args[1], env, loop)))
                else:
                    flatten_eq(fl, e2, env, loop, sub, initial)
            fl.flat.whens.append((cv, sub))
            break  # elsewhen not handled in minimal baseline
    elif k == 'call':
        pass
    else:
        raise FlatError('eq ' + k)


def add_eq(out, L, R):
    if isinstance(L, list) or isinstance(R, list):
        if not isinstance(L, list):
            L = [L] * len(R)
        if not isinstance(R, list):
            R = [R] * len(L)
        if len(L) != len(R):
            raise FlatError('array equation size mismatch')
        for a, b in zip(L, R):
            add_eq(out, a, b)
        return
    out.append((L, R))


def flat_ref_obj(fl, cr, env, loop):
    inst = env.inst
    fl.ensure(inst, cr[0][0])
    obj = inst.comps.get(cr[0][0], 'missing')
    if obj == 'missing':
        raise FlatError('connect ref not found ' + cr[0][0])
    if obj is None:
        return None
    if cr[0][1]:
        obj = index_obj(obj, resolve_subs(fl, cr[0][1], env, loop, objshape(obj)))
    for nm, sb in cr[1:]:
        obj = get_member(obj, nm)
        if obj is None:
            return None
        if sb:
            obj = index_obj(obj, resolve_subs(fl, sb, env, loop, objshape(obj)))
    return obj


def is_outside(cr, env):
    return len(cr) == 1


def pair_connect(fl, a, ao, b, bo):
    if isinstance(a, list) or isinstance(b, list):
        if not (isinstance(a, list) and isinstance(b, list)) or len(a) != len(b):
            raise FlatError('connect size mismatch')
        for x, y in zip(a, b):
            pair_connect(fl, x, ao, y, bo)
        return
    if isinstance(a, Var) and isinstance(b, Var):
        fl.flat.connects.append((a, ao, b, bo))
        return
    if isinstance(a, Inst) and isinstance(b, Inst):
        if getattr(a.cls.node, 'expandable', False):
            raise FlatError('expandable connector')
        for nm, ca in a.comps.items():
            cb = b.comps.get(nm)
            if ca is None or cb is None:
                continue
            pair_connect(fl, ca, ao, cb, bo)
        return
    raise FlatError('connect mismatch')


def connection_equations(fl, top):
    parent = {}

    def find(x):
        while parent.get(x, x) != x:
            parent[x] = parent.get(parent[x], parent[x])
            x = parent[x]
        return x

    def union(x, y):
        rx, ry = find(x), find(y)
        if rx != ry:
            parent[rx] = ry
    sign = {}
    for a, ao, b, bo in fl.flat.connects:
        ka, kb = (a.name, ao), (b.name, bo)
        sign[ka] = (a, -1 if ao else 1)
        sign[kb] = (b, -1 if bo else 1)
        union(ka, kb)
    sets = {}
    for k in sign:
        sets.setdefault(find(k), []).append(k)
    eqs = []
    connected_flows = set()
    for members in sets.values():
        vs = [sign[m] for m in members]
        if vs[0][0].flow:
            for v, sg in vs:
                connected_flows.add((v.name, sg))
            import os
            terms = [('v', v) if sg > 0 else ('neg', ('v', v)) for v, sg in vs]
            eqs.append((fold('+', terms), C(0)))
        else:
            uniq = []
            seen = set()
            for v, sg in vs:
                if v.name not in seen:
                    seen.add(v.name); uniq.append(v)
            for v in uniq[1:]:
                eqs.append((('v', uniq[0]), ('v', v)))
    # unconnected inside flow vars -> 0
    for v in fl.flat.vars.values():
        if v.flow and (v.name, 1) not in connected_flows:
            ci = v.inst_parent
            while ci is not None and ci.parent is not None and ci.parent.is_connector:
                ci = ci.parent
            if ci is not None and ci.parent is not None and ci.parent is not top:
                eqs.append((('v', v), C(0)))
    return eqs
