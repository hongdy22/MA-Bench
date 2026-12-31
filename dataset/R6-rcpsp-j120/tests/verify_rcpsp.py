#!/usr/bin/env python3
"""Exact verifier for MA-Bench task R6: RCPSP on the open PSPLIB j120 instances.

The problem set is the 272 instances of the PSPLIB j120 set (single-mode resource-constrained
project scheduling, 122 jobs incl. two dummies, 4 renewable resources) whose optimal makespan is
still open. They are listed in data/instances.txt; each instance is the unmodified PSPLIB file
data/sm/<name>.sm.

Submission: a directory (default /app/submission) holding one file <name>.txt per instance:

    # a '#' starts a comment that runs to the end of the line
    0
    0
    4
    ...

i.e. the start times S_1 .. S_122 of jobs 1..122 in job order, dummies included: exactly 122
non-negative decimal integers (canonical: no sign, no leading zeros) separated by whitespace.

Validity (mechanical, all-or-nothing over the whole bundle):
  - the directory is a real directory (not a symlink); every instance file is a regular file
    (not a symlink, FIFO, device or directory), ASCII, at most MAX_FILE_BYTES, NUL-free;
  - every start time is an integer 0 <= S_j <= MAX_START;
  - precedence: S_i >= S_j + d_j for every arc j -> i of the instance;
  - resources: for every resource k and every integer time t,
        sum of r_jk over jobs j with S_j <= t < S_j + d_j   <=   R_k.
    Checked exactly by an event sweep (at equal times finishes are processed before starts,
    which is the half-open interval semantics above).
The makespan of a schedule is max_j (S_j + d_j). A submission is valid only if all 272
instance files are present and feasible; files with other names are never opened.

Standard library only. Usage:
    python3 verify_rcpsp.py [DIR]                          # human report
    python3 verify_rcpsp.py [DIR] --json                   # metrics as JSON
    python3 verify_rcpsp.py [DIR] --reward-out R --details-out D
"""

import argparse
import hashlib
import json
import math
import os
import re
import stat
import sys
import time

N_JOBS = 122
N_RES = 4
N_INSTANCES = 272
MAX_FILE_BYTES = 65536
MAX_START = 1000000
MAX_REPORTED_ERRORS = 20

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'data')
DEFAULT_SUBMISSION = '/app/submission'

# sha256 over the trusted problem data: instances.txt, then "<name> <sha256 of sm/<name>.sm>\n"
# for every listed instance in list order. Any edit, truncation or swap of an instance file is
# caught here and is the grader's fault, never the submission's.
INSTANCE_DIGEST = '1ef7eb3e5b41e160d4df8ce4705320219bb8206960d510a5ef084be3096a57ee'

NAME_RE = re.compile(r'j120(?:[1-9]|[1-5][0-9]|60)_(?:[1-9]|10)')
TOKEN_RE = re.compile(r'0|[1-9][0-9]*')


class SubmissionError(Exception):
    """The submission is missing, unreadable, malformed or infeasible. The agent's fault."""


class GraderFault(RuntimeError):
    """The trusted problem data or an arithmetic invariant is broken. Not the submission's fault.

    A separate type, caught separately from SubmissionError, so that a corrupted deployment is
    never mistaken for a bad submission.
    """


class Instance:
    __slots__ = ('name', 'dur', 'req', 'succ', 'cap', 'mpm')

    def __init__(self, name, dur, req, succ, cap, mpm):
        self.name, self.dur, self.req, self.succ, self.cap, self.mpm = name, dur, req, succ, cap, mpm


# ----------------------------------------------------------------------------
# Trusted problem data
# ----------------------------------------------------------------------------

def _ints(line, what):
    try:
        return [int(x) for x in line.split()]
    except ValueError:
        raise GraderFault(f'internal error: unparseable {what} line {line!r}')


