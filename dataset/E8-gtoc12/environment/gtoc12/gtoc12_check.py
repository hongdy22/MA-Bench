#!/usr/bin/env python3
"""GTOC12 submission self-check.

    python3 /app/gtoc12/gtoc12_check.py [SUBMISSION]      (default /app/submission.txt)

1. Reads the file (regular file, ASCII, at most 128 MiB).
2. Parses every line strictly: event lines have 10 fields, thrust lines 6; ship IDs
   1..100; event IDs 0, -1, -2, -3, -4 or an asteroid ID 1..60000; every number a plain
   finite decimal; epochs inside the mission window; basic physical ranges.
3. Runs the official GTOC12 verification program (/app/gtoc12/GTOC12_Verify) in a
   temporary directory on a copy of the file and of GTOC12_Asteroids_Data.txt, and
   reads its verdict from stdout.
4. Cross-checks ScoreData.txt against the official message and the file.

Prints ACCEPTED (ships, asteroids, total returned mass) or REJECTED with the reason.
Exit code 0 if accepted, 1 if rejected.
"""
import json
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))

T_START, T_END = 64328.0, 69807.0
AU = 1.49597870691e8
N_ASTEROIDS = 60000
MAX_SHIPS = 100
MAX_BYTES = 128 * 1024 * 1024
MAX_TOKEN_CHARS = 64
TMAX_N = 0.6
YEAR = 365.25
MINING_RATE = 10.0
MASS_TOL = 0.001
FLYBY_EVENTS = {-2: 'Venus', -3: 'Earth', -4: 'Mars'}
EVENT_LAUNCH, EVENT_THRUST = 0, -1

INT_RE = re.compile(r'^[+-]?\d{1,6}$')
FLOAT_RE = re.compile(r'^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d{1,3})?$')
SEP_RE = re.compile(r'[ \t]*,[ \t]*|[ \t]+')
OK_LINE = re.compile(r'^Check successfully!\s*$', re.M)
N_SHIPS_RE = re.compile(r'number of mining ships is\s+(\d+)', re.I)
N_AST_RE = re.compile(r'number of mined asteroids is\s+(\d+)', re.I)
MASS_RE = re.compile(r'total resource mass is\s+([0-9.eE+-]+)\s*kg', re.I)

OFFICIAL_TIMEOUT = 600


class Reject(Exception):
    """The submission is not an acceptable GTOC12 solution file."""


class GraderFault(Reject):
    """The official program gave no verdict: it could not be started, was killed by a
    signal, or ran out of time."""


