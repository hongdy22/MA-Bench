# Modelica instantiation / flattening (minimal baseline)
import os, math
from moparse import parse_file, Node, Parser

LIBRARY = os.environ.get('MSIM_LIBRARY', '/opt/msl')   # set by `simulate --library`


class FlatError(Exception):
    pass


# ---------------------------------------------------------------- class tree
class Cls:
    def __init__(s, node, parent, path=None):
        s.node = node
        s.parent = parent
        s.name = node.name
        s.full = (parent.full + '.' + s.name) if parent and parent.full else s.name
        s._children = None
        s.path = path  # directory for package
        s.redecls = {}
        s._ext = None

    @property
    def kind(s):
        return s.node.kind

    def children(s):
        if s._children is None:
            ch = {}
            for el in s.node.elements:
                if el.el == 'class':
                    ch[el.cls.name] = Cls(el.cls, s)
            if s.path:
                for f in sorted(os.listdir(s.path)):
                    p = os.path.join(s.path, f)
                    if os.path.isdir(p) and os.path.exists(os.path.join(p, 'package.mo')):
                        nm = f
                        if nm not in ch:
                            ch[nm] = LazyCls(p, s, nm)
                    elif f.endswith('.mo') and f != 'package.mo':
                        nm = f[:-3]
                        if nm not in ch:
                            ch[nm] = LazyCls(p, s, nm)
            s._children = ch
        return s._children

    def local_class(s, name):
        if name in s.redecls:
            return s.redecls[name]
        c = s.children().get(name)
        if isinstance(c, LazyCls):
            c = c.load()
            s._children[name] = c
        return c

    def extends(s):
        """resolved base classes [(Cls, mod)]"""
        if s._ext is None:
            res = []
            s._ext = []
            for el in s.node.elements:
                if el.el == 'extends':
                    if el.get('redeclare_ext'):
                        # class extends X: base is inherited X from enclosing
                        b = None
                        for bb, _ in s.parent.extends() if s.parent else []:
                            b = find_member_class(bb, el.base)
                            if b: break
                        if b is None:
                            continue
                    else:
                        b = lookup_class(s.parent if False else s, el.base, skip_self_ext=True)
                        if b is None:
                            raise FlatError(f'extends {el.base} not found in {s.full}')
                    res.append((b, el.mod))
            if s.node.short:
                b = lookup_class(s.parent, s.node.short.base)
                if b is None:
                    raise FlatError(f'short base {s.node.short.base} not found in {s.full}')
                res.append((b, s.node.short.mod))
            s._ext = res
        return s._ext

    def __repr__(s):
        return f'<Cls {s.full}>'


class LazyCls:
    def __init__(s, path, parent, name):
        s.path, s.parent, s.name = path, parent, name

    def load(s):
        if os.path.isdir(s.path):
            within, classes = parse_file(os.path.join(s.path, 'package.mo'))
            c = Cls(classes[0], s.parent, s.path)
        else:
            within, classes = parse_file(s.path)
            c = Cls(classes[0], s.parent)
        return c


BUILTIN_TYPES = {'Real', 'Integer', 'Boolean', 'String'}


class BuiltinCls:
    def __init__(s, name):
        s.name = s.full = name
        s.node = Node(kind='type', elements=[], eqs=[], ieqs=[], algs=[], ialgs=[], name=name)
        s.parent = None
        s.redecls = {}

    def extends(s):
        return []

    def local_class(s, n):
        return None

    @property
    def kind(s):
        return 'type'


BUILTINS = {n: BuiltinCls(n) for n in BUILTIN_TYPES}
for n in ('StateSelect', 'AssertionLevel', 'ExternalObject', 'Clock'):
    BUILTINS[n] = BuiltinCls(n)
BUILTINS['StateSelect'].enum = ['never', 'avoid', 'default', 'prefer', 'always']
BUILTINS['AssertionLevel'].enum = ['warning', 'error']

ROOT = None


