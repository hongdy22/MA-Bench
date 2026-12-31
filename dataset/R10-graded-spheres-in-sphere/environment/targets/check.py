#!/usr/bin/env python3
"""Self-check for the R10 submission directory.

    python3 /app/targets/check.py [DIR]          (default /app/submission)

For each target reads DIR/G<N>.xyz with the same strict parsing as the final check
(regular ASCII file, at most 1 MiB, one centre per line, coordinates of magnitude at most 1)
and computes the largest-sphere radius r = N s twice, by two independent routines.

Prints one JSON object with, per target, either r (with s, 1 / s and the density) or the
reason the file was not accepted. Exit code 0 if every target is valid, 1 otherwise.
"""
import argparse
import json
import math
import os
import re
import stat
import sys

TARGETS = [
    {"id": "G56", "n": 56},
    {"id": "G60", "n": 60},
    {"id": "G64", "n": 64},
    {"id": "G68", "n": 68},
    {"id": "G72", "n": 72},
    {"id": "G76", "n": 76},
    {"id": "G80", "n": 80},
    {"id": "G84", "n": 84},
    {"id": "G88", "n": 88},
    {"id": "G92", "n": 92},
    {"id": "G96", "n": 96},
    {"id": "G100", "n": 100},
]
MAX_FILE_BYTES = 1 << 20
NUMBER = re.compile(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?')


class SubmissionError(Exception):
    """The submitted file for one target is not a valid packing."""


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
    """One centre per non-blank line, sphere 1 first: `x y z`; `#` starts a comment to the end of the line."""
    rows = []
    for lineno, line in enumerate(text.replace('\r\n', '\n').split('\n'), 1):
        body = line.split('#', 1)[0].strip()
        if not body:
            continue
        parts = body.split()
        if len(parts) != 3:
            raise SubmissionError(f'line {lineno}: expected three numbers "x y z"')
        xyz = []
        for tok in parts:
            if not NUMBER.fullmatch(tok):
                raise SubmissionError(f'line {lineno}: {tok[:40]!r} is not a decimal number')
            v = float(tok)
            if not math.isfinite(v) or abs(v) > 1.0:
                raise SubmissionError(f'line {lineno}: coordinate {tok[:40]!r} is not finite '
                                      f'or exceeds 1 in magnitude')
            xyz.append(v)
        rows.append(tuple(xyz))
    if len(rows) != target['n']:
        raise SubmissionError(f'expected {target["n"]} centres, got {len(rows)}')
    return rows


def radius_route1(pts):
    """i-major, squared distances over squared radius sums; one square root at the end."""
    n = len(pts)
    m2 = math.inf
    for i in range(n):
        xi, yi, zi = pts[i]
        for j in range(i + 1, n):
            xj, yj, zj = pts[j]
            dx = xi - xj
            dy = yi - yj
            dz = zi - zj
            w = i + j + 2
            q = (dx * dx + dy * dy + dz * dz) / (w * w)
            if q < m2:
                m2 = q
    pair = math.sqrt(m2)
    wall = min((1.0 - math.sqrt(x * x + y * y + z * z)) / (k + 1) for k, (x, y, z) in enumerate(pts))
    return n * min(pair, wall), pair, wall


def radius_route2(pts):
    """j-major, explicit distances via math.dist and math.hypot."""
    n = len(pts)
    best = math.inf
    for j in range(n):
        for i in range(j):
            d = math.dist(pts[i], pts[j]) / (i + j + 2)
            if d < best:
                best = d
    wall = min((1.0 - math.hypot(*pts[k])) / (k + 1) for k in range(n))
    return n * min(best, wall)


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
    s = r1 / n
    vol = sum((k + 1) ** 3 for k in range(n)) * s ** 3
    return {'valid': 1, 'radius': r1, 'scale': s, 'pair_limit': pair, 'wall_limit': wall,
            'ratio': 1.0 / s, 'density': vol}


def check_target(sub_dir, target):
    text = read_file(os.path.join(sub_dir, file_name(target)))
    rows = parse_xyz(text, target)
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


def main(argv=None):
    ap = argparse.ArgumentParser(description='submission self-check')
    ap.add_argument('submission', nargs='?', default='/app/submission')
    a = ap.parse_args(argv)
    try:
        res = check(a.submission)
    except SubmissionError as exc:
        print(json.dumps({'valid': 0, 'error': str(exc)}))
        return 1
    out = {tid: info for tid, (_, info) in res.items()}
    ok = all(info['valid'] for info in out.values())
    print(json.dumps({'valid': int(ok), 'n_valid': sum(i['valid'] for i in out.values()),
                      'targets': out}, indent=1))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
