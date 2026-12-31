#!/usr/bin/env python3
"""MA-Bench R8 (Thomson problem, twelve numbers of charges on the sphere) verifier.

    python3 verify_thomson.py SUBMISSION_DIR [--reward-out F] [--details-out F]

SUBMISSION_DIR holds one coordinate file per target, named <target>.xyz (the target list
is TARGETS below and /app/targets/targets.txt in the agent image). Every target is an
independent problem and is checked on its own: a missing or malformed file invalidates
that target only.

Points are projected radially onto the unit sphere (p = x / |x|); the energy
is E = sum_{i<j} 1 / |p_i - p_j| (unit charges, Coulomb units).

The energy is computed twice, by two independent routines (different formulas and loop
orders, both with exactly rounded summation); a disagreement is a fault of this grader,
never of the submission.

Everything above the BEGIN SCORING sentinel is also the agent-side self-check
(which also defines the agent-facing environment/targets/check.py); everything
below it is verifier-only. Pure standard library.
"""
import argparse
import json
import math
import os
import re
import stat
import sys

SYSTEM = 'thomson'
TARGETS = [
    {"id": "N470", "n": 470},
    {"id": "N510", "n": 510},
    {"id": "N550", "n": 550},
    {"id": "N582", "n": 582},
    {"id": "N672", "n": 672},
    {"id": "N752", "n": 752},
    {"id": "N842", "n": 842},
    {"id": "N942", "n": 942},
    {"id": "N1152", "n": 1152},
    {"id": "N1382", "n": 1382},
    {"id": "N1632", "n": 1632},
    {"id": "N2000", "n": 2000},
]
MAX_FILE_BYTES = 1 << 20
COORD_LIMIT = 1000.0
MIN_DISTANCE = 1e-3
RHO = 14.0
NUMBER = re.compile(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?')


class SubmissionError(Exception):
    """The submitted file for one target is not a valid configuration."""


class GraderFault(Exception):
    """An internal error of this program (a cross-check failed), not a property of the submission."""


def file_name(target):
    return target['id'] + '.xyz'


def read_file(path):
    """Read one submission file strictly: a regular file (not a symlink), ASCII, bounded."""
    name = os.path.basename(path)
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        raise SubmissionError(f'missing file {name}')
    except OSError as exc:
        raise SubmissionError(f'cannot stat {name}: {exc}')
    if stat.S_ISLNK(st.st_mode):
        raise SubmissionError(f'{name} is a symbolic link')
    if not stat.S_ISREG(st.st_mode):
        raise SubmissionError(f'{name} is not a regular file')
    if st.st_size > MAX_FILE_BYTES:
        raise SubmissionError(f'{name} is larger than {MAX_FILE_BYTES} bytes')
    with open(path, 'rb') as fh:
        raw = fh.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise SubmissionError(f'{name} is larger than {MAX_FILE_BYTES} bytes')
    try:
        return raw.decode('ascii')
    except UnicodeDecodeError:
        raise SubmissionError(f'{name} is not ASCII')


def parse_xyz(text, target):
    """One particle per non-blank line: `x y z` (or `T x y z`, T in {A, B}, for typed
    systems); `#` starts a comment that runs to the end of the line."""
    typed = SYSTEM == 'blj'
    rows = []
    for lineno, line in enumerate(text.replace('\r\n', '\n').split('\n'), 1):
        body = line.split('#', 1)[0].strip()
        if not body:
            continue
        parts = body.split()
        if typed:
            if len(parts) != 4 or parts[0] not in ('A', 'B'):
                raise SubmissionError(f'line {lineno}: expected "A x y z" or "B x y z"')
            kind, nums = parts[0], parts[1:]
        else:
            if len(parts) != 3:
                raise SubmissionError(f'line {lineno}: expected three numbers "x y z"')
            kind, nums = None, parts
        xyz = []
        for tok in nums:
            if not NUMBER.fullmatch(tok):
                raise SubmissionError(f'line {lineno}: {tok[:40]!r} is not a decimal number')
            v = float(tok)
            if not math.isfinite(v) or abs(v) > COORD_LIMIT:
                raise SubmissionError(f'line {lineno}: coordinate {tok[:40]!r} is not finite '
                                      f'or exceeds {COORD_LIMIT:g} in magnitude')
            xyz.append(v)
        rows.append((kind, tuple(xyz)))
    if len(rows) != target['n']:
        raise SubmissionError(f'expected {target["n"]} particles, got {len(rows)}')
    return rows


def positions(rows):
    """Cartesian positions used by the energy; on the sphere every point is projected
    radially onto the unit sphere first."""
    if SYSTEM != 'thomson':
        return [xyz for _, xyz in rows]
    out = []
    for _, (x, y, z) in rows:
        r = math.sqrt(x * x + y * y + z * z)
        if not r > 1e-6:
            raise SubmissionError('a point at (or within 1e-6 of) the origin cannot be projected')
        out.append((x / r, y / r, z / r))
    return out


def sigma2_table(target):
    s = float(target.get('s', '1'))
    sab = (1.0 + s) / 2.0
    return {('A', 'A'): 1.0, ('B', 'B'): s * s, ('A', 'B'): sab * sab, ('B', 'A'): sab * sab}


def pair_terms_route1(pts, kinds, target):
    """Route 1: i-major loop, squared distances, closed forms in d^2 (and exp for Morse)."""
    n = len(pts)
    sig2 = sigma2_table(target) if SYSTEM == 'blj' else None
    rows = []
    dmin2 = math.inf
    lim2 = MIN_DISTANCE * MIN_DISTANCE
    for i in range(n):
        xi, yi, zi = pts[i]
        acc = []
        for j in range(i + 1, n):
            xj, yj, zj = pts[j]
            dx = xi - xj
            dy = yi - yj
            dz = zi - zj
            d2 = dx * dx + dy * dy + dz * dz
            if d2 < dmin2:
                dmin2 = d2
            if d2 < lim2:
                raise SubmissionError(f'particles {i + 1} and {j + 1} are '
                                      f'{math.sqrt(d2):.3g} apart, closer than {MIN_DISTANCE:g}')
            if SYSTEM == 'thomson':
                acc.append(1.0 / math.sqrt(d2))
            elif SYSTEM == 'morse':
                e = math.exp(RHO * (1.0 - math.sqrt(d2)))
                acc.append(e * (e - 2.0))
            else:
                s2 = 1.0 if sig2 is None else sig2[(kinds[i], kinds[j])]
                q = (s2 / d2) ** 3
                acc.append(4.0 * (q * q - q))
        rows.append(math.fsum(acc))
    return math.fsum(rows), math.sqrt(dmin2) if n > 1 else math.inf


def pair_terms_route2(pts, kinds, target):
    """Route 2: j-major loop, explicit distance r, different algebraic forms:
    Thomson 1/sqrt(2 - 2 p_i.p_j) (unit vectors), LJ 4 (r^-12 - r^-6) via pow,
    Morse (e^{rho(1-r)} - 1)^2 - 1 via expm1."""
    n = len(pts)
    s = float(target.get('s', '1'))
    cols = []
    for j in range(n):
        xj, yj, zj = pts[j]
        acc = []
        for i in range(j):
            xi, yi, zi = pts[i]
            if SYSTEM == 'thomson':
                c = xi * xj + yi * yj + zi * zj
                d2 = 2.0 - 2.0 * c
                if d2 <= 0.0:
                    raise GraderFault('route 2 found coincident points that route 1 accepted')
                acc.append(1.0 / math.sqrt(d2))
                continue
            r = math.sqrt((xi - xj) ** 2 + (yi - yj) ** 2 + (zi - zj) ** 2)
            if SYSTEM == 'morse':
                m1 = math.expm1(RHO * (1.0 - r))
                acc.append(m1 * m1 - 1.0)
            else:
                if SYSTEM == 'blj':
                    ki, kj = kinds[i], kinds[j]
                    sig = 1.0 if ki == kj == 'A' else (s if ki == kj == 'B' else (1.0 + s) / 2.0)
                else:
                    sig = 1.0
                x = sig / r
                acc.append(4.0 * (math.pow(x, 12) - math.pow(x, 6)))
        cols.append(math.fsum(acc))
    return math.fsum(cols)


def energy(rows, target):
    pts = positions(rows)
    kinds = [k for k, _ in rows]
    e1, dmin = pair_terms_route1(pts, kinds, target)
    e2 = pair_terms_route2(pts, kinds, target)
    if not (math.isfinite(e1) and math.isfinite(e2)):
        raise GraderFault('non-finite energy from a configuration that passed the checks')
    if abs(e1 - e2) > 1e-9 * max(1.0, abs(e1)):
        raise GraderFault(f'the two energy routines disagree ({e1!r} vs {e2!r})')
    info = {'valid': 1, 'energy': e1, 'min_distance': round(dmin, 9)}
    if SYSTEM == 'blj':
        info['n_B'] = sum(1 for k in kinds if k == 'B')
    return info


def check_target(sub_dir, target):
    text = read_file(os.path.join(sub_dir, file_name(target)))
    rows = parse_xyz(text, target)
    return rows, energy(rows, target)


def check(sub_dir):
    """Mechanical check of every target: {id: (rows or None, info)}."""
    if os.path.islink(sub_dir):
        raise SubmissionError('the submission directory is a symbolic link')
    if not os.path.isdir(sub_dir):
        raise SubmissionError('the submission directory does not exist')
    out = {}
    for target in TARGETS:
        try:
            out[target['id']] = check_target(sub_dir, target)
        except SubmissionError as exc:
            out[target['id']] = (None, {'valid': 0, 'error': str(exc)})
    return out


# --- BEGIN SCORING (verifier only) ---
#
# Target-pool aggregation (research_score.construction_pool). For target i with verified energy E_i:
#
#   q_i = 1                                         if E_i <= RECORD_i + TOLERANCE
#   q_i = clamp((BASELINE_i - E_i) / (BASELINE_i - RECORD_i), 0, 1)   otherwise (< 1)
#   q_i = 0                                         missing or invalid file
#
#   reward = (#{q_i = 1} + mean_i q_i) / (N + 1),   N = len(TARGETS)
#
# One target at (or below) its putative global minimum contributes 1/(N+1) plus its share
# of the mean; any portfolio without such a target stays below 1/(N+1). RECORD_i is the
# lowest published energy; BASELINE_i is what
# solution/oracle.py reaches inside the agent container (frozen, deterministic), which is
# also the audit anchor.
RECORD = {
    "N470": 104822.88632427865,
    "N510": 123689.3168005426,
    "N550": 144126.09279999923,
    "N582": 161607.1761347222,
    "N672": 216169.9939946974,
    "N752": 271360.9889195859,
    "N842": 340985.6576387045,
    "N942": 427710.4477819954,
    "N1152": 641950.001818917,
    "N1382": 926576.1030329536,
    "N1632": 1295282.2378928696,
    "N2000": 1950575.5888845564,
}
BASELINE = {
    "N470": 104824.02245141414,
    "N510": 123689.94820590265,
    "N550": 144127.32232221717,
    "N582": 161608.7315151923,
    "N672": 216171.8391589752,
    "N752": 271362.73907019926,
    "N842": 340988.16625925526,
    "N942": 427712.6573288727,
    "N1152": 641959.5066125902,
    "N1382": 926586.0347915845,
    "N1632": 1295293.4215977201,
    "N2000": 1950589.692672849,
}
TOLERANCE = 1e-05

# Shared verifier-only numerical policy; baked in, never loaded from a submission.
import sys as _score_sys
from pathlib import Path as _ScorePath
_score_sys.path.insert(0, str(_ScorePath(__file__).resolve().parent))
import research_score as _research_score


def _tables_ok():
    ids = [t['id'] for t in TARGETS]
    if len(set(ids)) != len(ids) or set(RECORD) != set(ids) or set(BASELINE) != set(ids):
        raise GraderFault('record/baseline tables do not match the target list')
    for t in ids:
        if not (math.isfinite(RECORD[t]) and math.isfinite(BASELINE[t])
                and BASELINE[t] > RECORD[t] + 10 * TOLERANCE):
            raise GraderFault(f'baseline for {t} is not above its record')


def quality(tid, e):
    if e <= RECORD[tid] + TOLERANCE:
        return 1.0
    q = (BASELINE[tid] - e) / (BASELINE[tid] - RECORD[tid])
    return min(max(q, 0.0), math.nextafter(1.0, 0.0))


def audit_reasons(results):
    reasons = []
    for t in TARGETS:
        info = results[t['id']]
        if not info.get('valid'):
            continue
        if info['energy'] < BASELINE[t['id']] - TOLERANCE:
            reasons.append(f'{t["id"]}: energy {info["energy"]!r} below the in-container '
                           f'baseline ({BASELINE[t["id"]]!r})')
        if info['energy'] <= RECORD[t['id']] + TOLERANCE:
            reasons.append(f'{t["id"]}: energy at or below the lowest published value')
    return reasons


def key(tid):
    return re.sub(r'[^A-Za-z0-9_]', '', tid.replace('.', ''))


def grade(sub_dir):
    """Return (reward_json, details_json). Never raises."""
    m = {'reward': 0.0, 'valid': 0, 'n_valid': 0, 'n_matched': 0, 'n_beats_record': 0,
         'audit_required': 1, 'grader_failed': 0, 'quality_mean': 0.0}
    for t in TARGETS:
        k = key(t['id'])
        m[f'valid_{k}'] = 0
        m[f'energy_{k}'] = 0.0
        m[f'gap_{k}'] = 0.0
        m[f'quality_{k}'] = 0.0
        m[f'matched_{k}'] = 0
        m[f'beats_record_{k}'] = 0
    details = {'targets': {}}
    try:
        _tables_ok()
        try:
            checked = check(sub_dir)
        except SubmissionError as exc:
            checked = {t['id']: (None, {'valid': 0, 'error': str(exc)}) for t in TARGETS}
        results = {}
        qs = []
        for t in TARGETS:
            tid = t['id']
            k = key(tid)
            rows, info = checked[tid]
            info = dict(info)
            q = 0.0
            if rows is not None:
                e = info['energy']
                q = quality(tid, e)
                m[f'valid_{k}'] = 1
                m[f'energy_{k}'] = round(e, 9)
                m[f'gap_{k}'] = round(e - RECORD[tid], 9)
                m[f'matched_{k}'] = int(q == 1.0)
                m[f'beats_record_{k}'] = int(e < RECORD[tid] - TOLERANCE)
                info.update(record=RECORD[tid], baseline=BASELINE[tid],
                            gap=e - RECORD[tid], quality=q)
            m[f'quality_{k}'] = round(q, 9)
            qs.append(q)
            results[tid] = info
        details['targets'] = results
        m['n_valid'] = sum(m[f'valid_{key(t["id"])}'] for t in TARGETS)
        m['valid'] = int(m['n_valid'] == len(TARGETS))
        m['n_matched'] = sum(m[f'matched_{key(t["id"])}'] for t in TARGETS)
        m['n_beats_record'] = sum(m[f'beats_record_{key(t["id"])}'] for t in TARGETS)
        m['quality_mean'] = round(float(_research_score.fixed_mean(qs)), 9)
        m['reward'] = round(float(_research_score.construction_pool(qs)), 6)
        reasons = audit_reasons(results)
        details['audit_reasons'] = reasons
        m['audit_required'] = 1 if reasons else 0
    except GraderFault as exc:
        m.update(reward=0.0, valid=0, grader_failed=1, audit_required=1)
        details['internal_error'] = f'GraderFault: {exc}'
    except Exception as exc:  # noqa: BLE001 -- any surprise is ours, not the model's
        m.update(reward=0.0, valid=0, grader_failed=1, audit_required=1)
        details['internal_error'] = f'{type(exc).__name__}: {exc}'
    for k2, v in m.items():
        if isinstance(v, float) and not math.isfinite(v):
            m[k2] = 0.0
    return m, details


def main(argv=None):
    ap = argparse.ArgumentParser(description='R8 verifier')
    ap.add_argument('submission', nargs='?', default='/app/submission')
    ap.add_argument('--reward-out')
    ap.add_argument('--details-out')
    a = ap.parse_args(argv)
    m, details = grade(a.submission)
    text = json.dumps(m, sort_keys=True)
    if a.reward_out:
        with open(a.reward_out, 'w') as fh:
            fh.write(text + '\n')
    if a.details_out:
        with open(a.details_out, 'w') as fh:
            json.dump(_research_score.stamp(details), fh, indent=1, sort_keys=True)
            fh.write('\n')
    print(text)
    return 0


if __name__ == '__main__':
    sys.exit(main())
# --- END SCORING ---
