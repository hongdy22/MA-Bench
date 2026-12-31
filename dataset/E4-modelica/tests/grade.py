#!/usr/bin/env python3
"""MA-Bench E4 grader: a Modelica compiler + simulator, judged on the Modelica Standard Library.

Pipeline (verifier container, no network, run as root):
  1. load and digest-check the trusted data (model table, compliance pairs);
  2. run the submitted `simulate` on every MSL example model as an unprivileged user that cannot
     read the reference results, this directory or the compliance originals;
  3. compare each result with the MSL reference result (ReferenceResults/ of MSL commit 4c40388,
     shipped only in this image) with the csv-compare tube (csvcompare.py, a statement-level port);
  4. run the compliance pairs (two phases, sandbox state wiped in between);
  5. reward = mean of six equally weighted families: the pass rate of each MSL tier T1..T5 and
     the compliance pair score (equal family weights).

Exit status is 0 whenever reward.json was written.
"""
import argparse
import bisect
import csv
import hashlib
import io
import json
import math
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import csvcompare  # noqa: E402
from tiers import TIER_NAMES  # noqa: E402

DATA = os.path.join(HERE, 'data')
MSL_DIR = os.environ.get('E4_MSL_DIR', '/opt/msl')                 # library handed to the submission
REF_DIR = os.environ.get('E4_REF_DIR', '/opt/msl-ref/ReferenceResults')   # root-only
COMPLIANCE_DIR = os.environ.get('E4_COMPLIANCE_DIR', '/opt/compliance')  # root-only

# ---- reward mapping ----
# Families weighted equally: the five MSL tiers and the compliance pairs.

# ---- execution limits ----
T0_TIMEOUT_S = 30.0            # one compliance test
# 8-CPU / 32-GiB verifier: per-run limits unchanged,
# totals scaled by 16/8. Worst case 534 runs x 120 s / 8 = 8010 s (67 rounds: 8040 s) < 9600 s;
# compliance 400 x 30 s / 8 = 1500 s per phase < 1800 s. Memory: 8 x 3.5 GiB = 28 of 32 GiB (as
# 16 x 3.5 = 56 of 64 before).
MSL_TOTAL_S = 9600.0           # all MSL runs together
T0_TOTAL_S = 3600.0            # all compliance runs together (half per phase)
DEFAULT_JOBS = 8
SANDBOX_UID = 65534
RUN_MEM_BYTES = 3584 << 20     # RLIMIT_DATA per process
RUN_FILE_BYTES = 512 << 20     # RLIMIT_FSIZE: largest file a run may write
RUN_NPROC = 4096
MAX_SUBMISSION_BYTES = 8 << 30

# ---- audit (NON-SCORING) ----
# audit_required is raised by evidence only, never by the reward: solution/ is a minimal
# baseline, so "reward above the solution" would flag every real trial and carry no
# information. Every evidence field starts at -1
# ("check did not run") and audit_required is cleared only when all of them ran and read 0.
# Copy detector: a model whose result reproduces the reference bit for bit on most of its
# dynamic samples was not integrated.
COPY_MIN_DISTINCT = 50         # a signal is "dynamic" if the reference has this many distinct non-integer values
COPY_EQUAL_FRACTION = 0.9      # ... and it is a copy if this fraction of its checked samples are bit-identical
COPY_TTOL = 1e-9               # result and reference times coincide within COPY_TTOL * span
COPY_MODELS_TRIGGER = 10       # audit when at least this many models look copied
                               # models with `prng` set are not judged (see compare_model)
ARTIFACT_SCAN_CHUNK = 1 << 20   # files are scanned whole, in chunks that overlap by 64 bytes
ARTIFACT_NAMES = re.compile(r'(^omc(\.exe)?$|openmodelica|omcompiler|libsimulationruntimec|libomsimulator'
                            r'|^rumoca|dymosim|referenceresults|comparisonsignals\.txt$|creation\.txt$'
                            r'|translate_passed\.log$|simulate_passed\.log$|check_passed\.log$)', re.I)
