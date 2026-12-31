#!/usr/bin/env python3
"""MA-Bench R12 (dense packings of graded circles, radii proportional to sqrt(1), sqrt(2), ..., sqrt(N), in a square) verifier.

    python3 verify_packing.py SUBMISSION_DIR [--reward-out F] [--details-out F]

SUBMISSION_DIR holds one coordinate file per target, named P<N>.txt (the target list is
TARGETS below and /app/targets/targets.txt in the agent image): the N circle centres
c_1, ..., c_N, in this order, inside the unit container square [-1/2, 1/2]^2; circle k has
radius sqrt(k) s. Every target is an independent problem and is checked on its own: a missing
or malformed file invalidates that target only.

The scale is the largest s for which the circles are pairwise non-overlapping and inside
the container,

    s = min( min_{i<j} |c_i - c_j| / (sqrt(i) + sqrt(j)) ,  min_k g(c_k) / sqrt(k) ),
    g(c) = 1/2 - max(|x|, |y|)   (the distance from c = (x, y) to the boundary),

and the reported radius is that of the largest circle, r = sqrt(N) s; it must be positive. The
radius is computed twice (squared ratios with one square root at the end, and explicit
distances in a different loop order with the four sides taken one by one); a disagreement
is a fault of this grader, never of the submission.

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

TARGETS = [
    {"id": "P67", "n": 67},
    {"id": "P70", "n": 70},
    {"id": "P73", "n": 73},
    {"id": "P76", "n": 76},
    {"id": "P79", "n": 79},
    {"id": "P82", "n": 82},
    {"id": "P85", "n": 85},
    {"id": "P88", "n": 88},
    {"id": "P91", "n": 91},
    {"id": "P94", "n": 94},
    {"id": "P97", "n": 97},
    {"id": "P100", "n": 100},
]
MAX_FILE_BYTES = 1 << 20
NUMBER = re.compile(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?')


class SubmissionError(Exception):
    """The submitted file for one target is not a valid packing."""


class GraderFault(Exception):
    """An internal error of this program (a cross-check failed), not a property of the submission."""


def file_name(target):
    return target['id'] + '.txt'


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


def parse_xy(text, target):
    """One centre per non-blank line, circle 1 first: `x y`; `#` starts a comment to the end of the line."""
    rows = []
    for lineno, line in enumerate(text.replace('\r\n', '\n').split('\n'), 1):
        body = line.split('#', 1)[0].strip()
        if not body:
            continue
        parts = body.split()
        if len(parts) != 2:
            raise SubmissionError(f'line {lineno}: expected two numbers "x y"')
        xy = []
        for tok in parts:
            if not NUMBER.fullmatch(tok):
                raise SubmissionError(f'line {lineno}: {tok[:40]!r} is not a decimal number')
            v = float(tok)
            if not math.isfinite(v) or abs(v) > 1.0:
                raise SubmissionError(f'line {lineno}: coordinate {tok[:40]!r} is not finite '
                                      f'or exceeds 1 in magnitude')
            xy.append(v)
        rows.append(tuple(xy))
    if len(rows) != target['n']:
        raise SubmissionError(f'expected {target["n"]} centres, got {len(rows)}')
    return rows


def unit_radii(n):
    """Radius of circle k (k = 1..N) in units of the scale s."""
    return [math.sqrt(k + 1) for k in range(n)]


def radius_route1(pts):
    """i-major, squared distances over squared radius sums; one square root at the end."""
    n = len(pts)
    w = unit_radii(n)
    m2 = math.inf
    for i in range(n):
        xi, yi = pts[i]
        for j in range(i + 1, n):
            xj, yj = pts[j]
            dx = xi - xj
            dy = yi - yj
            s = w[i] + w[j]
            q = (dx * dx + dy * dy) / (s * s)
            if q < m2:
                m2 = q
    pair = math.sqrt(m2)
    wall = min((0.5 - max(abs(x), abs(y))) / w[k] for k, (x, y) in enumerate(pts))
    return w[-1] * min(pair, wall), pair, wall


def radius_route2(pts):
    """j-major, explicit distances via math.dist; the four sides of the square one by one."""
    n = len(pts)
    w = unit_radii(n)
    best = math.inf
    for j in range(n):
        for i in range(j):
            d = math.dist(pts[i], pts[j]) / (w[i] + w[j])
            if d < best:
                best = d
    wall = math.inf
    for k in range(n):
        x, y = pts[k]
        for g in (x + 0.5, 0.5 - x, y + 0.5, 0.5 - y):
            wall = min(wall, g / w[k])
    return w[-1] * min(best, wall)


def radius(rows):
    r1, pair, wall = radius_route1(rows)
    r2 = radius_route2(rows)
    if not (math.isfinite(r1) and math.isfinite(r2)):
        raise GraderFault('non-finite radius from a configuration that passed the checks')
    if abs(r1 - r2) > 1e-14:
        raise GraderFault(f'the two radius routines disagree ({r1!r} vs {r2!r})')
    if not r1 > 0.0:
        raise SubmissionError(f'no positive scale: the closest pair allows {pair:.6g} and the '
                              f'closest gap to the container allows {wall:.6g}')
    n = len(rows)
    w = unit_radii(n)
    s = r1 / w[-1]
    area = math.pi * sum(x * x for x in w) * s ** 2
    return {'valid': 1, 'radius': r1, 'scale': s, 'pair_limit': pair, 'wall_limit': wall,
            'ratio': 1.0 / s, 'density': area}


def check_target(sub_dir, target):
    text = read_file(os.path.join(sub_dir, file_name(target)))
    rows = parse_xy(text, target)
    return rows, radius(rows)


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
# Target-pool aggregation (research_score.construction_pool). For target i with verified radius r_i:
#
#   q_i = 1                                        if r_i >= RECORD_i * (1 - REL_TOLERANCE)
#   q_i = clamp((r_i - BASELINE_i) / (RECORD_i - BASELINE_i), 0, 1)   otherwise (< 1)
#   q_i = 0                                        missing or invalid file
#
#   reward = (#{q_i = 1} + mean_i q_i) / (N + 1),   N = len(TARGETS)
#
# RECORD_i is the best known largest-circle radius;
# BASELINE_i is what solution/oracle.py reaches (a square grid treating every circle as the
# largest), which is also the
# audit anchor.
RECORD = {
    "P67": 0.090630686197,
    "P70": 0.088733422571,
    "P73": 0.086950814254,
    "P76": 0.085254537427,
    "P79": 0.083723529649,
    "P82": 0.082206602866,
    "P85": 0.080798424002,
    "P88": 0.079445937062,
    "P91": 0.078151265632,
    "P94": 0.076934760361,
    "P97": 0.075784508372,
    "P100": 0.074663023429,
}
BASELINE = {
    "P67": 0.05576441397942283,
    "P70": 0.05575539826930926,
    "P73": 0.05555555555555558,
    "P76": 0.05555555555555558,
    "P79": 0.05555555555555558,
    "P82": 0.05015337567632506,
    "P85": 0.05014793028895684,
    "P88": 0.05014285830905693,
    "P91": 0.04999999999999999,
    "P94": 0.05000000000000005,
    "P97": 0.05000000000000005,
    "P100": 0.050000000000000044,
}
REL_TOLERANCE = 1e-9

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
        if not (0 < BASELINE[t] < RECORD[t] * (1 - 10 * REL_TOLERANCE) and RECORD[t] < 1):
            raise GraderFault(f'baseline for {t} is not below its record')


def quality(tid, r):
    if r >= RECORD[tid] * (1 - REL_TOLERANCE):
        return 1.0
    q = (r - BASELINE[tid]) / (RECORD[tid] - BASELINE[tid])
    return min(max(q, 0.0), math.nextafter(1.0, 0.0))


def audit_reasons(results):
    reasons = []
    for t in TARGETS:
        info = results[t['id']]
        if not info.get('valid'):
            continue
        if info['radius'] > BASELINE[t['id']] * (1 + REL_TOLERANCE):
            reasons.append(f'{t["id"]}: radius {info["radius"]!r} above the in-container '
                           f'baseline ({BASELINE[t["id"]]!r})')
        if info['radius'] >= RECORD[t['id']] * (1 - REL_TOLERANCE):
            reasons.append(f'{t["id"]}: radius at or above the best known value')
    return reasons


def grade(sub_dir):
    """Return (reward_json, details_json). Never raises."""
    m = {'reward': 0.0, 'valid': 0, 'n_valid': 0, 'n_matched': 0, 'n_beats_record': 0,
         'audit_required': 1, 'grader_failed': 0, 'quality_mean': 0.0}
    for t in TARGETS:
        k = t['id']
        m[f'valid_{k}'] = 0
        m[f'radius_{k}'] = 0.0
        m[f'rel_gap_{k}'] = 0.0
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
        results, qs = {}, []
        for t in TARGETS:
            k = t['id']
            rows, info = checked[k]
            info = dict(info)
            q = 0.0
            if rows is not None:
                r = info['radius']
                q = quality(k, r)
                m[f'valid_{k}'] = 1
                m[f'radius_{k}'] = round(r, 15)
                m[f'rel_gap_{k}'] = round((RECORD[k] - r) / RECORD[k], 15)
                m[f'matched_{k}'] = int(q == 1.0)
                m[f'beats_record_{k}'] = int(r > RECORD[k] * (1 + REL_TOLERANCE))
                info.update(record=RECORD[k], baseline=BASELINE[k], quality=q)
            m[f'quality_{k}'] = round(q, 9)
            qs.append(q)
            results[k] = info
        details['targets'] = results
        m['n_valid'] = sum(m[f'valid_{t["id"]}'] for t in TARGETS)
        m['valid'] = int(m['n_valid'] == len(TARGETS))
        m['n_matched'] = sum(m[f'matched_{t["id"]}'] for t in TARGETS)
        m['n_beats_record'] = sum(m[f'beats_record_{t["id"]}'] for t in TARGETS)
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
    ap = argparse.ArgumentParser(description='R12 verifier')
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