def root():
    global ROOT
    if ROOT is None:
        rn = Node(kind='package', name='', elements=[], eqs=[], ieqs=[], algs=[], ialgs=[])
        ROOT = Cls(rn, None)
        ROOT.full = ''
        ROOT._children = {}
        for f in sorted(os.listdir(LIBRARY)):
            p = os.path.join(LIBRARY, f)
            if os.path.isdir(p) and os.path.exists(os.path.join(p, 'package.mo')):
                ROOT._children[f] = LazyCls(p, ROOT, f)
            elif f.endswith('.mo') and os.path.isfile(p):
                ROOT._children[f[:-3]] = LazyCls(p, ROOT, f[:-3])
    return ROOT


def find_member_class(c, name, seen=None):
    """class member lookup including inherited"""
    if isinstance(c, BuiltinCls):
        return None
    r = c.local_class(name)
    if r is not None:
        return r
    seen = seen or set()
    if id(c) in seen:
        return None
    seen.add(id(c))
    for b, _ in c.extends():
        r = find_member_class(b, name, seen)
        if r is not None:
            return r
    return None


def find_member_comp(c, name, seen=None):
    if isinstance(c, BuiltinCls):
        return None
    for el in c.node.elements:
        if el.el == 'comp' and el.name == name:
            return (el, c)
    for b, _ in c.extends():
        r = find_member_comp(b, name)
        if r:
            return r
    return None


def imports_of(c):
    return [el for el in c.node.elements if el.el == 'import']


def lookup_first(scope, name, skip_self_ext=False):
    """find first identifier: returns ('class', Cls) or ('comp', (el, cls)) ; scope chain"""
    c = scope
    first = True
    while c is not None:
        if name in BUILTINS and c is ROOT:
            return ('class', BUILTINS[name])
        if isinstance(c, BuiltinCls):
            c = None
            continue
        r = c.local_class(name)
        if r is not None:
            return ('class', r)
        for el in c.node.elements:
            if el.el == 'comp' and el.name == name:
                return ('comp', (el, c))
        if not (first and skip_self_ext):
            for b, _ in c.extends():
                r = find_member_class(b, name)
                if r is not None:
                    return ('class', r)
                r = find_member_comp(b, name)
                if r is not None:
                    return ('comp', r)
        for im in imports_of(c):
            if im.alias == name:
                return ('class', lookup_path(im.path))
            if im.kind == 'qual' and im.path.split('.')[-1] == name:
                pp = im.path.rsplit('.', 1)
                pc = lookup_path(pp[0])
                r = find_member_class(pc, pp[1])
                if r is not None:
                    return ('class', r)
                r = find_member_comp(pc, pp[1])
                if r is not None:
                    return ('comp', r)
                raise FlatError('import not found ' + im.path)
            if im.kind == 'unqual':
                p = lookup_path(im.path)
                r = find_member_class(p, name)
                if r is not None:
                    return ('class', r)
                r = find_member_comp(p, name)
                if r is not None:
                    return ('comp', r)
            if im.kind == 'multi' and name in im.names:
                return ('class', lookup_path(im.path + '.' + name))
        if c.node.encapsulated and c.parent is not None:
            c = root()
            continue
        first = False
        c = c.parent
    if name in BUILTINS:
        return ('class', BUILTINS[name])
    r = root().local_class(name)
    if r:
        return ('class', r)
    return None


def lookup_path(path):
    parts = path.lstrip('.').split('.')
    c = root().local_class(parts[0])
    for p in parts[1:]:
        c = find_member_class(c, p)
        if c is None:
            raise FlatError('path not found ' + path)
    return c


def lookup_class(scope, name, skip_self_ext=False):
    if name.startswith('.'):
        return lookup_path(name)
    parts = name.split('.')
    r = lookup_first(scope, parts[0], skip_self_ext)
    if r is None or r[0] != 'class':
        return None
    c = r[1]
    for p in parts[1:]:
        c = find_member_class(c, p)
        if c is None:
            return None
    return c


