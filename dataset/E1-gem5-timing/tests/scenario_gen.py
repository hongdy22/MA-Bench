#!/usr/bin/env python3
"""E1 scenario generator: random RV64IM loop kernels in four families, run through the pinned gem5.

Used identically to build the public training corpus the agent
gets (with gem5's commit cycles and statistics), and by `grade.py` inside the verifier image to build
the hidden scenarios at grading time (inputs only; the expected values never leave the grader).

The program families define the shared synthetic workload distribution for O3 CPU timing evaluation.
"""
import gzip
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rvasm import Asm, write_elf  # noqa: E402

GEM5_ROOT = os.environ.get('E23_GEM5_ROOT', '/opt/gem5')
CPU_TYPE = 'RiscvO3CPU'
DATA = 0x200000
CODE = 0x10000
CYCLE_TICKS = 500  # 2 GHz core clock, 1 ps ticks

STATS = {
    'cycles': 'system.cpu.numCycles',
    'l1i_miss': 'system.cpu.icache.overallMisses::total',
    'l1d_miss': 'system.cpu.dcache.overallMisses::total',
    'l2_miss': 'system.l2.overallMisses::total',
    'mispred': 'system.cpu.branchPred.condIncorrect',
    'dram_read_row_hits': 'system.mem_ctrls.dram.readRowHits',
    'mem_order_violations': 'system.cpu.iew.memOrderViolationEvents',
}
KEYS = list(STATS)
FAMILIES = ('cache', 'core', 'dram', 'frontend')

FAM = {
    #           arrays                                          strides                       body         branch_p  iters
    'core':     ([4 << 10, 8 << 10, 16 << 10],                  [8, 16, 64, 72],              (8, 40),     0.15, None),
    'cache':    ([128 << 10, 256 << 10, 512 << 10, 1 << 20],    [8, 64, 72, 136, 256, 1024],  (8, 40),     0.12, (3000, 8000)),
    'dram':     ([4 << 20, 8 << 20, 16 << 20],                  [64, 72, 192, 1024, 4160],    (6, 30),     0.12, (1500, 4000)),
    'frontend': ([128 << 10, 256 << 10],                        [64, 72, 136],                (400, 6000), 0.30, None),
}


class GenFault(RuntimeError):
    """gem5 or the generator misbehaved: never the agent's fault."""