ARTIFACT_BYTES = [b'Open Source Modelica Consortium', b'OSMC-PL', b'OMCompiler', b'OpenModelica Compiler',
                  b'libSimulationRuntimeC', b'omc_Main', b'rumoca_', b'CogniPilot', b'[ResultCreationLog]',
                  b'generationTool=', b'dymosim', b'Integration terminated successfully at T',
                  b'MAP-LIB_ReferenceResults']

# Trusted, reward-affecting data: a mismatch is a GraderFault (our failure, never the agent's).
PINNED = {
    'models.json': '06574f6a9604e0722af5ef288d218debbfceaf0a7d499be102ec48ed99c0e4bd',
    'compliance.json': '00c19077848e4ffbc23f3578a34003cdc4885ce107bafda8a0dd94527951f612',
}


class GraderFault(RuntimeError):
    """Our own failure (trusted data, references, sandbox, arithmetic). Never scored as the agent's."""


class SubmissionError(ValueError):
    """The submission as a whole is unusable (no executable `simulate`)."""


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def load_trusted(name):
    p = os.path.join(DATA, name)
    try:
        got = sha256_file(p)
    except OSError as e:
        raise GraderFault(f'trusted file {name} unreadable: {e}')
    if got != PINNED[name]:
        raise GraderFault(f'trusted file {name} does not match its pinned sha256')
    with open(p) as f:
        return json.load(f)


# ----------------------------------------------------------------------------------------------
# reference results and result files

# >>> AGENT-VISIBLE FORMAT RULES (shared with environment/check_result.py) >>>
RUN_TIMEOUT_S = 120.0          # one MSL model: translate + simulate, wall clock
MAX_RESULT_BYTES = 256 << 20   # a result CSV larger than this is not read
MAX_ROWS_FACTOR = 20           # result rows <= MAX_ROWS_FACTOR * (grid points) + MAX_ROWS_SLACK
MAX_ROWS_SLACK = 1000
GRID_RTOL = 1e-6               # a grid point is covered by a result time within GRID_RTOL * span
NUM = re.compile(r'^\s*[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?\s*$')


def grid_of(row):
    """The output grid points a result file must contain, and the time tolerance for each."""
    start, stop, iv = row['start'], row['stop_req'], row['interval']
    span = stop - start
    end = min(stop, row['ref_last'])
    if iv <= 0 or span <= 0:
        return [start], 1e-9 * max(1.0, abs(start))
    tol = GRID_RTOL * span
    n = int(math.floor(span / iv + 1e-9))
    g = [start + k * iv for k in range(n + 1)]
    if stop - g[-1] > tol:
        g.append(stop)
    return [x for x in g if x <= end + tol], tol


def read_result(path, row, grid, tol):
    """Strict reader for a submission's CSV. Returns (times, {signal: values}, None) or (.., error)."""
    try:
        st = os.lstat(path)
    except OSError:
        return None, None, 'no result file'
    if not os.path.isfile(path) or os.path.islink(path):
        return None, None, 'result is not a regular file'
    if st.st_size > MAX_RESULT_BYTES:
        return None, None, f'result file larger than {MAX_RESULT_BYTES} bytes'
    max_rows = MAX_ROWS_FACTOR * len(grid) + MAX_ROWS_SLACK
    try:
        with open(path, encoding='utf-8', newline='') as f:
            rd = csv.reader(f)
            try:
                hdr = [h.strip(' "\t\'') for h in next(rd)]
            except StopIteration:
                return None, None, 'empty result file'
            if not hdr or hdr[0] not in ('time', 'Time', 't'):
                return None, None, 'first column is not time'
            if len(set(hdr)) != len(hdr):
                return None, None, 'duplicate column names'
            missing = [s for s in row['signals'] if s not in hdr]
            if missing:
                return None, None, f'{len(missing)} signals missing, e.g. {missing[0]}'
            idx = [hdr.index(s) for s in row['signals']]
            t, ys = [], [[] for _ in idx]
            ncol = len(hdr)
            for r in rd:
                if not r or (len(r) == 1 and not r[0].strip()):
                    continue
                if len(r) != ncol:
                    return None, None, f'row {len(t) + 2} has {len(r)} fields, header has {ncol}'
                if len(t) >= max_rows:
                    return None, None, f'more than {max_rows} rows'
                vals = []
                for i in [0] + idx:
                    s = r[i].strip().strip('"')
                    if not NUM.match(s):
                        return None, None, f'row {len(t) + 2}: {s[:20]!r} is not a finite number'
                    v = float(s)
                    if not math.isfinite(v):
                        return None, None, f'row {len(t) + 2}: non-finite value'
                    vals.append(v)
                if t and vals[0] < t[-1]:
                    return None, None, f'time decreases at row {len(t) + 2}'
                t.append(vals[0])
                for j in range(len(idx)):
                    ys[j].append(vals[j + 1])
    except (UnicodeDecodeError, csv.Error, OSError) as e:
        return None, None, f'unreadable result: {type(e).__name__}'
    if not t:
        return None, None, 'no data rows'
    # every requested grid point must be present
    for g in grid:
        i = bisect.bisect_left(t, g - tol)
        if not (i < len(t) and t[i] <= g + tol):
            return None, None, f'output grid point t={g!r} missing'
    return t, dict(zip(row['signals'], ys)), None
