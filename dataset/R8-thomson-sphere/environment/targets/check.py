#!/usr/bin/env python3
"""Self-check for the R8 submission directory.

    python3 /app/targets/check.py [DIR]          (default /app/submission)

For each target reads DIR/<target>.xyz with the same strict parsing as the final check
(regular ASCII file, at most 1 MiB, one particle per line, finite coordinates of magnitude
at most 1000) and computes the energy twice, by two independent routines.

Prints one JSON object with, per target, either the energy or the reason the file was not
accepted. Exit code 0 if every target is valid, 1 otherwise.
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
