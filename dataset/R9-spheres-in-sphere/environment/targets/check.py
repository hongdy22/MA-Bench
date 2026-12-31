#!/usr/bin/env python3
"""Self-check for the R9 submission directory.

    python3 /app/targets/check.py [DIR]          (default /app/submission)

For each target reads DIR/S<N>.xyz with the same strict parsing as the final check
(regular ASCII file, at most 1 MiB, one centre per line, coordinates of magnitude at most 1)
and computes the packing radius twice, by two independent routines.

Prints one JSON object with, per target, either the radius (and density N r^3) or the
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
    {"id": "S120", "n": 120},
    {"id": "S140", "n": 140},
    {"id": "S160", "n": 160},
    {"id": "S180", "n": 180},
    {"id": "S200", "n": 200},
    {"id": "S224", "n": 224},
    {"id": "S250", "n": 250},
    {"id": "S274", "n": 274},
    {"id": "S299", "n": 299},
    {"id": "S326", "n": 326},
    {"id": "S349", "n": 349},
    {"id": "S397", "n": 397},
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
    """One centre per non-blank line: `x y z`; `#` starts a comment to the end of the line."""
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
    """i-major, squared distances; one square root at the end."""
    n = len(pts)
    m2 = math.inf
    for i in range(n):
        xi, yi, zi = pts[i]
        for j in range(i + 1, n):
            xj, yj, zj = pts[j]
            dx = xi - xj
            dy = yi - yj
            dz = zi - zj
            d2 = dx * dx + dy * dy + dz * dz
            if d2 < m2:
                m2 = d2
    wall = min(1.0 - math.sqrt(x * x + y * y + z * z) for x, y, z in pts)
    return min(math.sqrt(m2) / 2.0, wall), math.sqrt(m2) / 2.0, wall


def radius_route2(pts):
    """j-major, explicit distances via math.dist and math.hypot."""
    n = len(pts)
    best = math.inf
    for j in range(n):
        for i in range(j):
            d = math.dist(pts[i], pts[j])
            if d < best:
                best = d
    wall = min(1.0 - math.hypot(*p) for p in pts)
    return min(best / 2.0, wall)


def radius(rows):
    r1, half, wall = radius_route1(rows)
    r2 = radius_route2(rows)
    if not (math.isfinite(r1) and math.isfinite(r2)):
        raise GraderFault('non-finite radius from a configuration that passed the checks')
    if abs(r1 - r2) > 1e-14:
        raise GraderFault(f'the two radius routines disagree ({r1!r} vs {r2!r})')
    if not r1 > 0.0:
        raise SubmissionError(f'no positive radius: half the closest distance is {half:.6g} '
                              f'and the closest gap to the container is {wall:.6g}')
    return {'valid': 1, 'radius': r1, 'half_min_distance': half, 'min_wall_gap': wall,
            'ratio': 1.0 / r1, 'density': len(rows) * r1 ** 3}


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