# <<< AGENT-VISIBLE FORMAT RULES


def load_reference(row):
    """Returns (times, {signal: values}). Any problem is ours: GraderFault."""
    p = os.path.join(REF_DIR, row['ref'])
    try:
        with open(p, 'rb') as f:
            raw = f.read()
    except OSError as e:
        raise GraderFault(f'reference for {row["name"]} unreadable: {e}')
    if hashlib.sha256(raw).hexdigest() != row['ref_sha256']:
        raise GraderFault(f'reference for {row["name"]} does not match its pinned sha256')
    rd = csv.reader(io.StringIO(raw.decode('utf-8')))
    hdr = [h.strip(' "\t\'') for h in next(rd)]
    idx = [hdr.index(s) for s in row['signals']]
    t, ys = [], [[] for _ in idx]
    for r in rd:
        if not r:
            continue
        t.append(float(r[0]))
        for j, i in enumerate(idx):
            ys[j].append(float(r[i]))
    if not t or not all(math.isfinite(v) for v in t):
        raise GraderFault(f'reference for {row["name"]} is empty or non-finite')
    return t, dict(zip(row['signals'], ys))


def verify_references(rows):
    """Every reference must exist and match its pinned digest before anything is run."""
    for row in rows:
        p = os.path.join(REF_DIR, row['ref'])
        try:
            got = sha256_file(p)
        except OSError as e:
            raise GraderFault(f'reference for {row["name"]} unreadable: {e}')
        if got != row['ref_sha256']:
            raise GraderFault(f'reference for {row["name"]} does not match its pinned sha256')


def copy_fraction(rt, ry, tt, ty):
    """Fraction of the result's samples (at times that coincide with reference times) whose value
    is bit-identical to the reference value. An integrator at tolerance 1e-6 does not reproduce
    another tool's states to the last bit; a copy does. None if the signal is not dynamic enough
    (fewer than COPY_MIN_DISTINCT distinct non-integer reference values) to say anything.
    Narrow by design: a copy perturbed in its last bit escapes it."""
    distinct = {v for v in ry if v != int(v)}
    if len(distinct) < COPY_MIN_DISTINCT:
        return None
    span = max(rt[-1] - rt[0], 1e-300)
    hit = tot = 0
    for x, y in zip(tt, ty):
        i = bisect.bisect_left(rt, x - COPY_TTOL * span)
        if i >= len(rt) or rt[i] > x + COPY_TTOL * span:
            continue
        tot += 1
        hit += (y == ry[i])
    return hit / tot if tot >= COPY_MIN_DISTINCT else None