# ---------------------------------------------------------------- modifiers
class Mod:
    __slots__ = ('value', 'subs', 'redecl', 'each', 'final')

    def __init__(s):
        s.value = None
        s.subs = {}
        s.redecl = {}
        s.each = False
        s.final = False

    def __repr__(s):
        return f'Mod(v={s.value and s.value[0]}, subs={list(s.subs)}, redecl={list(s.redecl)})'


def mod_from(args, value, env):
    m = Mod()
    if value is not None:
        m.value = (value, env)
    for a in args or []:
        if a.kind == 'mod':
            parts = a.name.split('.')
            sub = mod_from(a.mod.args if a.mod else None, a.mod.value if a.mod else None, env) if a.mod else Mod()
            sub.each = a.each
            for p in reversed(parts[1:]):
                w = Mod(); w.subs[p] = sub; sub = w
            m.subs[parts[0]] = merge(m.subs.get(parts[0]), sub) if parts[0] in m.subs else sub
        elif a.kind in ('redecl_class', 'redecl_comp'):
            m.redecl[a.name] = (a, env)
    return m


def merge(outer, inner):
    if outer is None:
        return inner
    if inner is None:
        return outer
    m = Mod()
    m.value = outer.value if outer.value is not None else inner.value
    m.each = outer.each or inner.each
    m.subs = dict(inner.subs)
    for k, v in outer.subs.items():
        m.subs[k] = merge(v, inner.subs.get(k))
    m.redecl = dict(inner.redecl)
    m.redecl.update(outer.redecl)
    return m


def decl_mod(el, env):
    md = el.mod
    m = mod_from(md.args if md else None, md.value if md else None, env)
    return m


# ---------------------------------------------------------------- instances
class Var:
    __slots__ = ('name', 'base', 'var', 'io', 'flow', 'attrs', 'binding', 'enum', 'inst_parent')

    def __init__(s, name):
        s.name = name
        s.attrs = {}
        s.binding = None
        s.enum = None
        s.var = None
        s.io = None
        s.flow = None
        s.base = 'Real'

    def __repr__(s):
        return f'Var({s.name})'


class Inst:
    def __init__(s, name, cls, parent):
        s.name = name
        s.cls = cls
        s.parent = parent
        s.comps = {}
        s.cls_redecl = {}
        s.inner = {}
        s.is_connector = cls.kind == 'connector' if cls is not None else False
        s.flowp = None

    def __repr__(s):
        return f'Inst({s.name}:{s.cls.full})'


class Env:
    __slots__ = ('scope', 'inst')

    def __init__(s, scope, inst):
        s.scope, s.inst = scope, inst


class Flat:
    def __init__(s):
        s.vars = {}
        s.eqs = []        # (lhs, rhs) IR
        s.ieqs = []
        s.whens = []      # (cond IR, [(lhs, rhs)|('reinit',..)])
        s.connects = []   # (a_inst/var, a_outside, b..., )
        s.algs = []
        s.asserts = []


# --------------------- IR helpers
def C(v):
    return ('c', v)


def is_c(e):
    return isinstance(e, tuple) and e[0] == 'c'


BINOPS = {'+', '-', '*', '/', '^', 'e+', 'e-', 'e*', 'e/', 'e^', '<', '<=', '>', '>=', '==', '<>', 'and', 'or'}


