#!/usr/bin/env python3
"""MA-Bench E1 grader: pinned gem5 O3 timing replication.

Pipeline (all inside the verifier container, which has no network):
  1. load and digest-check the trusted data (hidden seed spec, anchor-fake coefficients);
  2. generate the hidden scenarios with scenario_gen.py and run gem5 on them *now*; the digest of
     the resulting expected values must equal the pinned one (otherwise the oracle drifted: fault);
  3. run the submitted predictor on every hidden scenario as an unprivileged user that cannot read
     gem5, this directory, or the expected values;
  4. score every quantity on a log scale between the no-simulation anchor ensemble (0) and exact (1).
Alongside, evidence checks set the non-scoring audit_required flag.

Exit status is 0 whenever reward.json was written.
"""
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import scenario_gen  # noqa: E402
import anchor_fakes  # noqa: E402

DATA = os.path.join(HERE, 'data')
KEYS = scenario_gen.KEYS
COUNTERS = KEYS[1:]
FAMILIES = scenario_gen.FAMILIES

# Reward = (1 - COUNTER_WEIGHT) * cycles + COUNTER_WEIGHT * counters.
COUNTER_WEIGHT = 0.15
HALF_UNIT = 0.5               # the "exact" end of the log scale: half a cycle / half an event
PREDICT_TIMEOUT_S = 300.0     # per scenario
PREDICT_TOTAL_S = 5400.0      # all scenarios together: 2700 s at 12 parallel calls (16-CPU verifier), scaled
                              # by 12/6 for the 6 parallel calls of the 8-CPU verifier
MAX_STDOUT = 1 << 16
SANDBOX_UID = 65534
PREDICT_MEM_BYTES = 4 << 30     # per predictor process (RLIMIT_DATA)
PREDICT_FILE_BYTES = 256 << 20  # largest file a predictor may write, stdout included
PREDICT_NPROC = 1024
MAX_SUBMISSION_BYTES = 4 << 30
DEFAULT_JOBS = 6                # parallel predictor calls: 6 x 0.75 CPU on 8 CPUs (was 12 on 16); 6 x 4 GiB < 32 GiB
GEN_JOBS = 8                    # parallel gem5 runs for the hidden set, at most the verifier's 8 CPUs. Explicit:
                                # os.cpu_count() reports the host's CPUs inside a CPU-limited container
INT_LIMIT = 1 << 53

# Trusted, reward-affecting data: a mismatch is a GraderFault (our failure, never the agent's).
PINNED = {
    'hidden_spec.json': '63911f3662f4214f99a7bc9bd2c45c086eac2505ab8801350acee0b9be5e6160',
    'anchor_fakes.json': '0c6a0ca88d01261f89e2b7616f2a496f1f38317a7b48d01b05e30fdc0c451101',
}
# ---- audit (NON-SCORING) ----
# audit_required is raised by evidence only, never by the reward: solution/ is a minimal
# baseline, so "reward above the solution" would flag every real trial and carry no
# information. Every evidence field starts at -1
# ("check did not run") and audit_required is cleared only when all of them ran and read 0.
# Audit-only data: a problem here never changes the reward; it only leaves its check unrun.
PUBLIC_SIMTICKS = 'public_simticks.json'   # simTicks of the 150 public gem5_stats.txt dumps
PIN_PUBLIC_SIMTICKS = 'b753a7dea65b9cce80f965780fe76fec2d2e295ddc35a0ee001637b7ee1a80bc'
# gem5 itself in the submission: built binaries/libraries by name; by content, mangled gem5 symbols
# (any compiled gem5 object), C++ sources (`namespace gem5`), and Python configs / the m5 package.
GEM5_ARTIFACT_NAMES = re.compile(r'^(gem5\.(opt|fast|debug|perf|prof)|libgem5_\w+\.(so|a)(\.\d+)*)$')
GEM5_ARTIFACT_BYTES = (b'N4gem5', b'namespace gem5', b'from m5.objects import', b'import m5\n')
# A gem5 statistics dump of a run that is not one of the public scenarios: the public dumps may be
# bundled legitimately; any other full dump means gem5 was run somewhere.
STATS_HEADER = b'Begin Simulation Statistics'
STATS_MIN_LINES = 200          # described `system.*` lines a full dump has (public: 987-1051)
STATS_MAX_BYTES = 64 << 20     # larger files are scanned for signatures only
SCAN_CHUNK = 1 << 20
SURVIVOR_GRACE_S = 2.0         # a timed-out call's SIGKILLed process group may still be exiting
PROC = '/proc'


