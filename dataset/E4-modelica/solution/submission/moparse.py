# Modelica lexer + parser (minimal baseline)
import re

KEYWORDS = set("""algorithm and annotation block break class connect connector constant constrainedby der
discrete each else elseif elsewhen encapsulated end enumeration equation expandable extends external false final
flow for function if import impure in initial inner input loop model not operator or outer output package parameter
partial protected public pure record redeclare replaceable return stream then true type when while within""".split())

TOKRE = re.compile(r"""
 (?P<ws>\s+|//[^\n]*|/\*.*?\*/)
|(?P<num>(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?)
|(?P<str>"(\\.|[^"\\])*")
|(?P<qid>'(\\.|[^'\\])*')
|(?P<id>[A-Za-z_][A-Za-z_0-9]*)
|(?P<op>\.\+|\.-|\.\*|\./|\.\^|:=|==|<>|<=|>=|[()\[\]{}.,;:=+\-*/^<>])
""", re.S | re.X)


class Tok:
    __slots__ = ('k', 'v', 'pos')

    def __init__(s, k, v, pos):
        s.k, s.v, s.pos = k, v, pos

    def __repr__(s):
        return f"{s.k}:{s.v}"


def lex(src):
    toks = []
    pos = 0
    n = len(src)
    m = TOKRE.match
    while pos < n:
        mm = m(src, pos)
        if not mm:
            raise SyntaxError(f"lex error at {pos}: {src[pos:pos+30]!r}")
        k = mm.lastgroup
        v = mm.group(k)
        pos = mm.end()
        if k == 'ws':
            continue
        if k == 'id' and v in KEYWORDS:
            k = 'kw'
        if k == 'qid':
            k = 'id'
        toks.append(Tok(k, v, mm.start()))
    toks.append(Tok('eof', None, n))
    return toks


class Node(dict):
    __getattr__ = dict.get

    def __setattr__(s, k, v):
        s[k] = v