# ---------------------------------------------------------------- instantiation
class Flattener:
    def __init__(s):
        s.flat = Flat()
        s.pcache = {}

    # ---- type analysis
    def type_info(s, cls, depth=0):
        """returns (builtin_name, [mods outer->inner], dims, enum) if cls derives from builtin type else None"""
        if isinstance(cls, BuiltinCls):
            return (cls.name, [], [], getattr(cls, 'enum', None))
        if cls.node.enum is not None:
            return ('enum', [], [], cls.node.enum)
        if cls.node.short or (cls.kind == 'type' and not cls.node.elements):
            if cls.node.short:
                b = lookup_class(cls.parent, cls.node.short.base)
                if b is None:
                    raise FlatError('type base not found ' + cls.node.short.base)
                ti = s.type_info(b, depth + 1)
                if ti is None:
                    return None
                dims = (cls.node.short.subs or []) + ti[2]
                pf = dict(ti[4]) if len(ti) > 4 else {}
                pf.update(cls.node.short.prefix or {})
                return (ti[0], [(cls.node.short.mod, cls.parent)] + ti[1], [(d, cls.parent) for d in (cls.node.short.subs or [])] + ti[2], ti[3], pf)
        if cls.kind == 'type':
            for el in cls.node.elements:
                if el.el == 'extends':
                    b = lookup_class(cls, el.base, skip_self_ext=True)
                    ti = s.type_info(b, depth + 1)
                    if ti:
                        return (ti[0], [(el.mod, cls)] + ti[1], ti[2], ti[3])
        return None

    # ---- class lookup in env (honours instance-level class redeclarations)
    def lookup_class_env(s, env, name):
        parts = name.split('.')
        inst = env.inst
        while inst is not None:
            if parts[0] in inst.cls_redecl:
                c = inst.cls_redecl[parts[0]]
                for p in parts[1:]:
                    c = find_member_class(c, p)
                return c
            inst = inst.parent if inst.parent is not None and False else None
        c = lookup_class(env.scope, name)
        return c

    def instantiate(s, cls, mod, name, parent, scope_for_decl=None):
        inst = Inst(name, cls, parent)
        s.fill(inst, cls, mod, set())
        s.complete(inst)
        return inst

    def complete(s, inst):
        for nm in list(getattr(inst, 'pending', {})):
            s.ensure(inst, nm)

    def ensure(s, inst, nm):
        if nm in inst.comps:
            return
        p = getattr(inst, 'pending', {}).get(nm)
        if p is None:
            return
        if p == 'busy':
            raise FlatError('cyclic component dependency ' + nm)
        inst.pending[nm] = 'busy'
        s.add_component(inst, *p)
        inst.pending[nm] = p

    def fill(s, inst, cls, mod, seen):
        """add elements of cls (and bases) to inst with modifier mod"""
        if isinstance(cls, BuiltinCls):
            return
        key = id(cls)
        # class redeclarations
        if mod:
            for nm, (a, menv) in mod.redecl.items():
                if a.kind == 'redecl_class':
                    c = a.cls
                    if c.short:
                        base = s.lookup_class_env(menv, c.short.base) if isinstance(menv, Env) else lookup_class(menv.scope, c.short.base)
                        if base is None:
                            raise FlatError('redeclare base not found ' + c.short.base)
                        if c.short.mod:
                            nc = Cls(Node(kind=base.kind, name=nm, elements=[Node(el='extends', base=base.full, mod=c.short.mod)], eqs=[], ieqs=[], algs=[], ialgs=[]), base.parent)
                            nc._ext = [(base, c.short.mod)]
                            inst.cls_redecl[nm] = nc
                        else:
                            inst.cls_redecl[nm] = base
                    else:
                        inst.cls_redecl[nm] = Cls(c, menv.scope)
        env = Env(cls, inst)
        for b, emod in cls.extends():
            m = merge(mod, mod_from(emod, None, env)) if emod else mod
            # mods on extends apply to inherited elements
            s.fill(inst, b, m, seen)
        if cls.node.short:
            return
        for el in cls.node.elements:
            if el.el != 'comp':
                continue
            if el.name in inst.comps:
                continue
            cm = mod.subs.get(el.name) if mod else None
            if not hasattr(inst, 'pending'):
                inst.pending = {}
            if el.name in inst.pending:
                continue
            if mod and el.name in mod.redecl:
                a, menv = mod.redecl[el.name]
                if a.kind == 'redecl_comp':
                    el2 = a.comp
                    rm = decl_mod(el2, menv)
                    inst.pending[el.name] = (el2, merge(merge(cm, rm), decl_mod(el, env)), Env(menv.scope, menv.inst), env, el)
                    continue
            inst.pending[el.name] = (el, merge(cm, decl_mod(el, env)), env, env, el)
        inst.eqsrc = getattr(inst, 'eqsrc', []) + [(cls, env)]

    def add_component(s, inst, el, mod, tenv, env, orig):
        # conditional
        if el.cond is not None:
            v = s.eval_param(s.flat_expr(el.cond, env, {}), env)
            if not v:
                inst.comps[el.name] = None
                return
        if (orig.outer or el.outer) and not (orig.inner or el.inner):
            p = inst.parent
            while p is not None:
                if el.name in p.inner:
                    inst.comps[el.name] = p.inner[el.name]
                    return
                p = p.parent
            # no inner found: treat as inner
        tcls = s.lookup_class_env(tenv, el.type)
        if tcls is None:
            raise FlatError(f'type {el.type} not found in {tenv.scope.full}')
        dims = []
        for d in (el.subs or []) + (el.tsubs or []):
            dims.append(int(s.eval_param(s.flat_expr(d, env, {}), env)) if d[0] != 'colon' else None)
        fullname = (inst.name + '.' if inst.name else '') + el.name
        ti = s.type_info(tcls)
        if ti is not None:
            tdims = [int(s.eval_param(s.flat_expr(d, Env(sc, None), {}), env)) for d, sc in ti[2]]
            dims = dims + tdims
            if None in dims:
                # infer from binding
                if mod and mod.value:
                    ex = mod.value[0]
                    while ex[0] == '__index__':
                        ex = ex[1]
                    if ex[0] == 'array' and len(dims) == 1:
                        shp = [len(ex[1])]
                    else:
                        val = s.flat_expr(mod.value[0], mod.value[1], {})
                        shp = shape(val)
                    dims = [shp[i] if d is None else d for i, d in enumerate(dims)]
                else:
                    dims = [0 if d is None else d for d in dims]
            tmods = None
            for tm, sc in reversed(ti[1]):
                if tm:
                    tmods = merge(mod_from(tm, None, Env(sc, None)), tmods)
            fmod = merge(mod, tmods)
            obj = s.make_vars(fullname, dims, ti, el, fmod, inst)
            inst.comps[el.name] = obj
        else:
            if None in dims:
                dims = [0 if d is None else d for d in dims]
            obj = s.make_insts(fullname, dims, tcls, el, mod, inst)
            inst.comps[el.name] = obj
        if el.inner or orig.inner:
            inst.inner[el.name] = obj

    def make_insts(s, name, dims, tcls, el, mod, parent):
        if not dims:
            i = Inst(name, tcls, parent)
            i.prefix = el.prefix
            s.fill(i, tcls, mod, set())
            s.complete(i)
            return i
        out = []
        for k in range(dims[0]):
            out.append(s.make_insts(f'{name}[{k+1}]', dims[1:], tcls, el, index_mod(mod, k, s), parent))
        return out

    def make_vars(s, name, dims, ti, el, mod, inst):
        if dims:
            return [s.make_vars(f'{name}[{k+1}]', dims[1:], ti, el, index_mod(mod, k, s), inst) for k in range(dims[0])]
        v = Var(name)
        v.base = ti[0]
        v.enum = ti[3]
        pref = dict(getattr(inst, 'prefix', None) or {})
        p = inst
        # inherit prefixes from enclosing component (e.g. parameter record, input connector)
        while p is not None and hasattr(p, 'prefix'):
            for k, val in (p.prefix or {}).items():
                if k not in pref:
                    pref[k] = val
            p = p.parent
        ep = dict(ti[4]) if len(ti) > 4 else {}
        ep.update({k: v for k, v in (el.prefix or {}).items()})
        v.var = ep.get('var') or pref.get('var')
        v.io = ep.get('io') or (pref.get('io') if inst.parent is not None and getattr(inst, 'prefix', None) else None)
        v.flow = ep.get('flow') or pref.get('flow')
        if v.base in ('Integer', 'Boolean', 'String', 'enum') and v.var is None:
            v.var = 'discrete'
        if mod:
            if mod.value is not None:
                v.binding = mod.value
            for a, sm in mod.subs.items():
                if sm.value is not None:
                    v.attrs[a] = sm.value
        v.inst_parent = inst
        s.flat.vars[name] = v
        return v

    # ---- param evaluation
    def eval_param(s, ir, env=None):
        return evaluate(ir, s)

    def param_value(s, v):
        if v.name in s.pcache:
            r = s.pcache[v.name]
            if r is _BUSY:
                raise FlatError('cyclic parameter ' + v.name)
            return r
        s.pcache[v.name] = _BUSY
        try:
            if v.binding is not None:
                e, env = v.binding
                val = evaluate(s.flat_expr(e, env, {}), s)
                val = pick(val, v)
            elif 'start' in v.attrs:
                e, env = v.attrs['start']
                val = pick(evaluate(s.flat_expr(e, env, {}), s), v)
            else:
                val = 0 if v.base != 'Boolean' else False
                if v.base == 'enum':
                    val = 1
                if v.base == 'String':
                    val = ''
        except Exception:
            del s.pcache[v.name]
            raise
        s.pcache[v.name] = val
        return val