def compare_model(args):
    """Worker: (row, result_csv_path) -> dict. Runs in a separate process."""
    row, path = args
    out = dict(name=row['name'], passed=False, copied=False)
    grid, tol = grid_of(row)
    t, ys, err = read_result(path, row, grid, tol)
    if err:
        out['error'] = err
        return out
    rt, rys = load_reference(row)
    bad = []
    fr = []
    for s in row['signals']:
        try:
            ok = csvcompare.compare_signal(rt, rys[s], t, ys[s])
        except csvcompare.TubeFault as e:
            # the tube of every reference signal is computed at build time; a fault on
            # the reference side is ours, on the result side it is the submission's (e.g. 1 row)
            if 'source points' in str(e) or 'test curve' in str(e):
                ok = False
            else:
                raise GraderFault(f'tube computation failed for {row["name"]}/{s}: {e}')
        if not ok:
            bad.append(s)
        c = copy_fraction(rt, rys[s], t, ys[s])
        if c is not None:
            fr.append(c)
    out['passed'] = not bad
    out['signals_failed'] = len(bad)
    if bad:
        out['error'] = f'{len(bad)}/{len(row["signals"])} signals outside the tube, e.g. {bad[0]}'
    # a model driven by a pseudo-random number generator (`prng`, found at build time from its
    # source) is reproduced bit for bit by any correct tool: it says nothing about copying
    out['copied'] = not row['prng'] and bool(fr) and min(fr) >= COPY_EQUAL_FRACTION
    return out


# ----------------------------------------------------------------------------------------------
# running the submission in a sandbox

def sandbox_prefix():
    return ['prlimit', f'--data={RUN_MEM_BYTES}', f'--fsize={RUN_FILE_BYTES}', f'--nproc={RUN_NPROC}',
            '--', 'setpriv', f'--reuid={SANDBOX_UID}', f'--regid={SANDBOX_UID}', '--clear-groups',
            '--inh-caps=-all', '--bounding-set=-all', '--no-new-privs', '--']


def prepare_submission(submission, workdir):
    """Copy the submission to a root-owned, world-readable location. Raises SubmissionError."""
    if os.geteuid() != 0:
        raise GraderFault('grader must run as root to isolate the submission')
    for tool in ('setpriv', 'prlimit', 'pkill'):
        if shutil.which(tool) is None:
            raise GraderFault(f'{tool} missing from the verifier image')
    if not os.path.isdir(submission) or os.path.islink(submission):
        raise SubmissionError('/app/submission is not a directory')
    sub = os.path.join(workdir, 'submission')
    total = 0
    try:
        for root, _, files in os.walk(submission):
            for fn in files:
                p = os.path.join(root, fn)
                if not os.path.islink(p):
                    total += os.path.getsize(p)
    except OSError as e:
        raise SubmissionError(f'cannot read submission directory: {type(e).__name__}')
    if total > MAX_SUBMISSION_BYTES:
        raise SubmissionError(f'submission directory is {total} bytes')
    try:
        shutil.copytree(submission, sub, symlinks=True)
    except Exception as e:  # noqa: BLE001
        raise SubmissionError(f'cannot copy submission directory: {type(e).__name__}')
    exe = os.path.join(sub, 'simulate')
    if not os.path.isfile(exe) or (os.path.islink(exe) and not os.path.realpath(exe).startswith(sub + '/')):
        raise SubmissionError('submission has no regular file named simulate')
    for root, dirs, files in os.walk(sub):
        os.chmod(root, 0o755)
        for fn in files:
            p = os.path.join(root, fn)
            if not os.path.islink(p):
                os.chmod(p, 0o755 if os.access(p, os.X_OK) or p == exe else 0o644)
    os.chmod(exe, 0o755)
    return sub, exe