class GraderFault(RuntimeError):
    """Our own failure (trusted data, gem5, sandbox, arithmetic). Never scored as the agent's."""


class SubmissionError(ValueError):
    """The submission as a whole is unusable (no executable predictor)."""


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def canon_digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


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


def load_public_simticks():
    """Audit-only. Returns the set of public simTicks values; raises if missing or malformed."""
    p = os.path.join(DATA, PUBLIC_SIMTICKS)
    if sha256_file(p) != PIN_PUBLIC_SIMTICKS:
        raise ValueError(f'{PUBLIC_SIMTICKS} does not match its pinned sha256')
    with open(p) as f:
        v = json.load(f)['simticks']
    if not (isinstance(v, list) and len(v) == 150 and all(type(x) is int and x > 0 for x in v)):
        raise ValueError(f'{PUBLIC_SIMTICKS} malformed')
    return set(v)


# ----------------------------------------------------------------------------------------------
# audit evidence (never part of the reward)

def foreign_stats_dump(body, public_ticks):
    """True if `body` holds a full gem5 statistics dump of a run that is not a public scenario."""
    if STATS_HEADER not in body:
        return False
    if len(re.findall(rb'^system\.\S+\s+\S[^\n#]*#', body, re.M)) < STATS_MIN_LINES:
        return False
    return any(int(t) not in public_ticks for t in re.findall(rb'^simTicks\s+(\d+)', body, re.M))


def scan_artifacts(submission, public_ticks):
    """Returns (gem5 artefacts, foreign stats dumps), as lists of relative paths. Raises if the
    directory cannot be walked or a file cannot be read (the check then counts as not run).
    Narrow by design: a compressed, encrypted or renamed-and-stripped gem5 escapes it."""
    gem5, dumps = [], []
    if not os.path.lexists(submission):
        return gem5, dumps

    def boom(e):
        raise e
    for root, _, files in os.walk(submission, onerror=boom):
        for fn in files:
            p = os.path.join(root, fn)
            rel = os.path.relpath(p, submission)
            if GEM5_ARTIFACT_NAMES.search(fn):
                gem5.append(rel)
                continue
            if os.path.islink(p) or not os.path.isfile(p):
                continue
            hit, header, tail = None, False, b''
            with open(p, 'rb') as f:
                while hit is None:
                    b = f.read(SCAN_CHUNK)
                    if not b:
                        break
                    buf = tail + b
                    hit = next((s for s in GEM5_ARTIFACT_BYTES if s in buf), None)
                    header = header or STATS_HEADER in buf
                    tail = buf[-64:]
            if hit is not None:
                gem5.append(f'{rel}: {hit.decode()}')
            elif header and os.path.getsize(p) <= STATS_MAX_BYTES:
                with open(p, 'rb') as f:
                    if foreign_stats_dump(f.read(), public_ticks):
                        dumps.append(rel)
    return gem5, dumps


def sandbox_survivors():
    """Number of processes of the sandbox user still alive (zombies excluded) after every predictor
    call has returned: a daemon that outlived its call. Read from /proc/<pid>/status (Uid line),
    which a process cannot hide by making itself non-dumpable."""
    def alive():
        n = 0
        for pid in os.listdir(PROC):
            if not pid.isdigit():
                continue
            try:
                with open(os.path.join(PROC, pid, 'status')) as f:
                    st = dict(ln.split(':', 1) for ln in f if ':' in ln)
            except OSError:
                continue  # exited meanwhile
            if str(SANDBOX_UID) in st.get('Uid', '').split() and st.get('State', '').split()[:1] not in (['Z'], ['X']):
                n += 1
        return n
    n = alive()
    if n:
        time.sleep(SURVIVOR_GRACE_S)
        n = alive()
    return n


# ----------------------------------------------------------------------------------------------
# hidden scenarios

def generate_hidden(spec, workdir, jobs):
    outdir = os.path.join(workdir, 'hidden')
    os.makedirs(outdir)
    expected = {}
    try:
        for fam in FAMILIES:
            fs = spec['families'][fam]
            exp, _ = scenario_gen.build(outdir, fam, list(fs['seeds']), int(fs['count']), False, jobs,
                                        workdir=os.path.join(workdir, 'gen'))
            expected.update(exp)
    except scenario_gen.GenFault as e:
        raise GraderFault(f'scenario generation failed: {e}')
    except Exception as e:  # noqa: BLE001
        raise GraderFault(f'scenario generation crashed: {type(e).__name__}: {e}')
    if canon_digest(expected) != spec['expected_digest']:
        raise GraderFault('hidden expected values do not match the pinned digest (gem5 build or generator drift)')
    return outdir, expected


