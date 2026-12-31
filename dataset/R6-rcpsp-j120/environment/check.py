#!/usr/bin/env python3
"""Self-check for an RCPSP submission directory.

    python3 /app/check.py [DIR] [--out FILE]      (default DIR: /app/submission)

For every instance listed in /app/data/instances.txt it reads DIR/<name>.txt and checks:
  1. the file is a regular file (not a symlink), ASCII, at most 65536 bytes;
  2. it holds exactly 122 non-negative decimal integers without sign or leading zeros
     (whitespace separated, '#' starts a comment), each at most 1000000: S_1 .. S_122;
  3. every precedence relation j -> i has S_i >= S_j + d_j;
  4. at every time t and for every resource k, the jobs with S_j <= t < S_j + d_j use at most
     the capacity R_k.
It prints one JSON object: "valid" (1 only if all instances are present and feasible),
"total_makespan" (sum over the instances, valid bundles only), "n_feasible", "n_invalid",
the first errors, and the makespan of every feasible instance. With --out it also writes the
same JSON to FILE. Exit code 0 if valid, 1 otherwise.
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
            with open(os.path.join(data, nm + '.sm'), 'rb') as fh:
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


def main(argv=None):
    ap = argparse.ArgumentParser(description='RCPSP submission self-check')
    ap.add_argument('submission', nargs='?', default=DEFAULT_SUBMISSION)
    ap.add_argument('--out')
    a = ap.parse_args(argv)
    res = {'valid': 0, 'total_makespan': None, 'n_instances': N_INSTANCES,
           'n_feasible': 0, 'n_invalid': 0, 'errors': [], 'makespan': {}}
    try:
        instances = load_instances()
        makespans, errors = check_directory(a.submission, instances)
        res.update(n_feasible=len(makespans), n_invalid=len(errors), makespan=makespans,
                   errors=[f'{nm}: {e}' for nm, e in list(errors.items())[:MAX_REPORTED_ERRORS]])
        if not errors:
            res.update(valid=1, total_makespan=sum(makespans.values()))
    except SubmissionError as exc:
        res['errors'] = [str(exc)]
    except GraderFault as exc:
        res['errors'] = ['problem data in /app/data is damaged: ' + str(exc)]
    out = json.dumps(res)
    print(out)
    if a.out:
        with open(a.out, 'w') as fh:
            fh.write(out + '\n')
    return 0 if res['valid'] else 1


if __name__ == '__main__':
    sys.exit(main())
