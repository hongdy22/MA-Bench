#!/usr/bin/env python3
"""Self-check for the R12 submission directory.

    python3 /app/targets/check.py [DIR]          (default /app/submission)

For each target reads DIR/P<N>.txt with the same strict parsing as the final check
(regular ASCII file, at most 1 MiB, one centre per line, coordinates of magnitude at most 1)
and computes the largest-circle radius r = N s twice, by two independent routines.

Prints one JSON object with, per target, either r (with s, 1 / s and the area fraction) or the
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
