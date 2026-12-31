#!/usr/bin/env python3
"""Build-stage only: generate the public training corpus with the pinned gem5, then check it is
bit-identical to the corpus every measurement in this task was made on.

usage: make_public.py OUTDIR PINNED_DIGEST
Writes OUTDIR/scenarios/<name>/{program.elf,program.lst,trace.txt.gz,commit_cycles.txt.gz,
gem5_stats.txt,expected.json} and OUTDIR/gem5_config.ini. Exit 1 on any mismatch.
"""
import hashlib, json, os, re, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scenario_gen as sg  # noqa: E402

PUBLIC = {'cache': (0, 30), 'core': (0, 30), 'dram': (0, 30), 'frontend': (0, 30)}


def main(outdir, pinned):
    scen = os.path.join(outdir, 'scenarios')
    os.makedirs(scen)
    expected = {}
    for fam, (lo, count) in PUBLIC.items():
        exp, meta = sg.build(scen, fam, list(range(lo, lo + 100 * count)), count, True, os.cpu_count())
        expected.update(exp)
        print(fam, len(exp), 'rejected', meta['rejected'], flush=True)
    digest = hashlib.sha256(json.dumps(expected, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    print('public corpus digest', digest)
    if digest != pinned:
        print('MISMATCH: expected', pinned, file=sys.stderr)
        return 1
    # gem5's own parameter dump for this exact configuration, paths neutralised.
    with tempfile.TemporaryDirectory() as od:
        subprocess.run([f'{sg.GEM5_ROOT}/build/RISCV/gem5.opt', '-q', f'--outdir={od}',
                        f'{sg.GEM5_ROOT}/configs/deprecated/example/se.py', f'--cpu-type={sg.CPU_TYPE}',
                        '--caches', '--l2cache', f'--cmd={scen}/core_000a/program.elf'],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=od)
        ini = open(os.path.join(od, 'config.ini')).read()
    ini = ini.replace(f'{scen}/core_000a/program.elf', 'program.elf').replace(od + '/', 'm5out/').replace(od, 'm5out')
    with open(os.path.join(outdir, 'gem5_config.ini'), 'w') as f:
        f.write(ini)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1], sys.argv[2]))
