import re
REGS = set(['zero','ra','sp','gp','tp','fp'] + ['t%d' % i for i in range(7)] + ['s%d' % i for i in range(12)] + ['a%d' % i for i in range(8)])
TOK = re.compile(r'[a-z][a-z0-9]*')
NODST = ('sb', 'sh', 'sw', 'sd', 'beq', 'bne', 'blt', 'bge', 'bltu', 'bgeu', 'beqz', 'bnez', 'blez', 'bgez', 'bltz', 'bgtz', 'j', 'jr', 'ret', 'ecall', 'nop', 'fence')
DEF = dict(lat_alu=1, lat_mul=3, lat_div=20, l1=4, l2=40, dr_hit=110, dr_miss=150, ifetch_l2=30, ifetch_d=150,
           mp_pen=8, btb_pen=3, fe_depth=5, rob=192, mshr=4, width=8, lq=32, sq=32)

def parse(tr):
    pcs, ops, mn, addrs, ilev, dlev, mpf, lines = tr
    N = len(pcs)
    dst = [None] * N; srcs = [()] * N
    for i in range(N):
        p = lines[i].split(' : ')[1]
        sp = p.split(' ', 1)
        m = sp[0]
        regs = [t for t in TOK.findall(sp[1])] if len(sp) > 1 else []
        regs = [r for r in regs if r in REGS]
        if m in NODST or m.startswith('b'):
            srcs[i] = tuple(r for r in regs if r != 'zero')
        else:
            if regs:
                dst[i] = regs[0] if regs[0] != 'zero' else None
                srcs[i] = tuple(r for r in regs[1:] if r != 'zero')
    return dst, srcs

def simulate(tr, P=DEF, dstsrc=None):
    pcs, ops, mn, addrs, ilev, dlev, mpf, lines = tr
    N = len(pcs)
    dst, srcs = dstsrc or parse(tr)
    ready = {}
    commit = [0] * N
    fetch_c = 0; fetch_n = 0; redirect = 0
    divfree = 0
    lw = P['width']; rob = P['rob']
    linefill = {}
    lastc = 0
    ldq = []; stq = []; mshr = []
    st_ = {'mshrhit': 0}
    for i in range(N):
        # fetch
        fc = max(fetch_c, redirect)
        if fc != fetch_c: fetch_c = fc; fetch_n = 0
        il = ilev[i]
        if il:
            fetch_c += P['ifetch_l2'] if il == 2 else P['ifetch_d']; fetch_n = 0
        if fetch_n >= lw:
            fetch_c += 1; fetch_n = 0
        f = fetch_c; fetch_n += 1
        nxt_taken = (i + 1 < N and pcs[i + 1] != pcs[i] + 4)
        if nxt_taken:
            fetch_c += 1; fetch_n = 0
        # dispatch
        d = f + P['fe_depth']
        if i >= rob: d = max(d, commit[i - rob])
        op = ops[i]
        if op == 'MemRead':
            if len(ldq) >= P['lq']: d = max(d, ldq[-P['lq']])
        elif op == 'MemWrite':
            if len(stq) >= P['sq']: d = max(d, stq[-P['sq']])
        r = d + 1
        for s in srcs[i]:
            t = ready.get(s, 0)
            if t > r: r = t
        if op == 'IntMult': lat = P['lat_mul']
        elif op == 'IntDiv':
            r = max(r, divfree); lat = P['lat_div']; divfree = r + lat
        elif op == 'MemRead':
            a = addrs[i]; dl = a >> 6 if a is not None else 0
            lv = dlev[i]
            if lv == 0:
                lat = P['l1']
                lf = linefill.get(dl)
                if lf is not None and lf > r:
                    st_['mshrhit'] += 1
                    if lf > r + lat: lat = lf - r
            else:
                lat = P['l2'] if lv == 2 else (P['dr_hit'] if lv == 3 else P['dr_miss'])
                mshr.sort()
                if len(mshr) >= P['mshr']:
                    st = max(r, mshr[-P['mshr']])
                else: st = r
                lat += st - r
                linefill[dl] = r + lat
                mshr.append(r + lat)
                if len(mshr) > 16: del mshr[:8]
        elif op == 'MemWrite':
            lat = 1
            a = addrs[i]
            if a is not None and not dlev[i]:
                lf = linefill.get(a >> 6)
                if lf is not None and lf > r: st_['mshrhit'] += 1
            if a is not None and dlev[i]:
                lv = dlev[i]
                l = (P['l2'] if lv == 2 else (P['dr_hit'] if lv == 3 else P['dr_miss']))
                mshr.sort()
                st = max(r, mshr[-P['mshr']]) if len(mshr) >= P['mshr'] else r
                linefill[a >> 6] = st + l
                mshr.append(st + l)
                if len(mshr) > 16: del mshr[:8]
        else: lat = P['lat_alu']
        c = r + lat
        if dst[i]: ready[dst[i]] = c
        if mpf[i] == 1:
            redirect = max(redirect, c + P['mp_pen'])
        elif mpf[i] == 2:
            redirect = max(redirect, f + P['btb_pen'])
        cm = max(c + 1, lastc)
        if i >= lw and commit[i - lw] >= cm: cm = commit[i - lw] + 1
        commit[i] = cm; lastc = cm
        if op == 'MemRead': ldq.append(cm)
        elif op == 'MemWrite': stq.append(cm)
    simulate.stats = st_
    return commit