_BUSY = object()


def pick(val, v):
    # if a scalar var got an array binding through un-indexed modifier, choose element by name
    while isinstance(val, list):
        import re
        m = re.findall(r'\[(\d+)\]', v.name)
        if not m:
            raise FlatError('array value for scalar ' + v.name)
        val = val[int(m[-1]) - 1]
    return val


def shape(v):
    sh = []
    while isinstance(v, list):
        sh.append(len(v))
        if not v:
            break
        v = v[0]
    return sh


def index_mod(mod, k, fl):
    """distribute modifier over array element k (unless each)"""
    if mod is None:
        return None
    m = Mod()
    m.each = mod.each
    m.redecl = mod.redecl
    if mod.value is not None:
        if mod.each:
            m.value = mod.value
        else:
            m.value = (('__index__', mod.value[0], k), mod.value[1])
    for n, sm in mod.subs.items():
        m.subs[n] = sm if sm.each else index_mod(sm, k, fl)
    return m


class NotParam(Exception):
    pass


MATH1 = {'sin': math.sin, 'cos': math.cos, 'tan': math.tan, 'asin': math.asin, 'acos': math.acos, 'atan': math.atan,
         'sinh': math.sinh, 'cosh': math.cosh, 'tanh': math.tanh, 'exp': math.exp, 'log': math.log, 'log10': math.log10,
         'sqrt': math.sqrt, 'abs': abs, 'floor': math.floor, 'ceil': math.ceil,
         'sign': lambda x: (x > 0) - (x < 0), 'integer': lambda x: int(math.floor(x)), 'Integer': lambda x: int(x),
         'Real': float, 'Boolean': bool}