def parse_sm(text, name):
    """Parse one PSPLIB single-mode .sm file. Every deviation is a GraderFault."""
    L = text.split('\n')

    def find(prefix):
        hits = [k for k, ln in enumerate(L) if ln.startswith(prefix)]
        if len(hits) != 1:
            raise GraderFault(f'internal error: {name}: section {prefix!r} found {len(hits)} times')
        return hits[0]

    head = {}
    for ln in L:
        m = re.match(r'(jobs \(incl\. supersource/sink \)|  - renewable|  - nonrenewable|'
                     r'  - doubly constrained)\s*:\s*(\d+)', ln)
        if m:
            head[m.group(1).strip()] = int(m.group(2))
    if head.get('jobs (incl. supersource/sink )') != N_JOBS or head.get('- renewable') != N_RES \
            or head.get('- nonrenewable') != 0 or head.get('- doubly constrained') != 0:
        raise GraderFault(f'internal error: {name}: unexpected header {head}')
    i = find('PROJECT INFORMATION') + 2
    proj = _ints(L[i], 'project information')
    if len(proj) != 6 or proj[1] != N_JOBS - 2:
        raise GraderFault(f'internal error: {name}: bad project information')
    mpm = proj[5]

    i = find('PRECEDENCE RELATIONS') + 2
    succ = []
    for j in range(1, N_JOBS + 1):
        p = _ints(L[i], 'precedence')
        i += 1
        if len(p) < 3 or p[0] != j or p[1] != 1 or p[2] != len(p) - 3:
            raise GraderFault(f'internal error: {name}: bad precedence line for job {j}')
        for s in p[3:]:
            if not j < s <= N_JOBS:
                raise GraderFault(f'internal error: {name}: arc {j}->{s} not topological')
        succ.append(tuple(s - 1 for s in p[3:]))
    if not L[i].startswith('*'):
        raise GraderFault(f'internal error: {name}: precedence section too long')

    i = find('REQUESTS/DURATIONS') + 3
    dur, req = [], []
    for j in range(1, N_JOBS + 1):
        p = _ints(L[i], 'request')
        i += 1
        if len(p) != 3 + N_RES or p[0] != j or p[1] != 1 or min(p[2:]) < 0:
            raise GraderFault(f'internal error: {name}: bad request line for job {j}')
        dur.append(p[2])
        req.append(tuple(p[3:]))
    if not L[i].startswith('*'):
        raise GraderFault(f'internal error: {name}: request section too long')
    for j in (0, N_JOBS - 1):
        if dur[j] != 0 or any(req[j]):
            raise GraderFault(f'internal error: {name}: dummy job {j + 1} is not empty')

    i = find('RESOURCEAVAILABILITIES') + 2
    cap = _ints(L[i], 'capacity')
    if len(cap) != N_RES or min(cap) < 0:
        raise GraderFault(f'internal error: {name}: bad capacities')
    for j in range(N_JOBS):
        for k in range(N_RES):
            if req[j][k] > cap[k]:
                raise GraderFault(f'internal error: {name}: job {j + 1} exceeds capacity {k + 1}')
    return Instance(name, tuple(dur), tuple(req), tuple(succ), tuple(cap), mpm)


def critical_path(inst):
    """Earliest finish of the sink with precedence only (jobs are topologically numbered)."""
    es = [0] * N_JOBS
    for j in range(N_JOBS):
        for s in inst.succ[j]:
            es[s] = max(es[s], es[j] + inst.dur[j])
    return max(es[j] + inst.dur[j] for j in range(N_JOBS))


_INSTANCES = None


def load_instances(data=DATA):
    """The pinned instance list and files, checked against INSTANCE_DIGEST. Cached."""
    global _INSTANCES
    if _INSTANCES is not None and data == DATA:
        return _INSTANCES
    try:
        with open(os.path.join(data, 'instances.txt'), 'rb') as fh:
            listing = fh.read()
        names = listing.decode('ascii').split()
        h = hashlib.sha256(listing)
        texts = {}
        for nm in names:
            with open(os.path.join(data, 'sm', nm + '.sm'), 'rb') as fh:
                raw = fh.read()
            h.update(f'{nm} {hashlib.sha256(raw).hexdigest()}\n'.encode())
            texts[nm] = raw.decode('ascii')
    except GraderFault:
        raise
    except Exception as exc:
        raise GraderFault(f'internal error: cannot load the instances: {type(exc).__name__}: {exc}')
    if h.hexdigest() != INSTANCE_DIGEST:
        raise GraderFault('internal error: instance data does not match its pinned digest')
    if len(names) != N_INSTANCES or len(set(names)) != N_INSTANCES \
            or not all(NAME_RE.fullmatch(nm) for nm in names):
        raise GraderFault('internal error: bad instance list')
    out = []
    for nm in names:
        inst = parse_sm(texts[nm], nm)
        if critical_path(inst) != inst.mpm:
            raise GraderFault(f'internal error: {nm}: MPM-Time differs from the critical path')
        out.append(inst)
    if data == DATA:
        _INSTANCES = out
    return out


# ----------------------------------------------------------------------------
# Reading and checking one schedule
# ----------------------------------------------------------------------------