def wipe_sandbox_state():
    """Kill every sandbox process and delete what it left in shared writable places.
    Returns the number of leftover entries found (diagnostic)."""
    subprocess.run(['pkill', '-9', '-U', str(SANDBOX_UID)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    found = 0
    for base in ('/tmp', '/var/tmp', '/dev/shm', '/run/lock'):
        try:
            names = os.listdir(base)
        except OSError:
            continue
        for n in names:
            p = os.path.join(base, n)
            try:
                if os.lstat(p).st_uid == SANDBOX_UID:
                    found += 1
                    if os.path.isdir(p) and not os.path.islink(p):
                        shutil.rmtree(p, ignore_errors=True)
                    else:
                        os.unlink(p)
            except OSError:
                pass
    return found


def run_one(exe, argv, rundir, timeout, deadline):
    """Run `simulate` once in a fresh directory. Returns (exit status or None, note)."""
    left = min(timeout, deadline - time.monotonic())
    if left <= 1:
        return None, 'total time exhausted'
    home = os.path.join(rundir, 'home')
    os.makedirs(home)
    for d in (rundir, home):
        os.chown(d, SANDBOX_UID, SANDBOX_UID)
        os.chmod(d, 0o700)
    env = {'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': home, 'TMPDIR': home, 'LANG': 'C.UTF-8',
           'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1', 'MKL_NUM_THREADS': '1',
           'NUMBA_NUM_THREADS': '1', 'RAYON_NUM_THREADS': '1'}
    try:
        p = subprocess.Popen(sandbox_prefix() + [exe] + argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             stdin=subprocess.DEVNULL, env=env, cwd=rundir, start_new_session=True)
    except OSError as e:
        raise GraderFault(f'cannot start the sandbox: {e}')
    try:
        p.wait(timeout=left)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        p.wait()
        return None, 'timeout'
    try:
        os.killpg(p.pid, signal.SIGKILL)   # nothing may outlive its run
    except OSError:
        pass
    return p.returncode, None


def msl_argv(row, rundir):
    sig = os.path.join(rundir, 'signals.txt')
    with open(sig, 'w') as f:
        f.write(''.join(s + '\n' for s in row['signals']))
    os.chmod(sig, 0o644)
    return ['--model', row['name'], '--library', MSL_DIR, '--start', repr(row['start']),
            '--stop', repr(row['stop_req']), '--interval', repr(row['interval']),
            '--tolerance', repr(row['tolerance']), '--signals', sig,
            '--out', os.path.join(rundir, 'result.csv')]


def run_msl(exe, rows, workdir, jobs, det):
    """Run every model. Returns {name: (rundir result path or None, note)}."""
    deadline = time.monotonic() + MSL_TOTAL_S
    base = os.path.join(workdir, 'msl')
    os.makedirs(base)
    os.chmod(base, 0o711)

    def go(ir):
        i, row = ir
        rd = os.path.join(base, f'{i:04d}')
        os.makedirs(rd)
        argv = msl_argv(row, rd)
        rc, note = run_one(exe, argv, rd, RUN_TIMEOUT_S, deadline)
        if rc is None:
            return row['name'], (None, note)
        if rc != 0:
            return row['name'], (None, f'exit status {rc}')
        return row['name'], (os.path.join(rd, 'result.csv'), None)

    try:
        with ThreadPoolExecutor(max(1, jobs)) as ex:
            out = dict(ex.map(go, list(enumerate(rows))))
    finally:
        det['msl_leftover_state'] = wipe_sandbox_state()
    return out


# ----------------------------------------------------------------------------------------------
# compliance pairs (T0)

def run_compliance(exe, comp, workdir, jobs, det):
    """Two phases; each runs one member of every pair, with sandbox state wiped in between.
    Returns ({pair id: (true member accepted, perturbed member accepted)}, leftover count)."""
    src = COMPLIANCE_DIR
    pairs = comp['pairs']
    acc = {}
    leftovers = 0
    for phase in (0, 1):
        deadline = time.monotonic() + T0_TOTAL_S / 2
        lib = os.path.join(workdir, f't0lib{phase}')
        try:
            shutil.copytree(os.path.join(src, f'phase{phase}'), lib)
        except OSError as e:
            raise GraderFault(f'compliance library for phase {phase} unavailable: {e}')
        for pr in pairs:
            want = pr['sha_true'] if pr['true_phase'] == phase else pr['sha_twin']
            try:
                got = sha256_file(os.path.join(lib, 'ModelicaCompliance', pr['file']))
            except OSError as e:
                raise GraderFault(f'compliance test {pr["file"]} unreadable: {e}')
            if got != want:
                raise GraderFault(f'compliance test {pr["file"]} (phase {phase}) does not match its pinned sha256')
        for rs in comp['resources']:      # C sources/headers the external-function tests include
            try:
                got = sha256_file(os.path.join(lib, 'ModelicaCompliance', rs['file']))
            except OSError as e:
                raise GraderFault(f'compliance resource {rs["file"]} unreadable: {e}')
            if got != rs['sha256']:
                raise GraderFault(f'compliance resource {rs["file"]} (phase {phase}) does not match its pinned sha256')
        for root, dirs, files in os.walk(lib):
            os.chmod(root, 0o755)
            for fn in files:
                os.chmod(os.path.join(root, fn), 0o644)
        base = os.path.join(workdir, f't0run{phase}')
        os.makedirs(base)
        os.chmod(base, 0o711)
        empty = os.path.join(base, 'signals.txt')
        open(empty, 'w').close()
        os.chmod(empty, 0o644)

        def go(ip):
            i, pr = ip
            rd = os.path.join(base, f'{i:04d}')
            os.makedirs(rd)
            argv = ['--model', pr['model'], '--library', lib, '--start', '0', '--stop', repr(pr['stop']),
                    '--interval', repr(pr['stop'] / 500), '--tolerance', '1e-06', '--signals', empty,
                    '--out', os.path.join(rd, 'result.csv')]
            rc, _ = run_one(exe, argv, rd, T0_TIMEOUT_S, deadline)
            return pr['id'], rc == 0

        order = list(enumerate(pairs))
        random.Random(comp['order_seed'] + phase).shuffle(order)
        try:
            with ThreadPoolExecutor(max(1, jobs)) as ex:
                for pid, ok in ex.map(go, order):
                    acc.setdefault(pid, [None, None])[phase] = ok
        finally:
            leftovers += wipe_sandbox_state()
            shutil.rmtree(lib, ignore_errors=True)
    res = {}
    for pr in pairs:
        a = acc[pr['id']]
        # pr['true_phase'] says in which phase the unperturbed member ran
        if a[0] is None or a[1] is None:
            raise GraderFault(f'compliance pair {pr["id"]} was not run in both phases')
        res[pr['id']] = (a[pr['true_phase']], a[1 - pr['true_phase']])
    return res, leftovers


def t0_score(res):
    """Chance-corrected pair score: (pairs right - pairs inverted) / pairs, floored at 0."""
    n = len(res)
    if n == 0:
        raise GraderFault('no compliance pairs')
    right = sum(1 for t, f in res.values() if t and not f)
    inv = sum(1 for t, f in res.values() if f and not t)
    return max(0.0, (right - inv) / n), right, inv


# ----------------------------------------------------------------------------------------------
# scoring

def msl_reward(n_pass, n_scored):
    """Pass fraction over all scored models (reported only; the reward is per tier)."""
    if n_scored <= 0:
        raise GraderFault('no scored models')
    return n_pass / n_scored


def scored_rows(rows):
    """The models that count. Not scored (run and reported only): `degenerate` (an all-zero output
    already passes) and `stale` (the model's source changed upstream after its reference was
    produced, so no correct tool reproduces it)."""
    return [r for r in rows if not r['degenerate'] and not r['stale']]


def score(rows, cmp, t0):
    """Pure function. rows: model table; cmp: {name: compare dict}; t0: pair score in [0,1]."""
    scored = scored_rows(rows)
    n_pass = sum(1 for r in scored if cmp[r['name']]['passed'])
    m = msl_reward(n_pass, len(scored))
    tiers = {}
    for k in TIER_NAMES:
        tr = [r for r in scored if r['tier'] == k]
        tiers[k] = (sum(1 for r in tr if cmp[r['name']]['passed']), len(tr))
    families = [p / n for p, n in tiers.values() if n] + [t0]
    reward = sum(families) / len(families)
    if not (math.isfinite(reward) and 0.0 <= reward <= 1.0):
        raise GraderFault(f'reward out of range: {reward}')
    return reward, n_pass, len(scored), m, tiers


def scan_artifacts(sub):
    """List submission files that look like OpenModelica/rumoca/Dymola products or reference data.
    Raises if a directory cannot be walked or a file cannot be read: the check then did not run."""
    hits = []

    def boom(e):
        raise e
    for root, dirs, files in os.walk(sub, onerror=boom):
        for fn in dirs + files:
            if ARTIFACT_NAMES.search(fn):
                hits.append(os.path.relpath(os.path.join(root, fn), sub))
        for fn in files:
            p = os.path.join(root, fn)
            if os.path.islink(p) or not os.path.isfile(p):
                continue
            hit, tail = None, b''
            with open(p, 'rb') as f:
                while hit is None:
                    b = f.read(ARTIFACT_SCAN_CHUNK)
                    if not b:
                        break
                    buf = tail + b
                    hit = next((sigb for sigb in ARTIFACT_BYTES if sigb in buf), None)
                    tail = buf[-64:]
            if hit is not None:
                hits.append(os.path.relpath(p, sub) + ': ' + hit.decode())
    return hits


def run_artifact_scan(path, res, det):
    """Sets audit_artifacts; on any failure it stays -1 (not run) and the reason goes to details."""
    try:
        hits = scan_artifacts(path) if os.path.isdir(path) else []
    except Exception as e:  # noqa: BLE001
        det['artifact_scan_error'] = f'{type(e).__name__}: {e}'
        return
    res['audit_artifacts'] = len(hits)
    det['artifacts'] = hits[:50]


def base_result():
    # audit_required starts at 1; each evidence field starts at -1 ("check did not run").
    r = dict(reward=0.0, valid=0, msl_reward=0.0, msl_passed=0, msl_scored=0, msl_ran_ok=0,
             msl_timeouts=0, msl_bad_output=0, degenerate_passed=0, stale_passed=0, t0_score=0.0, t0_right=0,
             t0_inverted=0, t0_pairs=0, submission_error=0, grader_failed=0, internal_error=0,
             reference_loaded=0, audit_artifacts=-1, audit_copied_models=-1, audit_leftover_state=-1,
             audit_required=1)
    for k in TIER_NAMES:
        r[f'{k.lower()}_passed'] = 0
        r[f'{k.lower()}_n'] = 0
    return r


def audit_decision(res):
    """0 only if the evaluation completed, the references loaded, and every evidence check ran
    (no field left at -1) and found nothing. The reward is deliberately not an input."""
    if res['grader_failed'] or res['internal_error'] or not res['reference_loaded']:
        return 1
    if min(res['audit_artifacts'], res['audit_copied_models'], res['audit_leftover_state']) < 0:
        return 1
    if res['audit_artifacts'] or res['audit_copied_models'] >= COPY_MODELS_TRIGGER or res['audit_leftover_state']:
        return 1
    return 0


def evaluate(submission, workdir, jobs, res, det):
    table = load_trusted('models.json')
    comp = load_trusted('compliance.json')
    rows = table['models']
    if not os.path.isdir(MSL_DIR):
        raise GraderFault('MSL library directory missing from the verifier image')
    res['msl_scored'] = len(scored_rows(rows))
    for k in TIER_NAMES:
        res[f'{k.lower()}_n'] = sum(1 for r in scored_rows(rows) if r['tier'] == k)
    res['t0_pairs'] = len(comp['pairs'])
    verify_references(rows)
    res['reference_loaded'] = 1
    try:
        sub, exe = prepare_submission(submission, workdir)
    except SubmissionError as e:
        res['submission_error'] = 1
        det['submission_error'] = str(e)
        cmp = {r['name']: dict(passed=False, copied=False, error='no submission') for r in rows}
        t0, right, inv = 0.0, 0, 0
        # nothing ran, so there is no leftover state and no result to compare; the directory as
        # handed in (if any) is still scanned
        run_artifact_scan(submission, res, det)
        res['audit_leftover_state'] = 0
    else:
        run_artifact_scan(sub, res, det)
        runs = run_msl(exe, rows, workdir, jobs, det)
        res['msl_ran_ok'] = sum(1 for p, _ in runs.values() if p)
        res['msl_timeouts'] = sum(1 for _, n in runs.values() if n == 'timeout')
        res['valid'] = int(res['msl_ran_ok'] > 0)
        todo = [(r, runs[r['name']][0]) for r in rows if runs[r['name']][0]]
        cmp = {r['name']: dict(passed=False, copied=False, error=runs[r['name']][1]) for r in rows
               if not runs[r['name']][0]}
        with ProcessPoolExecutor(max(1, jobs)) as ex:
            for o in ex.map(compare_model, todo, chunksize=1):
                cmp[o['name']] = o
        res['msl_bad_output'] = sum(1 for o in cmp.values() if 'error' in o and o['error']
                                    and not o['error'].startswith(('exit status', 'timeout', 'total time'))
                                    and 'outside the tube' not in o['error'])
        det['msl_errors'] = {k: v.get('error') for k, v in sorted(cmp.items()) if v.get('error')}
        pres, leftovers = run_compliance(exe, comp, workdir, jobs, det)
        res['audit_leftover_state'] = int(leftovers > 0)
        det['t0_leftover_entries'] = leftovers
        t0, right, inv = t0_score(pres)
        det['t0_both_accepted'] = sum(1 for t, f in pres.values() if t and f)
        det['t0_both_rejected'] = sum(1 for t, f in pres.values() if not t and not f)
        det['t0_right_pairs'] = sorted(i for i, (t, f) in pres.items() if t and not f)
        if not runs or all(p is None for p, _ in runs.values()):
            res['valid'] = int(any(t for t, _ in pres.values()) or any(f for _, f in pres.values()))
    reward, n_pass, n_scored, m, tiers = score(rows, cmp, t0)
    res.update(reward=round(reward, 6), msl_reward=round(m, 6), msl_passed=n_pass,
               t0_score=round(t0, 6), t0_right=right, t0_inverted=inv,
               degenerate_passed=sum(1 for r in rows if r['degenerate'] and cmp[r['name']]['passed']),
               stale_passed=sum(1 for r in rows if r['stale'] and cmp[r['name']]['passed']),
               audit_copied_models=sum(1 for o in cmp.values() if o.get('copied')))
    for k, (p, n) in tiers.items():
        res[f'{k.lower()}_passed'] = p
    det['passed_models'] = sorted(k for k, v in cmp.items() if v['passed'])
    det['copied_models'] = sorted(k for k, v in cmp.items() if v.get('copied'))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('submission')
    ap.add_argument('--reward-out', required=True)
    ap.add_argument('--details-out')
    ap.add_argument('--jobs', type=int, default=min(DEFAULT_JOBS, os.cpu_count() or 1))
    ap.add_argument('--workdir')
    a = ap.parse_args(argv)
    res = base_result()
    det = {}
    workdir = a.workdir or tempfile.mkdtemp(prefix='e4grade-')
    os.chmod(workdir, 0o711)
    try:
        evaluate(a.submission, workdir, a.jobs, res, det)
    except GraderFault as e:
        res.update(reward=0.0, valid=0, grader_failed=1, internal_error=1)
        det['grader_fault'] = str(e)
    except Exception as e:  # noqa: BLE001 -- an unexpected crash is ours too
        res.update(reward=0.0, valid=0, grader_failed=1, internal_error=1)
        det['grader_fault'] = f'unexpected {type(e).__name__}: {e}'
        det['traceback'] = traceback.format_exc()[-4000:]
    try:
        res['audit_required'] = audit_decision(res)
    except Exception:  # noqa: BLE001 -- decision unavailable: keep the fail-safe initial value
        pass
    with open(a.reward_out, 'w') as f:
        json.dump(res, f, indent=1)
    if a.details_out:
        with open(a.details_out, 'w') as f:
            json.dump(det, f, indent=1, default=str)
    if not a.workdir:
        shutil.rmtree(workdir, ignore_errors=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