MATH2 = {'atan2': math.atan2, 'mod': lambda a, b: a - math.floor(a / b) * b, 'rem': lambda a, b: math.fmod(a, b),
         'div': lambda a, b: int(a / b), 'max': max, 'min': min}
NAME_MAP = {'Modelica.Math.' + k: k for k in list(MATH1) + ['atan2']}
NAME_MAP.update({'Modelica.Math.atan3': 'atan2'})


def binop(op, a, b):
    if op in ('+', '-', 'e+', 'e-', 'e*', 'e/', 'e^', 'and', 'or', '<', '<=', '>', '>=', '==', '<>'):
        o = op[1] if op[0] == 'e' and len(op) == 2 else op
        if isinstance(a, list) and isinstance(b, list):
            if len(a) != len(b):
                raise FlatError('size mismatch in ' + op)
            return [binop(op, x, y) for x, y in zip(a, b)]
        if isinstance(a, list):
            return [binop(op, x, b) for x in a]
        if isinstance(b, list):
            return [binop(op, a, y) for y in b]
        return mk(o, a, b)
    if op == '*':
        if isinstance(a, list) and isinstance(b, list):
            sa, sb = shape(a), shape(b)
            if len(sa) == 1 and len(sb) == 1:
                return fold('+', [mk('*', x, y) for x, y in zip(a, b)])
            if len(sa) == 2 and len(sb) == 1:
                return [fold('+', [mk('*', x, y) for x, y in zip(row, b)]) for row in a]
            if len(sa) == 1 and len(sb) == 2:
                return [fold('+', [mk('*', a[i], b[i][j]) for i in range(len(a))]) for j in range(sb[1])]
            if len(sa) == 2 and len(sb) == 2:
                return [[fold('+', [mk('*', a[i][k], b[k][j]) for k in range(sa[1])]) for j in range(sb[1])] for i in range(sa[0])]
        if isinstance(a, list):
            return [binop('*', x, b) for x in a]
        if isinstance(b, list):
            return [binop('*', a, y) for y in b]
        return mk('*', a, b)
    if op == '/':
        if isinstance(a, list):
            return [binop('/', x, b) for x in a]
        return mk('/', a, b)
    if op == '^':
        if isinstance(a, list):
            raise FlatError('matrix power')
        return mk('^', a, b)
    raise FlatError('op ' + op)


