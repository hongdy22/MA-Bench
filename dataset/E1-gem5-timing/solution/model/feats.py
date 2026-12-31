import gzip, os, sys

class Cache:
    def __init__(s, size, assoc, line=64):
        s.nsets = size // (line * assoc); s.assoc = assoc; s.sh = line.bit_length() - 1
        s.sets = [[] for _ in range(s.nsets)]
    def access(s, addr):
        ln = addr >> s.sh; st = s.sets[ln % s.nsets]
        if ln in st:
            st.remove(ln); st.append(ln); return True
        st.append(ln)
        if len(st) > s.assoc: st.pop(0)
        return False

def sat(v, inc, mx):
    return min(v + 1, mx) if inc else max(v - 1, 0)

def bss(d):
    import struct
    b = open(os.path.join(d, 'program.elf'), 'rb').read()
    phoff = struct.unpack_from('<Q', b, 32)[0]; phes, phn = struct.unpack_from('<HH', b, 54)
    m = 0
    for i in range(phn):
        o = phoff + i * phes
        t, fl, off, va, pa, fs, ms = struct.unpack_from('<IIQQQQQ', b, o)
        if t == 1 and va >= 0x200000: m = max(m, ms)
    return m

def extract(d):
    lines = gzip.open(os.path.join(d, 'trace.txt.gz'), 'rt').read().split('\n')
    pcs = []; ops = []; addrs = []; mn = []
    for l in lines:
        if not l: continue
        p = l.split(' : ')
        pcs.append(int(p[0], 16)); ops.append(p[2].strip())
        a = None
        if len(p) > 3 and 'A=' in p[3]:
            a = int(p[3].split('A=')[1].split()[0], 16)
        addrs.append(a); mn.append(p[1].split(' ', 1)[0])
    N = len(pcs)
    l1d = Cache(65536, 2); l1i = Cache(32768, 2); l2 = Cache(2 * 1024 * 1024, 8)
    f = dict(N=N, ld=0, st=0, br=0, taken=0, jmp=0, mul=0, div=0, l1dm=0, l1im=0, l2m=0, l2dm=0, rowhit=0, mp=0, btbm=0)
    # tournament predictor
    lhist = [0] * 2048; lctr = [1] * 2048; gctr = [1] * 8192; cctr = [1] * 8192; ghist = 0
    btb = {}
    openrow = {}
    lastiline = -1
    ilev = [0] * N; dlev = [0] * N; mpf = [0] * N
    missat = {}; ulines = set(); WS = (16, 32, 64, 128, 192, 256, 400)
    for W in WS: f['mh%d' % W] = 0
    def l2acc(a, isd):
        if l2.access(a): return 2
        if True:
            f['l2m'] += 1
            if isd: f['l2dm'] += 1
            # DRAM: RoRaBaCoCh, 8KiB rows, 8 banks, 2 ranks
            col = a >> 13; bank = col & 7; rank = (col >> 3) & 1; row = col >> 4
            k = (rank, bank)
            hit = openrow.get(k) == row
            if hit: f['rowhit'] += 1
            openrow[k] = row
            return 3 if hit else 4
    for i in range(N):
        pc = pcs[i]; op = ops[i]
        il = pc >> 6
        if il != lastiline:
            lastiline = il
            if not l1i.access(pc):
                f['l1im'] += 1; ilev[i] = l2acc(pc, False)
        a = addrs[i]
        if a is not None:
            if op == 'MemRead': f['ld'] += 1
            else: f['st'] += 1
            dl = a >> 6
            if not l1d.access(a):
                f['l1dm'] += 1; dlev[i] = l2acc(a, True)
                missat[dl] = i
            else:
                mi = missat.get(dl)
                if mi is not None:
                    dd = i - mi
                    for W in WS:
                        if dd < W: f['mh%d' % W] += 1
            ulines.add(dl)
        if op == 'IntMult': f['mul'] += 1
        elif op == 'IntDiv': f['div'] += 1
        m = mn[i]
        nxt = pcs[i + 1] if i + 1 < N else pc + 4
        if m[0] == 'b':
            f['br'] += 1
            t = nxt != pc + 4
            if t: f['taken'] += 1
            li = (pc >> 2) & 2047; lh = lhist[li]
            lp = lctr[lh & 2047] >= 2
            gi = ghist & 8191
            gp = gctr[gi] >= 2
            ch = cctr[gi] >= 2
            pred = gp if ch else lp
            if pred != t: f['mp'] += 1; mpf[i] = 1
            if lp != gp: cctr[gi] = sat(cctr[gi], gp == t, 3)
            lctr[lh & 2047] = sat(lctr[lh & 2047], t, 3)
            gctr[gi] = sat(gctr[gi], t, 3)
            lhist[li] = ((lh << 1) | t) & 2047
            ghist = ((ghist << 1) | t) & 0xffffffff
            if t:
                if btb.get((pc >> 2) & 4095) != pc: f['btbm'] += 1; mpf[i] = mpf[i] or 2
                btb[(pc >> 2) & 4095] = pc
        elif m in ('jal', 'jalr', 'j', 'jr', 'ret', 'call'):
            f['jmp'] += 1
            if btb.get((pc >> 2) & 4095) != pc: f['btbm'] += 1; mpf[i] = 2
            btb[(pc >> 2) & 4095] = pc
    f['ulines'] = len(ulines)
    f['bss'] = bss(d)
    f['span'] = (max(ulines) - min(ulines)) * 64 if ulines else 0
    f['ucode'] = len(set(p >> 6 for p in pcs))
    f['_tr'] = (pcs, ops, mn, addrs, ilev, dlev, mpf, lines)
    return f

if __name__ == '__main__':
    import json
    print(json.dumps(extract(sys.argv[1])))