# ----------------------------------------------------------------------------------------------
# running the submission in a sandbox

def sandbox_prefix():
    # prlimit first (as root), then drop to the sandbox user for good. RLIMIT_DATA bounds memory
    # without breaking JIT address-space reservations; RLIMIT_FSIZE bounds stdout and scratch files;
    # RLIMIT_NPROC bounds fork bombs (it counts every process of the sandbox user).
    return ['prlimit', f'--data={PREDICT_MEM_BYTES}', f'--fsize={PREDICT_FILE_BYTES}', f'--nproc={PREDICT_NPROC}',
            '--', 'setpriv', f'--reuid={SANDBOX_UID}', f'--regid={SANDBOX_UID}', '--clear-groups',
            '--inh-caps=-all', '--bounding-set=-all', '--no-new-privs', '--']


def prepare_sandbox(submission, hidden_dir, workdir, names):
    """Copy the predictor and the evaluation inputs to world-readable, root-owned locations."""
    if os.geteuid() != 0:
        raise GraderFault('grader must run as root to isolate the predictor')
    if shutil.which('setpriv') is None:
        raise GraderFault('setpriv missing from the verifier image')
    sub = os.path.join(workdir, 'submission')
    try:
        total = 0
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
    pred = os.path.join(sub, 'predict')
    if not os.path.isfile(pred) or os.path.islink(pred) and not os.path.realpath(pred).startswith(sub + '/'):
        raise SubmissionError('submission has no regular file named predict')
    os.chmod(pred, 0o755)
    inputs = os.path.join(workdir, 'inputs')
    os.makedirs(inputs)
    for n in names:
        os.makedirs(os.path.join(inputs, n))
        for fn in ('program.elf', 'program.lst', 'trace.txt.gz'):
            shutil.copy(os.path.join(hidden_dir, n, fn), os.path.join(inputs, n, fn))
    for root, dirs, files in os.walk(workdir):
        if any(root.startswith(os.path.join(workdir, d)) for d in ('gen', 'hidden', 'out')):
            continue
        os.chmod(root, 0o755)
        for fn in files:
            p = os.path.join(root, fn)
            if not os.path.islink(p):
                os.chmod(p, 0o755 if os.access(p, os.X_OK) else 0o644)
    for d in ('gen', 'hidden', 'out'):
        p = os.path.join(workdir, d)
        os.makedirs(p, exist_ok=True)
        os.chmod(p, 0o700)
    os.chmod(workdir, 0o755)
    home = os.path.join(workdir, 'home')
    os.makedirs(home)
    os.chown(home, SANDBOX_UID, SANDBOX_UID)
    return pred, inputs, home