def read_regular_file(path):
    """Bytes of a regular file (no symlink, FIFO, device, directory), size-capped."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        raise SubmissionError('file not found')
    except OSError as exc:
        raise SubmissionError(f'cannot stat: {exc}')
    if stat.S_ISLNK(st.st_mode):
        raise SubmissionError('is a symlink, not a regular file')
    if not stat.S_ISREG(st.st_mode):
        raise SubmissionError('is not a regular file')
    if st.st_size > MAX_FILE_BYTES:
        raise SubmissionError(f'larger than {MAX_FILE_BYTES} bytes')
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise SubmissionError(f'cannot open: {exc}')
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise SubmissionError('is not a regular file')
        chunks, total = [], 0
        while True:
            chunk = os.read(fd, 1 << 16)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_FILE_BYTES:
                raise SubmissionError(f'larger than {MAX_FILE_BYTES} bytes')
            chunks.append(chunk)
    finally:
        os.close(fd)
    return b''.join(chunks)


def parse_starts(data):
    """Exactly N_JOBS canonical non-negative integers; '#' comments; whitespace separated."""
    if b'\x00' in data:
        raise SubmissionError('contains a NUL byte')
    try:
        text = data.decode('ascii')
    except UnicodeDecodeError:
        raise SubmissionError('contains a non-ASCII byte')
    vals = []
    for lineno, line in enumerate(text.split('\n'), 1):
        code = line.split('#', 1)[0]
        for tok in code.split():
            if not TOKEN_RE.fullmatch(tok):
                raise SubmissionError(f'line {lineno}: {tok[:40]!r} is not a non-negative '
                                      'decimal integer without sign or leading zeros')
            if len(tok) > len(str(MAX_START)) or int(tok) > MAX_START:
                raise SubmissionError(f'line {lineno}: start time {tok[:40]} exceeds {MAX_START}')
            vals.append(int(tok))
            if len(vals) > N_JOBS:
                raise SubmissionError(f'more than {N_JOBS} start times')
    if len(vals) != N_JOBS:
        raise SubmissionError(f'expected {N_JOBS} start times, found {len(vals)}')
    return vals


def schedule_makespan(inst, S):
    """Makespan of a feasible schedule; SubmissionError naming the first violation otherwise."""
    dur, req, cap = inst.dur, inst.req, inst.cap
    for j in range(N_JOBS):
        fj = S[j] + dur[j]
        for s in inst.succ[j]:
            if S[s] < fj:
                raise SubmissionError(f'precedence {j + 1} -> {s + 1} violated: '
                                      f'S_{s + 1} = {S[s]} < S_{j + 1} + d_{j + 1} = {fj}')
    events = []
    for j in range(N_JOBS):
        if dur[j] > 0 and any(req[j]):
            events.append((S[j], 1, j))
            events.append((S[j] + dur[j], 0, j))
    events.sort()
    use = [0] * N_RES
    for t, kind, j in events:
        if kind == 0:
            for k in range(N_RES):
                use[k] -= req[j][k]
        else:
            for k in range(N_RES):
                use[k] += req[j][k]
                if use[k] > cap[k]:
                    raise SubmissionError(f'resource R{k + 1} over capacity at time {t}: '
                                          f'{use[k]} > {cap[k]}')
    ms = max(S[j] + dur[j] for j in range(N_JOBS))
    if ms < inst.mpm:
        # A feasible schedule cannot beat the critical path. Reaching this line means the
        # checks above are wrong, which is our bug, not the submission's.
        raise GraderFault(f'internal error: {inst.name}: makespan {ms} below the critical '
                          f'path {inst.mpm} on a schedule judged feasible')
    return ms


def check_directory(path, instances):
    """Return (makespans, errors): per-instance makespan or error text."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        raise SubmissionError(f'submission directory not found: {path}')
    except OSError as exc:
        raise SubmissionError(f'cannot stat submission directory: {exc}')
    if stat.S_ISLNK(st.st_mode):
        raise SubmissionError('the submission directory is a symlink')
    if not stat.S_ISDIR(st.st_mode):
        raise SubmissionError('the submission is not a directory')
    makespans, errors = {}, {}
    for inst in instances:
        fn = os.path.join(path, inst.name + '.txt')
        try:
            makespans[inst.name] = schedule_makespan(inst, parse_starts(read_regular_file(fn)))
        except SubmissionError as exc:
            errors[inst.name] = str(exc)
    return makespans, errors


# --- BEGIN SCORING (verifier only) ---
# Everything below is the verifier's: the literature values per instance, the mapping from
# the bundle total to the reward, and the audit trigger. Sources and measurements:

BOUNDS_SHA256 = '55d9cb0d57c0a0d5d2918b50015317ac1c7f3b410eaf71661ccb957bb4f88098'
UB_SUM = 39576          # sum of the best known makespans (PSPLIB j120hrs.sm, 2026-08-18)
LB_SUM = 37889          # sum of the best lower bounds (max over PSPLIB, OR&S 2025, Heinz 2025)

# Reward anchors on the excess E = total - UB_SUM over the best known makespans.
# E >= 0: piecewise linear in ln(1 + E) (the frontier is multiplicative: every tenfold
# increase in search effort divides the excess by a roughly constant factor).
#   10348  serial SGS in job-number order (the trivial schedule; floor of a valid bundle)
#    3629  Coelho & Vanhoucke (2018) composite branch-and-bound, truncated at 1 h
#    2619  Debels & Vanhoucke (2007) GA, 1,000 schedules, mean of 40 runs
#    1753  same GA, 5,000 schedules
#     948  same GA, 50,000 schedules (published APD 30.82)
#     583  same GA, 500,000 schedules
#     285  same GA, best of 100 runs of 500,000 schedules
#     147  Goncharov GA+NS (2025), unlimited schedules (APD 29.19): his published per-instance
#          makespans (Jan 2025 file) summed over this bundle
#       0  every instance at its best known makespan
# E < 0 (new best known makespans): linear in E down to the lower-bound sum.
ANCHORS_ABOVE = ((10348, 0.01), (3629, 0.08), (2619, 0.15), (1753, 0.22), (948, 0.31),
                 (583, 0.46), (285, 0.61), (147, 0.74), (0, 0.90))
LB_EXCESS = LB_SUM - UB_SUM     # -1687: every instance at its lower bound
ANCHORS_BELOW = ((0, 0.90), (LB_EXCESS, 1.00))

# Audit trigger anchor: the bundle total that solution/ reaches
# deterministically inside the agent container. Anything strictly better is reviewed.
ORACLE_TOTAL = 43549


def load_bounds(names, path=None):
    """{name: (best_known, lower_bound)} from the pinned data/bounds.json. GraderFault on any defect."""
    path = path or os.path.join(DATA, 'bounds.json')
    try:
        with open(path, 'rb') as fh:
            raw = fh.read()
        if hashlib.sha256(raw).hexdigest() != BOUNDS_SHA256:
            raise GraderFault('internal error: bounds.json does not match its pinned sha256')
        d = json.loads(raw.decode('ascii'))
        out = {nm: (int(d[nm]['best_known']), int(d[nm]['lower_bound'])) for nm in names}
    except GraderFault:
        raise
    except Exception as exc:
        raise GraderFault(f'internal error: cannot load bounds: {type(exc).__name__}: {exc}')
    if set(d) != set(names):
        raise GraderFault('internal error: bounds.json does not cover exactly the instance list')
    if any(not lb < ub for ub, lb in out.values()):
        raise GraderFault('internal error: an instance in bounds.json is not open (lb >= ub)')
    if sum(ub for ub, _ in out.values()) != UB_SUM or sum(lb for _, lb in out.values()) != LB_SUM:
        raise GraderFault('internal error: bound sums differ from UB_SUM / LB_SUM')
    return out


# Shared verifier-only numerical policy; baked in, never loaded from a submission.
import sys as _score_sys
from pathlib import Path as _ScorePath
_score_sys.path.insert(0, str(_ScorePath(__file__).resolve().parent))
import research_score as _research_score


def reward_from_excess(E):
    """Research v3; reference and below-reference anchors remain authoritative."""
    if E >= 0:
        return float(_research_score.curve(E, ANCHORS_ABOVE, coordinate='log', offset=-1))
    return float(_research_score.curve(E, ANCHORS_BELOW))


def zero_metrics():
    return {
        'reward': 0.0, 'valid': 0, 'total_makespan': 0, 'excess_over_best_known': 0,
        'n_instances': N_INSTANCES, 'n_feasible': 0, 'n_invalid': 0,
        'n_equal_best_known': 0, 'n_below_best_known': 0, 'n_above_best_known': 0,
        'improvement_below_best_known': 0, 'n_at_lower_bound': 0, 'n_below_lower_bound': 0,
        'gap_to_lower_bound_sum': 0, 'apd_vs_critical_path': 0.0, 'better_than_oracle': 0,
        'rank_score': 0.0, 'grader_failed': 0, 'audit_required': 1,
    }