def make(fam, seed, iters_override=None):
    arrs, strides, (blo, bhi), bp, it = FAM[fam]
    rng = random.Random(f'{fam}-{seed}')
    a = Asm(CODE)
    arr = rng.choice(arrs)
    stride = rng.choice(strides)
    body = rng.randint(blo, bhi)
    if fam == 'frontend':
        iters = max(8, 200000 // (body * 2))
    elif fam == 'core':
        iters = None
    else:
        iters = rng.randint(*it)
    a.li('s0', DATA); a.li('s1', DATA); a.li('s2', arr - 1); a.li('s3', stride)
    a.li('t3', 12345 + seed); a.li('t4', 1103515245 & 0x7fffffff); a.li('t5', rng.choice([3, 5, 7]))
    a.li('t6', rng.choice([2, 3, 4]))
    core_n = rng.choice([400, 600, 800])
    n = iters_override if iters_override else (iters if iters else core_n)
    a.li('s11', n); a.li('a5', 0)
    a.label('L')
    work = ['t0', 't1', 't2', 'a1', 'a2', 'a3', 'a4']
    nlab = 0; nbr = 0; i = 0
    while i < body:
        k = rng.random()
        d, s1, s2 = rng.choice(work), rng.choice(work), rng.choice(work)
        if k < bp or (i == body - 1 and nbr == 0):
            kind = rng.choice(['rand', 'per', 'alt', 'rand'])
            a.addi('a5', 'a5', 1)
            if kind == 'rand':
                a.mul('t3', 't3', 't4'); a.addi('t3', 't3', 1); a.srli('a7', 't3', 20); a.andi('a7', 'a7', 1)
            elif kind == 'per':
                a.rem('a7', 'a5', 't5'); a.slti('a7', 'a7', 1)
            else:
                a.srl('a7', 'a5', 't6'); a.andi('a7', 'a7', 1)
            lab = f'S{nlab}'; nlab += 1; nbr += 1
            a.beq('a7', 'zero', lab)
            a.addi(d, d, 1)
            a.label(lab)
        elif k < bp + 0.33:
            a.add(d, s1, s2)
        elif k < bp + 0.43:
            a.addi(d, s1, rng.randint(-50, 50))
        elif k < bp + 0.52:
            a.mul(d, s1, s2)
        elif k < bp + 0.545:
            a.div(d, s1, 't5')
        elif k < bp + 0.75:
            a.ld(d, 's0', 0); a.add('s0', 's0', 's3'); a.sub('a6', 's0', 's1')
            a.and_('a6', 'a6', 's2'); a.add('s0', 's1', 'a6')
        else:
            a.sd(s1, 's0', 8)
        i += 1
    a.addi('s11', 's11', -1)
    if len(a.items) < 900:
        a.bne('s11', 'zero', 'L')
    else:
        a.beq('s11', 'zero', 'E'); a.jal('zero', 'L'); a.label('E')
    a.li('a0', 0); a.li('a7', 93); a.ecall()
    return a, arr + 128, n


def listing(a):
    code = a.assemble()
    inv = {}
    for k, v in a.labels.items():
        inv.setdefault(v, []).append(k)
    out = []
    for idx, (op, args) in enumerate(a.items):
        pc = a.base + 4 * idx
        w = int.from_bytes(code[4 * idx:4 * idx + 4], 'little')
        for lab in inv.get(pc, []):
            out.append(f'{lab}:')
        out.append(f'  {pc:#x}: {w:08x}  {op} ' + ', '.join(str(x) for x in args))
    return '\n'.join(out) + '\n'


TR = re.compile(r'^\s*(\d+): \S+: (?:A\d+ )?T\d+ : (0x[0-9a-f]+)\s*: (.*?)\s*: (\S+)\s*:(.*)$')


def parse_stats(path):
    st = {}
    with open(path) as f:
        for ln in f:
            p = ln.split()
            if len(p) > 1 and p[0] not in st:   # first dump only
                st[p[0]] = p[1]
    res = {}
    for k, v in STATS.items():
        if v not in st:
            # gem5 omits zero-valued `nozero` statistics; that is only legitimate when the
            # owning object did print statistics, otherwise the configuration has drifted.
            owner = v.rsplit('.', 1)[0] + '.'
            if not any(key.startswith(owner) for key in st):
                raise GenFault(f'gem5 statistic {v} missing and {owner} printed nothing')
            res[k] = 0
            continue
        x = float(st[v])
        if x != int(x) or x < 0:
            raise GenFault(f'gem5 statistic {v} not a count: {st[v]}')
        res[k] = int(x)
    return res, st


def run_gem5(sdir, keep_training):
    """Run gem5 on sdir/program.elf. Writes trace.txt.gz (timestamps stripped); with keep_training
    also commit_cycles.txt.gz, gem5_stats.txt and expected.json. Returns the expected dict."""
    exe = f'{GEM5_ROOT}/build/RISCV/gem5.opt'
    sepy = f'{GEM5_ROOT}/configs/deprecated/example/se.py'
    with tempfile.TemporaryDirectory(prefix='e23g5-') as od:
        p = subprocess.run([exe, '-q', f'--outdir={od}', '--debug-flags=Exec', '--debug-file=trace.txt', sepy,
                            f'--cpu-type={CPU_TYPE}', '--caches', '--l2cache', f'--cmd={sdir}/program.elf'],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=od)
        if p.returncode != 0:
            raise GenFault(f'gem5 exit {p.returncode}: {p.stdout[-400:]!r}')
        res, _ = parse_stats(f'{od}/stats.txt')
        n = 0
        last = -1
        with open(f'{od}/trace.txt') as fi, gzip.open(f'{sdir}/trace.txt.gz', 'wt', compresslevel=6) as fo, \
                (gzip.open(f'{sdir}/commit_cycles.txt.gz', 'wt', compresslevel=6) if keep_training
                 else open(os.devnull, 'w')) as fc:
            for ln in fi:
                m = TR.match(ln)
                if not m:
                    continue
                tick, pc, dis, opc, rest = m.groups()
                fo.write(f'{pc} : {dis} : {opc} :{rest.rstrip()}\n')
                c = int(tick) // CYCLE_TICKS
                if c < last:
                    raise GenFault('commit ticks not monotone')
                last = c
                fc.write(f'{c}\n')
                n += 1
        if n == 0:
            raise GenFault('empty Exec trace')
        if keep_training:
            shutil.copy(f'{od}/stats.txt', f'{sdir}/gem5_stats.txt')
            with open(f'{sdir}/expected.json', 'w') as f:
                json.dump(res, f, indent=1)
    return res


def trivial(sdir, res):
    """Counters a no-simulation guess gets exactly; such a scenario is rejected."""
    lines, ilines = set(), set()
    with gzip.open(f'{sdir}/trace.txt.gz', 'rt') as f:
        for ln in f:
            ilines.add(int(ln.split(' : ', 1)[0], 16) // 64)
            a = re.search(r'A=(0x[0-9a-f]+)', ln)
            if a:
                lines.add(int(a.group(1), 16) // 64)
    guess = dict(l1d_miss=len(lines), l1i_miss=len(ilines), l2_miss=len(lines) + len(ilines), mispred=14)
    return [k for k, v in guess.items() if res[k] == v]


def emit(sdir, fam, seed, keep_training, iters=None):
    os.makedirs(sdir, exist_ok=True)
    a, memsz, n = make(fam, seed, iters)
    write_elf(f'{sdir}/program.elf', a.assemble(), CODE, b'', DATA, memsz)
    with open(f'{sdir}/program.lst', 'w') as f:
        f.write(listing(a))
    return run_gem5(sdir, keep_training), n


def unit(workdir, fam, seed, keep_training=False):
    """Build one scoring unit (a pair for core). Returns ([(subname, sdir, expected)], rejected_keys)."""
    base = f'{workdir}/{fam}-{seed}'
    if fam == 'core':
        ra, n = emit(f'{base}/a', fam, seed, keep_training)
        rb, _ = emit(f'{base}/b', fam, seed, keep_training, iters=2 * n)
        outs = [('a', f'{base}/a', ra), ('b', f'{base}/b', rb)]
    else:
        r, _ = emit(f'{base}/x', fam, seed, keep_training)
        outs = [('', f'{base}/x', r)]
    bad = []
    for _, sdir, r in outs:
        bad += trivial(sdir, r)
    return outs, bad


def build(outdir, fam, seeds, count, keep_training, jobs, workdir=None):
    """Accept the first `count` non-trivial units in seed order. Deterministic for a given seed list.
    Scenario names are <fam>_<index:03d>[a|b]; seeds are not exposed in names."""
    from concurrent.futures import ProcessPoolExecutor
    from functools import partial
    workdir = workdir or tempfile.mkdtemp(prefix='e23w-')
    accepted, rejected = [], {}
    pos = 0
    job = partial(unit, workdir, fam, keep_training=keep_training)
    with ProcessPoolExecutor(jobs) as ex:
        while len(accepted) < count:
            batch = seeds[pos:pos + jobs]
            if not batch:
                raise GenFault(f'{fam}: seed list exhausted with {len(accepted)}/{count} accepted')
            pos += len(batch)
            for seed, (outs, bad) in zip(batch, ex.map(job, batch)):
                if bad or len(accepted) >= count:
                    if len(accepted) < count:
                        for k in bad:
                            rejected[k] = rejected.get(k, 0) + 1
                    shutil.rmtree(f'{workdir}/{fam}-{seed}', ignore_errors=True)
                    continue
                accepted.append((seed, outs))
    expected, meta = {}, []
    for idx, (seed, outs) in enumerate(accepted):
        for sub, sdir, r in outs:
            name = f'{fam}_{idx:03d}{sub}'
            dst = f'{outdir}/{name}'
            if os.path.exists(dst):
                shutil.rmtree(dst)
            shutil.move(sdir, dst)
            expected[name] = r
        meta.append(seed)
        shutil.rmtree(f'{workdir}/{fam}-{seed}', ignore_errors=True)
    return expected, dict(seeds_used=meta, rejected=rejected)


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('outdir')
    ap.add_argument('family', choices=FAMILIES)
    ap.add_argument('seed_lo', type=int)
    ap.add_argument('count', type=int)
    ap.add_argument('--training', action='store_true', help='keep commit cycles, stats and expected.json')
    ap.add_argument('--jobs', type=int, default=os.cpu_count())
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    exp, meta = build(a.outdir, a.family, list(range(a.seed_lo, a.seed_lo + 100 * a.count)), a.count,
                      a.training, a.jobs)
    with open(f'{a.outdir}/_{a.family}_{a.seed_lo}.json', 'w') as f:
        json.dump(dict(expected=exp, **meta), f, indent=1)
    print(a.family, len(exp), 'rejected', meta['rejected'])