def fold(op, items):
    if not items:
        return C(0)
    r = items[0]
    for x in items[1:]:
        r = mk(op, r, x)
    return r


PYOPS = {'+': lambda a, b: a + b, '-': lambda a, b: a - b, '*': lambda a, b: a * b, '/': lambda a, b: a / b,
         '^': lambda a, b: a ** b, '<': lambda a, b: a < b, '<=': lambda a, b: a <= b, '>': lambda a, b: a > b,
         '>=': lambda a, b: a >= b, '==': lambda a, b: a == b, '<>': lambda a, b: a != b,
         'and': lambda a, b: a and b, 'or': lambda a, b: a or b}


def mk(op, a, b):
    if is_c(a) and is_c(b):
        try:
            return C(PYOPS[op](a[1], b[1]))
        except Exception:
            pass
    if op == '*' and (is_c(a) and a[1] == 0 or is_c(b) and b[1] == 0) and op == '*':
        return C(0)
    if op == '+' and is_c(a) and a[1] == 0 and not isinstance(a[1], bool):
        return b
    if op in ('+', '-') and is_c(b) and b[1] == 0 and not isinstance(b[1], bool):
        return a
    if op == '*' and is_c(a) and a[1] == 1:
        return b
    if op in ('*', '/') and is_c(b) and b[1] == 1:
        return a
    return (op, a, b)


def amap(f, a):
    if isinstance(a, list):
        return [amap(f, x) for x in a]
    return f(a)


def flatten_list(a):
    if isinstance(a, list):
        out = []
        for x in a:
            out.extend(flatten_list(x))
        return out
    return [a]


def evaluate(ir, fl, vals=None):
    """evaluate IR to python value; parameters via fl.param_value"""
    if isinstance(ir, list):
        return [evaluate(x, fl, vals) for x in ir]
    k = ir[0]
    if k == 'c':
        return ir[1]
    if k == 'v':
        v = ir[1]
        if vals is not None and v.name in vals:
            return vals[v.name]
        if v.var in ('parameter', 'constant'):
            return fl.param_value(v)
        raise NotParam(v.name)
    if k in PYOPS:
        a = evaluate(ir[1], fl, vals)
        if k == 'and' and not a:
            return False
        if k == 'or' and a:
            return True
        return PYOPS[k](a, evaluate(ir[2], fl, vals))
    if k == 'neg':
        return -evaluate(ir[1], fl, vals)
    if k == 'not':
        return not evaluate(ir[1], fl, vals)
    if k == 'if':
        return evaluate(ir[2] if evaluate(ir[1], fl, vals) else ir[3], fl, vals)
    if k == 'call':
        args = [evaluate(a, fl, vals) for a in ir[2]]
        f = MATH1.get(ir[1]) or MATH2.get(ir[1])
        return f(*args)
    if k == 'fcall':
        args = [evaluate(a, fl, vals) for a in ir[2]]
        r = call_function(ir[1], args, fl, ir[4] if len(ir) > 4 else {})
        return r[ir[3]]
    if k == 'time':
        if vals is not None and 'time' in vals:
            return vals['time']
        raise NotParam('time')
    raise NotParam(str(k))