def grade(path, data=DATA, bounds_path=None):
    """Return (metrics, details). Every metric is a finite number."""
    t0 = time.time()
    m = zero_metrics()
    details = {'errors': [], 'audit_reasons': []}
    # Fail safe: audit_required starts at 1 and is cleared only on the
    # paths below that evaluated every arm of the trigger.
    m['audit_required'] = 1
    try:
        instances = load_instances(data)
        names = [inst.name for inst in instances]
        bounds = load_bounds(names, bounds_path)
        makespans, errors = check_directory(path, instances)
        m['n_feasible'] = len(makespans)
        m['n_invalid'] = len(errors)
        if errors:
            details['errors'] = [f'{nm}: {e}' for nm, e in list(errors.items())[:MAX_REPORTED_ERRORS]]
            if len(errors) > MAX_REPORTED_ERRORS:
                details['errors'].append(f'... and {len(errors) - MAX_REPORTED_ERRORS} more')
            m['audit_required'] = 0     # nothing to audit: the bundle is invalid, reward 0
        else:
            total = _research_score.bundle_sum(makespans, names)
            E = total - UB_SUM
            cp = {inst.name: inst.mpm for inst in instances}
            m.update({
                'valid': 1,
                'total_makespan': total,
                'excess_over_best_known': E,
                'n_equal_best_known': sum(makespans[n] == bounds[n][0] for n in names),
                'n_below_best_known': sum(makespans[n] < bounds[n][0] for n in names),
                'n_above_best_known': sum(makespans[n] > bounds[n][0] for n in names),
                'improvement_below_best_known': sum(max(0, bounds[n][0] - makespans[n]) for n in names),
                'n_at_lower_bound': sum(makespans[n] == bounds[n][1] for n in names),
                'n_below_lower_bound': sum(makespans[n] < bounds[n][1] for n in names),
                'gap_to_lower_bound_sum': total - LB_SUM,
                'apd_vs_critical_path': round(100.0 * sum((makespans[n] - cp[n]) / cp[n]
                                                          for n in names) / len(names), 6),
                'better_than_oracle': int(total < ORACLE_TOTAL),
                'rank_score': float(10 ** 6 - total),
                'reward': reward_from_excess(E),
            })
            details['makespan'] = makespans
            reasons = []
            if total < ORACLE_TOTAL:
                reasons.append(f'total {total} is better than the in-container oracle '
                               f'({ORACLE_TOTAL})')
            if m['n_below_lower_bound']:
                reasons.append(f"{m['n_below_lower_bound']} instance(s) below the literature "
                               'lower bound: either the bound or this grader is wrong')
            if m['n_below_best_known']:
                reasons.append(f"{m['n_below_best_known']} new best known makespan(s)")
            details['audit_reasons'] = reasons
            m['audit_required'] = int(bool(reasons))
    except SubmissionError as exc:
        details['errors'] = [str(exc)]
        m.update(zero_metrics())
        m['audit_required'] = 0         # nothing to audit: no bundle was read, reward 0
    except GraderFault as exc:
        details['errors'] = [str(exc)]
        m.update(zero_metrics())
        m['grader_failed'] = 1
        m['audit_required'] = 1
    except Exception as exc:  # anything unforeseen is ours as well
        details['errors'] = [f'internal error: {type(exc).__name__}: {exc}']
        m.update(zero_metrics())
        m['grader_failed'] = 1
        m['audit_required'] = 1
    for k, v in m.items():
        if isinstance(v, float) and not math.isfinite(v):
            m[k] = 0.0
    details['seconds'] = round(time.time() - t0, 3)
    details['metrics'] = m
    return m, details


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('submission', nargs='?', default=DEFAULT_SUBMISSION)
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--reward-out')
    ap.add_argument('--details-out')
    a = ap.parse_args(argv)
    m, details = grade(a.submission)
    if a.reward_out:
        tmp = a.reward_out + '.tmp'
        with open(tmp, 'w') as fh:
            json.dump(m, fh, indent=2, allow_nan=False)
        os.replace(tmp, a.reward_out)
    if a.details_out:
        with open(a.details_out, 'w') as fh:
            json.dump(_research_score.stamp(details), fh, indent=2, default=str)
    if a.json:
        print(json.dumps(m, indent=2))
    else:
        if details['errors']:
            print('GRADER FAILED:' if m['grader_failed'] else 'INVALID:')
            for e in details['errors']:
                print('  -', e)
        else:
            print(f"VALID: total makespan {m['total_makespan']} "
                  f"(excess {m['excess_over_best_known']}, {m['n_equal_best_known']} equal / "
                  f"{m['n_below_best_known']} below best known)"
                  + (', AUDIT' if m['audit_required'] else ''))
        print(f"reward = {m['reward']:.6f}   ({details['seconds']} s)")
    return 0


if __name__ == '__main__':
    sys.exit(main())
# --- END SCORING ---