class Parser:
    def __init__(s, src, fname='?'):
        s.t = lex(src)
        s.i = 0
        s.fname = fname

    def peek(s, o=0):
        return s.t[s.i + o]

    def at(s, v, o=0):
        t = s.t[s.i + o]
        return t.v == v and t.k in ('kw', 'op')

    def next(s):
        t = s.t[s.i]
        s.i += 1
        return t

    def accept(s, v):
        if s.at(v):
            s.i += 1
            return True
        return False

    def expect(s, v):
        if not s.at(v):
            t = s.peek()
            raise SyntaxError(f"{s.fname}: expected {v!r} got {t.v!r} at {t.pos}")
        s.i += 1

    def ident(s):
        t = s.next()
        if t.k != 'id':
            raise SyntaxError(f"{s.fname}: expected ident got {t.v!r} at {t.pos}")
        return t.v

    def name(s):
        parts = []
        if s.accept('.'):
            parts.append('')
        parts.append(s.ident())
        while s.at('.') and s.peek(1).k == 'id':
            s.next()
            parts.append(s.ident())
        return '.'.join(parts)

    # ---------------- stored definition
    def stored_definition(s):
        within = None
        if s.accept('within'):
            within = '' if s.at(';') else s.name()
            s.expect(';')
        classes = []
        while s.peek().k != 'eof':
            s.accept('final')
            classes.append(s.class_definition())
            s.expect(';')
        return within, classes

    def class_definition(s):
        enc = s.accept('encapsulated')
        partial = s.accept('partial')
        kind = s.class_prefixes()
        c = s.class_specifier(kind)
        c.partial = partial
        c.encapsulated = enc
        return c

    def class_prefixes(s):
        if s.accept('expandable'):
            s.expect('connector')
            return 'connector'
        s.accept('pure') or s.accept('impure')
        if s.accept('operator'):
            if s.accept('record'):
                return 'record'
            if s.accept('function'):
                return 'function'
            return 'operator'
        t = s.next()
        if t.v in ('class', 'model', 'record', 'block', 'connector', 'type', 'package', 'function'):
            return t.v
        raise SyntaxError(f"{s.fname}: bad class prefix {t.v!r} at {t.pos}")

    def class_specifier(s, kind):
        c = Node(kind=kind, elements=[], eqs=[], ieqs=[], algs=[], ialgs=[], ext=None)
        if s.accept('extends'):
            c.name = s.ident()
            mod = s.class_modification() if s.at('(') else None
            c.elements.append(Node(el='extends', base=c.name, mod=mod, redeclare_ext=True))
            s.string_comment()
            s.composition(c)
            s.expect('end')
            s.ident()
            return c
        c.name = s.ident()
        if s.accept('='):
            if s.accept('enumeration'):
                s.expect('(')
                lits = []
                if s.accept(':'):
                    lits = None
                else:
                    while not s.at(')'):
                        lits.append(s.ident())
                        s.comment()
                        s.accept(',')
                s.expect(')')
                s.comment()
                c.enum = lits
                return c
            if s.at('der') and s.peek(1).v == '(':
                s.next()
                s.expect('(')
                fn = s.name()
                vs = []
                while s.accept(','):
                    vs.append(s.ident())
                s.expect(')')
                s.comment()
                c.derfunc = (fn, vs)
                return c
            pref = s.type_prefix()
            base = s.name()
            subs = s.array_subscripts() if s.at('[') else None
            mod = s.class_modification() if s.at('(') else None
            s.comment()
            c.short = Node(base=base, prefix=pref, subs=subs, mod=mod)
            return c
        s.string_comment()
        s.composition(c)
        s.expect('end')
        s.ident()
        return c

    def string_comment(s):
        if s.peek().k == 'str':
            s.next()
            while s.accept('+'):
                s.next()

    def comment(s):
        s.string_comment()
        if s.accept('annotation'):
            return s.class_modification()
        return None

    def composition(s, c):
        vis = 'public'
        while True:
            if s.at('public'):
                s.next(); vis = 'public'; continue
            if s.at('protected'):
                s.next(); vis = 'protected'; continue
            if s.at('initial') and s.peek(1).v in ('equation', 'algorithm'):
                s.next()
                if s.accept('equation'):
                    while not s.section_end():
                        c.ieqs.append(s.equation()); s.expect(';')
                else:
                    s.next()
                    alg = []
                    while not s.section_end():
                        alg.append(s.statement()); s.expect(';')
                    c.ialgs.append(alg)
                continue
            if s.accept('equation'):
                while not s.section_end():
                    c.eqs.append(s.equation()); s.expect(';')
                continue
            if s.accept('algorithm'):
                alg = []
                while not s.section_end():
                    alg.append(s.statement()); s.expect(';')
                c.algs.append(alg)
                continue
            if s.accept('external'):
                lang = None
                if s.peek().k == 'str':
                    lang = s.next().v
                ext = Node(lang=lang, fname=None, args=None, out=None)
                if s.peek().k == 'id':
                    save = s.i
                    cr = s.component_reference()
                    if s.accept('='):
                        ext.out = cr
                        ext.fname = s.ident()
                    else:
                        s.i = save
                        ext.fname = s.ident()
                    s.expect('(')
                    ext.args = []
                    while not s.at(')'):
                        ext.args.append(s.expression()); s.accept(',')
                    s.expect(')')
                if s.accept('annotation'):
                    ext.ann = s.class_modification()
                s.expect(';')
                c.ext = ext
                continue
            if s.at('annotation'):
                s.next(); c.ann = s.class_modification(); s.expect(';'); continue
            if s.at('end'):
                return
            el = s.element()
            el.vis = vis
            c.elements.extend(el.pop('list') if 'list' in el else [el])
            s.expect(';')

    def section_end(s):
        t = s.peek()
        return t.k == 'kw' and t.v in ('public', 'protected', 'equation', 'algorithm', 'external', 'end', 'annotation') or \
            (t.v == 'initial' and s.peek(1).v in ('equation', 'algorithm'))

    def element(s):
        if s.accept('import'):
            # import A.B.C; import X = A.B; import A.B.*; import A.B.{c,d};
            if s.peek().k == 'id' and s.peek(1).v == '=':
                alias = s.ident(); s.next()
                return Node(el='import', alias=alias, path=s.name(), cmt=s.comment())
            parts = [s.ident()]
            kind = 'qual'
            names = None
            while s.accept('.'):
                if s.accept('*'):
                    kind = 'unqual'; break
                if s.accept('{'):
                    names = []
                    while not s.at('}'):
                        names.append(s.ident()); s.accept(',')
                    s.expect('}'); kind = 'multi'; break
                parts.append(s.ident())
            s.comment()
            return Node(el='import', kind=kind, path='.'.join(parts), names=names)
        if s.accept('extends'):
            base = s.name()
            mod = s.class_modification() if s.at('(') else None
            ann = s.comment()
            return Node(el='extends', base=base, mod=mod)
        redeclare = s.accept('redeclare')
        final = s.accept('final')
        inner = s.accept('inner')
        outer = s.accept('outer')
        replaceable = s.accept('replaceable')
        if s.peek().v in ('class', 'model', 'record', 'block', 'connector', 'type', 'package', 'function',
                          'encapsulated', 'partial', 'expandable', 'operator', 'pure', 'impure') and s.peek().k == 'kw':
            c = s.class_definition()
            if replaceable and s.accept('constrainedby'):
                s.name()
                if s.at('('): s.class_modification()
                s.comment()
            el = Node(el='class', cls=c, redeclare=redeclare, final=final, replaceable=replaceable)
            return el
        cc = s.component_clause()
        if replaceable and s.accept('constrainedby'):
            s.name()
            if s.at('('): s.class_modification()
            s.comment()
        for e in cc:
            e.update(redeclare=redeclare, final=final, inner=inner, outer=outer, replaceable=replaceable)
        return Node(list=cc)

    def type_prefix(s):
        p = {}
        while True:
            t = s.peek()
            if t.k == 'kw' and t.v in ('flow', 'stream'):
                p['flow'] = t.v; s.next()
            elif t.k == 'kw' and t.v in ('discrete', 'parameter', 'constant'):
                p['var'] = t.v; s.next()
            elif t.k == 'kw' and t.v in ('input', 'output'):
                p['io'] = t.v; s.next()
            else:
                return p

    def component_clause(s, single=False):
        pref = s.type_prefix()
        tname = s.name()
        tsubs = s.array_subscripts() if s.at('[') else None
        out = []
        while True:
            nm = s.ident()
            subs = s.array_subscripts() if s.at('[') else None
            mod = s.modification() if s.at('(') or s.at('=') or s.at(':=') else None
            cond = None
            if s.accept('if'):
                cond = s.expression()
            s.comment()
            out.append(Node(el='comp', name=nm, type=tname, prefix=pref, tsubs=tsubs, subs=subs, mod=mod, cond=cond))
            if single or not s.accept(','):
                return out

    def array_subscripts(s):
        s.expect('[')
        subs = []
        while True:
            if s.accept(':'):
                subs.append(('colon',))
            else:
                subs.append(s.expression())
            if not s.accept(','):
                break
        s.expect(']')
        return subs

    def modification(s):
        m = Node(args=[], value=None)
        if s.at('('):
            m.args = s.class_modification()
        if s.accept('=') or s.accept(':='):
            if s.at('break'):
                s.next(); m.value = ('break',)
            else:
                m.value = s.expression()
        return m

    def class_modification(s):
        s.expect('(')
        args = []
        while not s.at(')'):
            args.append(s.argument())
            if not s.accept(','):
                break
        s.expect(')')
        return args

    def argument(s):
        if s.accept('redeclare'):
            each = s.accept('each')
            final = s.accept('final')
            repl = s.accept('replaceable')
            if s.peek().k == 'kw' and s.peek().v in ('class', 'model', 'record', 'block', 'connector', 'type', 'package', 'function', 'partial', 'encapsulated', 'expandable', 'operator'):
                c = s.class_definition()
                if s.accept('constrainedby'):
                    s.name()
                    if s.at('('): s.class_modification()
                    s.comment()
                return Node(kind='redecl_class', name=c.name, cls=c, each=each)
            cc = s.component_clause(single=True)[0]
            if s.accept('constrainedby'):
                s.name()
                if s.at('('): s.class_modification()
                s.comment()
            return Node(kind='redecl_comp', name=cc.name, comp=cc, each=each)
        each = s.accept('each')
        final = s.accept('final')
        if s.accept('replaceable'):
            if s.peek().k == 'kw':
                c = s.class_definition()
                if s.accept('constrainedby'):
                    s.name()
                    if s.at('('): s.class_modification()
                    s.comment()
                return Node(kind='redecl_class', name=c.name, cls=c, each=each)
            cc = s.component_clause(single=True)[0]
            if s.accept('constrainedby'):
                s.name()
                if s.at('('): s.class_modification()
                s.comment()
            return Node(kind='redecl_comp', name=cc.name, comp=cc, each=each)
        nm = s.name()
        mod = s.modification() if s.at('(') or s.at('=') or s.at(':=') else None
        s.string_comment()
        return Node(kind='mod', name=nm, mod=mod, each=each, final=final)

    # ---------------- equations & statements
    def equation(s):
        if s.accept('if'):
            branches = []
            cond = s.expression(); s.expect('then')
            body = s.eq_list(('elseif', 'else', 'end'))
            branches.append((cond, body))
            while s.accept('elseif'):
                cond = s.expression(); s.expect('then')
                branches.append((cond, s.eq_list(('elseif', 'else', 'end'))))
            els = []
            if s.accept('else'):
                els = s.eq_list(('end',))
            s.expect('end'); s.expect('if')
            s.comment()
            return ('if', branches, els)
        if s.accept('for'):
            idx = s.for_indices()
            s.expect('loop')
            body = s.eq_list(('end',))
            s.expect('end'); s.expect('for'); s.comment()
            return ('for', idx, body)
        if s.accept('when'):
            branches = []
            cond = s.expression(); s.expect('then')
            branches.append((cond, s.eq_list(('elsewhen', 'end'))))
            while s.accept('elsewhen'):
                cond = s.expression(); s.expect('then')
                branches.append((cond, s.eq_list(('elsewhen', 'end'))))
            s.expect('end'); s.expect('when'); s.comment()
            return ('when', branches)
        if s.accept('connect'):
            s.expect('(')
            a = s.component_reference(); s.expect(',')
            b = s.component_reference(); s.expect(')')
            s.comment()
            return ('connect', a, b)
        lhs = s.simple_expression()
        if s.accept('='):
            rhs = s.expression()
            s.comment()
            return ('eq', lhs, rhs)
        s.comment()
        return ('call', lhs)

    def eq_list(s, ends):
        out = []
        while not (s.peek().k == 'kw' and s.peek().v in ends):
            out.append(s.equation()); s.expect(';')
        return out

    def for_indices(s):
        idx = []
        while True:
            nm = s.ident()
            rng = None
            if s.accept('in'):
                rng = s.expression()
            idx.append((nm, rng))
            if not s.accept(','):
                return idx

    def statement(s):
        if s.accept('if'):
            branches = []
            cond = s.expression(); s.expect('then')
            branches.append((cond, s.st_list(('elseif', 'else', 'end'))))
            while s.accept('elseif'):
                cond = s.expression(); s.expect('then')
                branches.append((cond, s.st_list(('elseif', 'else', 'end'))))
            els = []
            if s.accept('else'):
                els = s.st_list(('end',))
            s.expect('end'); s.expect('if'); s.comment()
            return ('if', branches, els)
        if s.accept('for'):
            idx = s.for_indices(); s.expect('loop')
            body = s.st_list(('end',))
            s.expect('end'); s.expect('for'); s.comment()
            return ('for', idx, body)
        if s.accept('while'):
            cond = s.expression(); s.expect('loop')
            body = s.st_list(('end',))
            s.expect('end'); s.expect('while'); s.comment()
            return ('while', cond, body)
        if s.accept('when'):
            branches = []
            cond = s.expression(); s.expect('then')
            branches.append((cond, s.st_list(('elsewhen', 'end'))))
            while s.accept('elsewhen'):
                cond = s.expression(); s.expect('then')
                branches.append((cond, s.st_list(('elsewhen', 'end'))))
            s.expect('end'); s.expect('when'); s.comment()
            return ('when', branches)
        if s.accept('break'):
            s.comment(); return ('break',)
        if s.accept('return'):
            s.comment(); return ('return',)
        if s.at('('):
            s.next()
            outs = []
            while not s.at(')'):
                if s.at(','):
                    outs.append(None)
                else:
                    outs.append(s.expression())
                if not s.accept(','):
                    break
            s.expect(')')
            s.expect(':=')
            rhs = s.expression()
            s.comment()
            return ('massign', outs, rhs)
        lhs = s.primary()
        if s.accept(':='):
            rhs = s.expression()
            s.comment()
            return ('assign', lhs, rhs)
        s.comment()
        return ('call', lhs)

    def st_list(s, ends):
        out = []
        while not (s.peek().k == 'kw' and s.peek().v in ends):
            out.append(s.statement()); s.expect(';')
        return out

    # ---------------- expressions
    def expression(s):
        if s.accept('if'):
            c = s.expression(); s.expect('then')
            a = s.expression()
            branches = [(c, a)]
            while s.accept('elseif'):
                c = s.expression(); s.expect('then')
                branches.append((c, s.expression()))
            s.expect('else')
            e = s.expression()
            for c, a in reversed(branches):
                e = ('if', c, a, e)
            return e
        return s.simple_expression()

    def simple_expression(s):
        a = s.logical_expression()
        if s.accept(':'):
            b = s.logical_expression()
            if s.accept(':'):
                c = s.logical_expression()
                return ('range', a, b, c)
            return ('range', a, None, b)
        return a

    def logical_expression(s):
        a = s.logical_term()
        while s.accept('or'):
            a = ('or', a, s.logical_term())
        return a

    def logical_term(s):
        a = s.logical_factor()
        while s.accept('and'):
            a = ('and', a, s.logical_factor())
        return a

    def logical_factor(s):
        if s.accept('not'):
            return ('not', s.relation())
        return s.relation()

    def relation(s):
        a = s.arith()
        t = s.peek()
        if t.k == 'op' and t.v in ('<', '<=', '>', '>=', '==', '<>'):
            s.next()
            return (t.v, a, s.arith())
        return a

    def arith(s):
        t = s.peek()
        if t.k == 'op' and t.v in ('+', '-', '.+', '.-'):
            s.next()
            a = s.term()
            if t.v in ('-', '.-'):
                a = ('neg', a)
        else:
            a = s.term()
        while True:
            t = s.peek()
            if t.k == 'op' and t.v in ('+', '-', '.+', '.-'):
                s.next()
                a = (t.v.lstrip('.') if len(t.v) == 2 else t.v, a, s.term()) if t.v in ('+', '-') else ('e' + t.v[1], a, s.term())
            else:
                return a

    def term(s):
        a = s.factor()
        while True:
            t = s.peek()
            if t.k == 'op' and t.v in ('*', '/', '.*', './'):
                s.next()
                op = t.v if len(t.v) == 1 else 'e' + t.v[1]
                a = (op, a, s.factor())
            else:
                return a

    def factor(s):
        a = s.primary()
        t = s.peek()
        if t.k == 'op' and t.v in ('^', '.^'):
            s.next()
            op = '^' if t.v == '^' else 'e^'
            b = s.primary()
            return (op, a, b)
        return a

    def primary(s):
        t = s.peek()
        if t.k == 'num':
            s.next()
            v = t.v
            if re.fullmatch(r'\d+', v):
                return ('int', int(v))
            return ('real', float(v))
        if t.k == 'str':
            s.next()
            v = t.v[1:-1]
            return ('str', bytes(v, 'utf-8').decode('unicode_escape', errors='ignore'))
        if t.k == 'kw':
            if t.v in ('true', 'false'):
                s.next(); return ('bool', t.v == 'true')
            if t.v in ('der', 'initial', 'pure') and s.peek(1).v == '(':
                s.next()
                return ('call', t.v, s.function_call_args())
            if t.v == 'end':
                s.next(); return ('end',)
        if t.k == 'op':
            if t.v == '(':
                s.next()
                items = []
                while not s.at(')'):
                    if s.at(','):
                        items.append(None)
                    else:
                        items.append(s.expression())
                    if not s.accept(','):
                        break
                s.expect(')')
                e = items[0] if len(items) == 1 else ('tuple', items)
                if s.at('[') or s.at('.'):
                    pass
                return e
            if t.v == '[':
                s.next()
                rows = []
                row = []
                while True:
                    row.append(s.expression())
                    if s.accept(','):
                        continue
                    rows.append(row); row = []
                    if s.accept(';'):
                        continue
                    break
                s.expect(']')
                return ('matrix', rows)
            if t.v == '{':
                s.next()
                if s.at('}'):
                    s.next(); return ('array', [])
                first = s.function_argument()
                if s.accept('for'):
                    idx = s.for_indices()
                    s.expect('}')
                    return ('arrcomp', first, idx)
                items = [first]
                while s.accept(','):
                    items.append(s.function_argument())
                s.expect('}')
                return ('array', items)
            if t.v == '.' and s.peek(1).k == 'id':
                pass
        if t.k == 'id' or (t.k == 'op' and t.v == '.'):
            cr = s.component_reference()
            if s.at('('):
                return ('call', cr_to_name(cr), s.function_call_args())
            return ('ref', cr)
        raise SyntaxError(f"{s.fname}: unexpected {t.v!r} at {t.pos}")

    def component_reference(s):
        parts = []
        if s.accept('.'):
            pass
        while True:
            nm = s.ident()
            subs = s.array_subscripts() if s.at('[') else None
            parts.append((nm, subs))
            if s.at('.') and s.peek(1).k == 'id':
                s.next(); continue
            return tuple(parts)

    def function_argument(s):
        if s.at('function'):
            s.next()
            fn = s.name()
            s.expect('(')
            args = []
            while not s.at(')'):
                nm = s.ident(); s.expect('=')
                args.append((nm, s.expression())); s.accept(',')
            s.expect(')')
            return ('funcarg', fn, args)
        return s.expression()

    def function_call_args(s):
        s.expect('(')
        pos = []
        named = []
        if s.at(')'):
            s.next(); return (pos, named)
        while True:
            if s.peek().k == 'id' and s.peek(1).v == '=' and s.peek(1).k == 'op':
                nm = s.ident(); s.next()
                named.append((nm, s.function_argument()))
            else:
                a = s.function_argument()
                if s.accept('for'):
                    idx = s.for_indices()
                    pos.append(('arrcomp', a, idx))
                    s.expect(')')
                    return (pos, named, 'reduction')
                pos.append(a)
            if not s.accept(','):
                break
        s.expect(')')
        return (pos, named)


def cr_to_name(cr):
    if any(sub for _, sub in cr):
        return cr
    return '.'.join(n for n, _ in cr)


def parse_file(path):
    src = open(path, encoding='utf-8', errors='replace').read()
    return Parser(src, path).stored_definition()


if __name__ == '__main__':
    import sys, glob, time
    t0 = time.time()
    files = glob.glob(sys.argv[1] + '/**/*.mo', recursive=True)
    bad = 0
    for f in files:
        try:
            parse_file(f)
        except Exception as e:
            bad += 1
            if bad < 15:
                print(e)
    print(len(files), 'files', bad, 'failed', time.time() - t0, 's')