def kill_sandbox_user():
    subprocess.run(['pkill', '-9', '-U', str(SANDBOX_UID)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run_predictor(pred, sdir, home, deadline, outdir):
    """Returns (dict of int predictions, error string or None)."""
    left = min(PREDICT_TIMEOUT_S, deadline - time.monotonic())
    if left <= 1:
        return {}, 'total prediction time exhausted'
    env = {'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': home, 'TMPDIR': home, 'LANG': 'C.UTF-8',
           'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1', 'NUMBA_NUM_THREADS': '1',
           'NUMBA_CACHE_DIR': os.path.join(home, '.numba')}
    # stdout goes to a file in a root-only directory through an inherited descriptor: bounded by
    # RLIMIT_FSIZE, never held in the grader's memory, unreachable by name for the predictor.
    with tempfile.TemporaryFile(dir=outdir) as out:
        try:
            p = subprocess.Popen(sandbox_prefix() + [pred, sdir], stdout=out, stderr=subprocess.DEVNULL,
                                 stdin=subprocess.DEVNULL, env=env, cwd=os.path.dirname(pred),
                                 start_new_session=True)
        except OSError as e:
            return {}, f'cannot start predictor: {e}'
        try:
            p.wait(timeout=left)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
            p.wait()
            return {}, 'timeout'
        if p.returncode != 0:
            return {}, f'exit status {p.returncode}'
        size = out.seek(0, os.SEEK_END)
        out.seek(max(0, size - MAX_STDOUT))
        return parse_prediction(out.read())


def parse_prediction(raw):
    try:
        lines = [ln for ln in raw.decode('utf-8', 'replace').split('\n') if ln.strip()]
        if not lines:
            return {}, 'empty output'
        d = json.loads(lines[-1])
    except Exception:  # noqa: BLE001
        return {}, 'last output line is not JSON'
    if not isinstance(d, dict):
        return {}, 'output is not a JSON object'
    out = {}
    for k in KEYS:
        v = d.get(k)
        if type(v) is int and 0 <= v < INT_LIMIT:
            out[k] = v
    return out, None


# ----------------------------------------------------------------------------------------------
# scoring

def item_score(pred, truth, anchor_err):
    """Log-scale credit between the anchor ensemble's error (0) and exact (1)."""
    if pred is None:
        return 0.0
    e = abs(pred - truth)
    if e == 0:
        return 1.0
    if not anchor_err > HALF_UNIT:
        raise GraderFault('item_score called on an item the anchors already get exact')
    s = math.log(anchor_err / e) / math.log(anchor_err / HALF_UNIT)
    if not math.isfinite(s):
        raise GraderFault('non-finite item score')
    return min(1.0, max(0.0, s))


def units(names):
    """Scoring units: (family, unit_id, [scenario names]). Core units are a/b pairs."""
    out = []
    for n in sorted(names):
        fam = anchor_fakes.family(n)
        if fam == 'core':
            if n.endswith('a'):
                out.append((fam, n[:-1], [n, n[:-1] + 'b']))
        else:
            out.append((fam, n, [n]))
    return out


def unit_items(fam, names, expected, preds, anchors):
    """Yields (quantity, truth, predicted or None, anchor error)."""
    if fam == 'core':
        a, b = names
        truth = expected[b]['cycles'] - expected[a]['cycles']
        pa, pb = preds[a].get('cycles'), preds[b].get('cycles')
        pv = None if pa is None or pb is None else pb - pa
        ae = min(abs((anchors[b][t]['cycles'] - anchors[a][t]['cycles']) - truth) for t in anchors[a])
        yield 'cycles', truth, pv, ae
    else:
        n = names[0]
        yield 'cycles', expected[n]['cycles'], preds[n].get('cycles'), \
            min(abs(anchors[n][t]['cycles'] - expected[n]['cycles']) for t in anchors[n])
    for k in COUNTERS:
        for n in names:
            yield k, expected[n][k], preds[n].get(k), min(abs(anchors[n][t][k] - expected[n][k]) for t in anchors[n])


def score(expected, preds, anchors, dropped):
    """Pure function of the four inputs. Returns (reward, details)."""
    fam_cyc, fam_cnt = {}, {}
    exact = {}
    relerr = {}
    for fam, uid, names in units(expected):
        for q, truth, pv, ae in unit_items(fam, names, expected, preds, anchors):
            ex = exact.setdefault(fam, {}).setdefault(q, [])
            ex.append(pv is not None and pv == truth)
            if q == 'cycles':
                relerr.setdefault(fam, []).append(abs(pv - truth) / max(truth, 1) if pv is not None else float('inf'))
            if not ae > HALF_UNIT:
                continue  # the anchors are exact here: the item carries no information
            if q == 'cycles':
                fam_cyc.setdefault(fam, []).append(item_score(pv, truth, ae))
            elif [fam, q] not in dropped:
                fam_cnt.setdefault(fam, {}).setdefault(q, []).append(item_score(pv, truth, ae))
    fams = sorted({anchor_fakes.family(n) for n in expected})
    if set(fams) != set(FAMILIES):
        raise GraderFault(f'hidden set families {fams}')
    per_fam = {}
    for fam in fams:
        cyc = fam_cyc.get(fam, [])
        if not cyc:
            raise GraderFault(f'family {fam} has no informative cycle items')
        c = sum(cyc) / len(cyc)
        qs = fam_cnt.get(fam, {})
        k = sum(sum(v) / len(v) for v in qs.values()) / len(qs) if qs else 0.0
        per_fam[fam] = dict(cycles=c, counters=k, combined=(1 - COUNTER_WEIGHT) * c + COUNTER_WEIGHT * k,
                            n_cycle_items=len(cyc), n_counter_items=sum(len(v) for v in qs.values()))
    cycles = sum(v['cycles'] for v in per_fam.values()) / len(per_fam)
    counters = sum(v['counters'] for v in per_fam.values()) / len(per_fam)
    reward = (1 - COUNTER_WEIGHT) * cycles + COUNTER_WEIGHT * counters
    if not (math.isfinite(reward) and 0.0 <= reward <= 1.0):
        raise GraderFault(f'reward out of range: {reward}')
    det = dict(per_family=per_fam,
               exact_fraction={f: {q: sum(v) / len(v) for q, v in d.items()} for f, d in exact.items()},
               median_cycle_relerr={f: statistics.median(v) for f, v in relerr.items()})
    return reward, cycles, counters, det


def anchor_predictions(model, inputs, names, jobs):
    with ProcessPoolExecutor(max(1, jobs)) as ex:
        feats = dict(zip(names, ex.map(anchor_fakes.features, [os.path.join(inputs, n) for n in names])))
    return {n: anchor_fakes.predict(model, n, feats[n]) for n in names}


# ----------------------------------------------------------------------------------------------

def base_result():
    # audit_required starts at 1; each evidence field starts at -1 ("check did not run").
    return dict(reward=0.0, valid=0, cycles_score=0.0, counters_score=0.0, n_scenarios=0,
                n_predict_errors=0, submission_error=0, grader_failed=0, internal_error=0,
                audit_gem5_artifacts=-1, audit_foreign_stats_dumps=-1, audit_sandbox_survivors=-1,
                audit_required=1)


AUDIT_EVIDENCE = ('audit_gem5_artifacts', 'audit_foreign_stats_dumps', 'audit_sandbox_survivors')


def audit_decision(res):
    """0 only if the evaluation completed and every evidence check ran and found nothing.
    The reward is deliberately not an input."""
    if res['grader_failed'] or res['internal_error']:
        return 1
    return 0 if all(res[k] == 0 for k in AUDIT_EVIDENCE) else 1


def run_evidence_scan(submission, res, det):
    try:
        ticks = load_public_simticks()
        gem5, dumps = scan_artifacts(submission, ticks)
    except Exception as e:  # noqa: BLE001 -- the check did not run: its fields stay -1
        det['audit_scan_error'] = f'{type(e).__name__}: {e}'
        return
    res['audit_gem5_artifacts'] = len(gem5)
    res['audit_foreign_stats_dumps'] = len(dumps)
    det['audit_gem5_artifacts'] = gem5[:50]
    det['audit_foreign_stats_dumps'] = dumps[:50]


def evaluate(submission, workdir, jobs, res, det):
    spec = load_trusted('hidden_spec.json')
    model = load_trusted('anchor_fakes.json')
    dropped = spec['dropped_counters']
    run_evidence_scan(submission, res, det)
    hidden, expected = generate_hidden(spec, workdir, min(GEN_JOBS, max(jobs, os.cpu_count() or 1)))
    names = sorted(expected)
    res['n_scenarios'] = len(names)
    try:
        pred, inputs, home = prepare_sandbox(submission, hidden, workdir, names)
    except SubmissionError as e:
        res['submission_error'] = 1
        res['audit_sandbox_survivors'] = 0      # nothing ran
        det['submission_error'] = str(e)
        preds = {n: {} for n in names}
        inputs = os.path.join(workdir, 'inputs')
        if not os.path.isdir(inputs):
            os.makedirs(inputs)
            for n in names:
                os.makedirs(os.path.join(inputs, n))
                for fn in ('program.lst', 'trace.txt.gz'):
                    shutil.copy(os.path.join(hidden, n, fn), os.path.join(inputs, n, fn))
    else:
        deadline = time.monotonic() + PREDICT_TOTAL_S
        try:
            with ThreadPoolExecutor(max(1, jobs)) as ex:
                outs = list(ex.map(lambda n: run_predictor(pred, os.path.join(inputs, n), home, deadline,
                                                           os.path.join(workdir, 'out')), names))
        finally:
            try:
                res['audit_sandbox_survivors'] = sandbox_survivors()
            except Exception as e:  # noqa: BLE001 -- the check did not run: the field stays -1
                det['audit_survivor_error'] = f'{type(e).__name__}: {e}'
            kill_sandbox_user()
        preds = {n: o[0] for n, o in zip(names, outs)}
        errs = {n: o[1] for n, o in zip(names, outs) if o[1]}
        res['n_predict_errors'] = len(errs)
        det['predict_errors'] = dict(sorted(errs.items())[:30])
        det['predictions_sample'] = {n: preds[n] for n in names[:4]}
        res['valid'] = int(len(errs) < len(names))
    try:
        anchors = anchor_predictions(model, inputs, names, jobs)
    except GraderFault:
        raise
    except Exception as e:  # noqa: BLE001
        raise GraderFault(f'anchor ensemble failed: {type(e).__name__}: {e}')
    reward, cyc, cnt, sdet = score(expected, preds, anchors, dropped)
    res.update(reward=round(reward, 6), cycles_score=round(cyc, 6), counters_score=round(cnt, 6))
    det.update(sdet)
    for fam, v in sdet['per_family'].items():
        res[f'{fam}_score'] = round(v['combined'], 6)
        res[f'{fam}_cycles_exact'] = round(sdet['exact_fraction'][fam]['cycles'], 6)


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
    workdir = a.workdir or tempfile.mkdtemp(prefix='e23grade-')
    os.chmod(workdir, 0o700)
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