def read_submission(path):
    """Read the submission as bytes without following symlinks; return clean text."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        raise Reject(f'no submission file at {path}')
    if stat.S_ISLNK(st.st_mode):
        raise Reject('submission is a symlink; write a regular file')
    if not stat.S_ISREG(st.st_mode):
        raise Reject('submission is not a regular file')
    if st.st_size > MAX_BYTES:
        raise Reject(f'submission is {st.st_size} bytes; the limit is {MAX_BYTES}')
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    with os.fdopen(fd, 'rb') as fh:
        raw = fh.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise Reject('submission exceeds the size limit')
    try:
        text = raw.decode('ascii')
    except UnicodeDecodeError as exc:
        raise Reject(f'submission is not plain ASCII (byte offset {exc.start})')
    text = text.replace('\r\n', '\n')
    bad = re.search(r'[^\x20-\x7e\n\t]', text)
    if bad:
        raise Reject(f'control character {bad.group()!r} at offset {bad.start()}')
    text = text.rstrip()
    if not text:
        raise Reject('submission is empty')
    return text


def _num(tok, lineno, what):
    if len(tok) > MAX_TOKEN_CHARS or not FLOAT_RE.match(tok):
        raise Reject(f'line {lineno}: {what} {tok[:40]!r} is not a plain decimal number')
    v = float(tok)
    if not math.isfinite(v):
        raise Reject(f'line {lineno}: {what} is not finite')
    return v


def _lines(text):
    i = 0
    while True:
        j = text.find('\n', i)
        if j < 0:
            yield text[i:]
            return
        yield text[i:j]
        i = j + 1


def parse(text):
    """Strictly parse every line. Returns a list of tuples.

    event line : (lineno, ship, event, t, r[3], v[3], m)      10 fields
    thrust arc : (lineno, ship, -1, t)   one tuple per run of consecutive thrust lines
                                         of the same ship (first line of the run); every
                                         thrust line is still checked
    """
    rows = []
    prev_thrust_ship = None
    for lineno, line in enumerate(_lines(text), 1):
        s = line.strip()
        if not s:
            raise Reject(f'line {lineno}: empty line inside the file')
        toks = SEP_RE.split(s)
        if len(toks) < 2 or not INT_RE.match(toks[0]) or not INT_RE.match(toks[1]):
            raise Reject(f'line {lineno}: must start with an integer ship ID and event ID')
        ship, ev = int(toks[0]), int(toks[1])
        if not 1 <= ship <= MAX_SHIPS:
            raise Reject(f'line {lineno}: ship ID {ship} outside 1..{MAX_SHIPS}')
        if not (ev in (EVENT_LAUNCH, EVENT_THRUST) or ev in FLYBY_EVENTS
                or 1 <= ev <= N_ASTEROIDS):
            raise Reject(f'line {lineno}: event ID {ev} is not defined')
        want = 6 if ev == EVENT_THRUST else 10
        if len(toks) != want:
            raise Reject(f'line {lineno}: {len(toks)} fields, expected {want}')
        t = _num(toks[2], lineno, 'epoch')
        if not T_START - 1e-6 <= t <= T_END + 1e-6:
            raise Reject(f'line {lineno}: epoch {t} outside [{T_START}, {T_END}] MJD')
        if ev == EVENT_THRUST:
            T = [_num(x, lineno, 'thrust') for x in toks[3:6]]
            if math.sqrt(sum(c * c for c in T)) > TMAX_N + 1e-6:
                raise Reject(f'line {lineno}: thrust magnitude above {TMAX_N} N')
            if prev_thrust_ship != ship:
                rows.append((lineno, ship, ev, t))
                prev_thrust_ship = ship
            continue
        prev_thrust_ship = None
        r = [_num(x, lineno, 'position') for x in toks[3:6]]
        v = [_num(x, lineno, 'velocity') for x in toks[6:9]]
        m = _num(toks[9], lineno, 'mass')
        rn = math.sqrt(sum(c * c for c in r))
        vn = math.sqrt(sum(c * c for c in v))
        if not 0.3 * AU - 1000.0 <= rn <= 100 * AU:
            raise Reject(f'line {lineno}: heliocentric distance {rn:.6g} km out of range')
        if vn > 200.0:
            raise Reject(f'line {lineno}: speed {vn:.6g} km/s out of range')
        if not 0.0 < m <= 10000.0:
            raise Reject(f'line {lineno}: mass {m:.6g} kg out of range')
        rows.append((lineno, ship, ev, t, r, v, m))
    return rows


def rendezvous_epochs(rows):
    """{asteroid: [epochs of its rendezvous]} with the before/after line pairs merged."""
    seen = {}
    last = None
    for row in rows:
        ship, ev, t = row[1], row[2], row[3]
        if ev >= 1:
            key = (ship, ev, t)
            if key != last:
                seen.setdefault(ev, []).append(t)
            last = key
        else:
            last = None
    return seen


def find_official(explicit=None):
    for p in (explicit, os.environ.get('GTOC12_OFFICIAL'),
              os.path.join(HERE, 'data', 'gtoc12_official_binary'),
              os.path.join(HERE, 'GTOC12_Verify'), shutil.which('GTOC12_Verify')):
        if p and os.path.isfile(p):
            return os.path.abspath(p)
    raise RuntimeError('official GTOC12 verification program not found')


def find_catalogue(explicit=None):
    for p in (explicit, os.path.join(HERE, 'data', 'GTOC12_Asteroids_Data.txt'),
              os.path.join(HERE, 'GTOC12_Asteroids_Data.txt')):
        if p and os.path.isfile(p):
            return os.path.abspath(p)
    raise RuntimeError('GTOC12_Asteroids_Data.txt not found')


def run_official(text, official, catalogue, timeout=OFFICIAL_TIMEOUT):
    """Run the official program on `text`. Returns a dict; raises Reject on failure."""
    with tempfile.TemporaryDirectory(prefix='gtoc12-') as d:
        shutil.copyfile(catalogue, os.path.join(d, 'GTOC12_Asteroids_Data.txt'))
        with open(os.path.join(d, 'Result.txt'), 'w', encoding='ascii') as fh:
            fh.write(text)
        try:
            proc = subprocess.run([official], cwd=d, stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise GraderFault(f'official program did not finish in {timeout} s')
        except OSError as exc:
            raise GraderFault(f'official program could not be started: {exc}')
        out = proc.stdout.decode('utf-8', 'replace')
        err = proc.stderr.decode('utf-8', 'replace')
        msg = (out + err).strip()
        if proc.returncode < 0 and not OK_LINE.search(out):
            raise GraderFault(f'official program killed by signal {-proc.returncode}: '
                              + (msg[-500:] or 'no output'))
        if not OK_LINE.search(out):
            raise Reject('official program: ' + (msg[-2000:] or 'no output'))
        mN, mK, mM = N_SHIPS_RE.search(out), N_AST_RE.search(out), MASS_RE.search(out)
        if not (mN and mK and mM):
            raise Reject('official program: unrecognised success message: ' + msg[-500:])
        sd_path = os.path.join(d, 'ScoreData.txt')
        if not os.path.isfile(sd_path):
            raise Reject('official program wrote no ScoreData.txt')
        sd = open(sd_path, encoding='ascii', errors='replace').read().split()
    return dict(stdout=msg, n_ships=int(mN.group(1)), n_asteroids=int(mK.group(1)),
                mass_stdout=float(mM.group(1)), scoredata=sd)


def cross_check(res, rows):
    """ScoreData must agree with stdout and with the submitted events."""
    sd = res['scoredata']
    if not sd or not re.match(r'^\d+$', sd[0]):
        raise Reject('ScoreData.txt: malformed count')
    k = int(sd[0])
    body = sd[1:]
    if len(body) != 2 * k or k != res['n_asteroids']:
        raise Reject(f'ScoreData.txt: {k} entries / {len(body)} tokens, stdout says '
                     f'{res["n_asteroids"]} asteroids')
    per = {}
    for i in range(k):
        aid, m = body[2 * i], body[2 * i + 1]
        if not re.match(r'^\d+$', aid) or not FLOAT_RE.match(m):
            raise Reject(f'ScoreData.txt: malformed entry {aid!r} {m!r}')
        aid, m = int(aid), float(m)
        if aid in per or not 1 <= aid <= N_ASTEROIDS or not math.isfinite(m) or m < 0:
            raise Reject(f'ScoreData.txt: bad entry {aid} {m}')
        per[aid] = m
    total = math.fsum(per.values())
    if abs(total - res['mass_stdout']) > 0.01 + 1e-5 * total:
        raise Reject(f'ScoreData total {total} disagrees with stdout {res["mass_stdout"]}')
    ships = {row[1] for row in rows}
    if len(ships) != res['n_ships']:
        raise Reject(f'{len(ships)} ships in the file, official program counted {res["n_ships"]}')
    epochs = rendezvous_epochs(rows)
    for aid, m in per.items():
        ts = sorted(epochs.get(aid, []))
        if len(ts) != 2:
            raise Reject(f'asteroid {aid}: mass reported but {len(ts)} rendezvous in the file')
        cap = MINING_RATE * (ts[1] - ts[0]) / YEAR + MASS_TOL
        if m > cap + 1e-9:
            raise Reject(f'asteroid {aid}: {m} kg exceeds the mining cap {cap:.6f} kg')
    return per, total


def check(path, official=None, catalogue=None):
    """Mechanical acceptance. Returns (text, rows, per_asteroid_mass, total, official_res)."""
    text = read_submission(path)
    rows = parse(text)
    res = run_official(text, find_official(official), find_catalogue(catalogue))
    per, total = cross_check(res, rows)
    return text, rows, per, total, res


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    path = argv[0] if argv else '/app/submission.txt'
    try:
        text, rows, per, total, res = check(path)
    except Reject as exc:
        print('REJECTED:', exc)
        return 1
    print(res['stdout'])
    print(f"ACCEPTED: {res['n_ships']} ships, {res['n_asteroids']} asteroids, "
          f"total returned mass {total:.6f} kg")
    return 0


if __name__ == '__main__':
    sys.exit(main())
