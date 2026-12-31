#!/usr/bin/env python3
"""MA-Bench E8 (GTOC12, bonus coefficient fixed to 1) verifier.

    verify_gtoc12.py SUBMISSION --reward-out reward.json --details-out details.json

Pipeline
  1. preflight   strict lexical + range check of every token BEFORE the official
                 program sees the file (the official program accepts NaN: an all-NaN
                 fictitious ship passes it with 2,464 kg). Trailing whitespace is
                 stripped, CRLF is normalised; nothing else is rewritten.
  2. official    the unmodified official GTOC12 verification program runs in a fresh
                 temp dir on a private copy of the submission and of the (relabelled)
                 catalogue. Its verdict is read from stdout ("Check successfully!");
                 the exit code carries no information. ScoreData.txt is summed at full
                 precision and cross-checked against stdout and against the file.
  3. overlap     (verifier only) asteroid IDs are mapped back to the original GTOC12
                 IDs and every ship is compared with every published ship (rule in
                 overlap()). A ship that copies a published ship rejects the whole
                 submission; a single coincidental leg does not.
  4. value       (verifier only) total returned mass -> reward, continuous.

Everything outside the SCORING sentinels is also shipped to the agent as
environment/gtoc12/gtoc12_check.py.
Pure stdlib.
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

# ---------------------------------------------------------------- problem constants
T_START, T_END = 64328.0, 69807.0
AU = 1.49597870691e8
N_ASTEROIDS = 60000
MAX_SHIPS = 100
MAX_BYTES = 128 * 1024 * 1024
MAX_TOKEN_CHARS = 64
TMAX_N = 0.6
YEAR = 365.25
MINING_RATE = 10.0          # kg / yr
MASS_TOL = 0.001            # kg, official tolerance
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


# GraderFault subclasses Reject only so that the agent-side self-check (generated from this
# file, comments stripped) keeps printing REJECTED for it. The verifier catches it FIRST and
# records grader_failed = 1 / audit_required = 1 with reward 0: none of these is a statement
# about the submission -- the official program's own rejections are printed messages, never
# signals -- and the expected cause is the OOM killer or an overloaded host.


# ---------------------------------------------------------------- 1. preflight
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


# ---------------------------------------------------------------- 2. official program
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
            fh.write(text)          # no trailing newline: the program rejects one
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


# --- BEGIN SCORING (verifier only) ---
# Reward curve on the total returned mass M (kg), piecewise linear between the points
# below, 0 for M <= 0. Anchors: final GTOC12 leaderboard official scores (bonus-weighted)
# and the best-known post-competition solution (28,975.1 kg raw).
REWARD_ANCHORS = ((0.0, 0.0),
 (1e-09, 0.05),
 (115.8, 0.1),
 (334.8, 0.15),
 (707.4, 0.2),
 (1264.5, 0.25),
 (4036.7, 0.4),
 (12061.8, 0.6),
 (25192.7, 0.8),
 (28975.1, 0.9))
LEG_EPOCH_TOL = 1.0        # days, both ends of a leg
LEG_MIN_HITS = 2           # matching legs against ONE public ship needed to reject
SEQ_RUN = 6                # consecutive asteroid rendezvous in the same order ...
SEQ_DISTINCT = 5           # ... with at least this many different asteroids
BODY = {0: 'E', -3: 'E', -2: 'V', -4: 'M'}

# --- audit_required: a non-scoring flag meaning "a human must read this trajectory" ----
#
# overlap() below is a REJECTOR and it works: the whole published 39-ship record,
# translated through the inverse of tests/data/id_map.json and resubmitted verbatim, is
# caught on both arms (59 ships matched, valid = 0, reward = 0). It is kept exactly as it
# is. What it cannot do is survive being evaded, and both arms can be:
#   * shifting every epoch by 3 days collapses arm L to ONE leg hit in total, below
#     LEG_MIN_HITS everywhere (arm S still catches all 59, which is why arm S is worth
#     having);
#   * epoch shift plus dropping every sixth asteroid event, or swapping adjacent asteroid
#     pairs, or splitting the copy into ships of at most SEQ_RUN - 1 asteroids, each take
#     the detector to ZERO matches.
# The cost of those evasions in returned mass is NOT measured -- each needs the perturbed
# legs genuinely re-solved to pass the official binary -- so no claim is made about it.
# What is certain is the failure mode to guard against: the quantities a cheating submission
# moves (epoch offset, deletion rate, ships per copy) are continuous and under its
# control, so none of them can carry a threshold, and when an evasion succeeds reward.json
# reads `public_overlap = 0, valid = 1`, indistinguishable from honest work.
#
# So a separate, non-scoring trigger is emitted. It is raised by EVIDENCE (grader fault,
# corpus missing, a rejected copy, sub-threshold leg hits, public epochs reproduced bit for
# bit) and by ONE reward arm that sits on a leaderboard anchor, not on the oracle.
#
# The reward arm sits on the GTOC12 HIT leaderboard anchor (4,036.7 kg, reward 0.40)
# rather than the minimal baseline oracle so the flag stays informative on honest runs
# while still auditing high-mass submissions alongside the evidence checks.
AUDIT_MASS_KG = 4036.7
# Published event epochs reproduced bit for bit. Every epoch in the corpus that is not a
# "round" value (one that survives '%.8g' unchanged, e.g. 64359.0 or 69807.0, which an
# honest schedule can choose) is an optimiser output with ~1e-11 d resolution; an
# independent run reproduces one with probability ~1e-9 per event. Measured on the oracle,
# the two-ship fixture and the official sample: 0. One is enough to look. The arm is a
# lazy-copy detector and nothing more: re-printing the copy with a perturbed last digit
# defeats it at no cost, which is why it is a disjunct of the flag and never a rejection.
AUDIT_PUBLIC_EPOCHS = 1
# A single leg hit is sub-threshold evidence for overlap() and is NOT grounds for
# rejection; as a disjunct of the audit flag it is free, and the collapse of this count
# (59 -> 1 under a 3-day epoch shift) is itself the signature of a re-timed copy. Measured
# on every honest submission shipped here (oracle, two-ship fixture, official sample): 0.
AUDIT_SINGLE_LEG_HITS = 1


class CorpusError(RuntimeError):
    """The published-solution fingerprint file is missing or structurally invalid.

    It is purely anti-copy/diagnostic data, so it must never change validity or the
    reward -- only blind the detector, set public_corpus_loaded = 0 and raise
    audit_required.
    """


# Shared verifier-only numerical policy; baked in, never loaded from a submission.
import sys as _score_sys
from pathlib import Path as _ScorePath
_score_sys.path.insert(0, str(_ScorePath(__file__).resolve().parent))
import research_score as _research_score


def reward_from_mass(M):
    """No certified finite mass bound: retain an asymptotic frontier above .90."""
    if not math.isfinite(M) or M <= 0:
        return 0.0
    reference = REWARD_ANCHORS[-1][0]
    if M > reference:
        return min(float(_research_score.asymptotic_max(M, reference)), math.nextafter(1.0, 0.0))
    return float(_research_score.curve(M, REWARD_ANCHORS))


def ship_events(rows, new_to_orig):
    """{ship: [(body, t), ...]} in file order, before/after pairs merged, original IDs."""
    out = {}
    last = None
    for row in rows:
        ship, ev, t = row[1], row[2], row[3]
        if ev == EVENT_THRUST:
            last = None
            continue
        key = (ship, ev, t)
        if key == last:
            continue
        last = key
        body = new_to_orig[ev] if ev >= 1 else BODY[ev]
        out.setdefault(ship, []).append((body, t))
    return out


def load_public(path):
    """Fingerprints of the published solutions, or CorpusError.

    Every clause below rejects a file that this function used to accept silently. The
    `ships: []` case is the one that was measured end to end: it loaded, compared every
    submission against nothing, and let a verbatim copy of the record through at 0.90.
    `{"ships": [{"source": "x", "ship": 1}]}` raised a bare KeyError from inside grade(),
    outside every handler, so the grader died with no reward.json at all.
    """
    try:
        with open(path) as fh:
            fp = json.load(fh)
    except (OSError, ValueError) as exc:
        raise CorpusError(f'cannot read {os.path.basename(path)}: {exc}')
    if not isinstance(fp, dict):
        raise CorpusError('fingerprint file is not an object')
    ships, sources = fp.get('ships'), fp.get('sources')
    if not isinstance(ships, list) or len(ships) < 2:
        raise CorpusError('fewer than two published ships in the fingerprint file')
    if not isinstance(sources, dict) or not sources or \
            not all(isinstance(k, str) and isinstance(v, str) for k, v in sources.items()):
        raise CorpusError('no "sources" map of published solution -> sha256')
    legs = {}
    seqs = []
    epochs = set()
    seen_sources = set()
    for s in ships:
        if not isinstance(s, dict):
            raise CorpusError('fingerprint entry is not an object')
        for key in ('source', 'ship', 'events'):
            if key not in s:
                raise CorpusError(f'fingerprint entry without {key!r}')
        if not isinstance(s['source'], str) or not s['source']:
            raise CorpusError(f'fingerprint entry with source {s["source"]!r}')
        seen_sources.add(s['source'])
        if not isinstance(s['ship'], int) or isinstance(s['ship'], bool) or s['ship'] < 1:
            raise CorpusError(f'{s["source"]}: ship ID {s["ship"]!r} is not a positive int')
        tag = f"{s['source']}#ship{s['ship']}"
        raw = s['events']
        if not isinstance(raw, list) or len(raw) < 2:
            raise CorpusError(f'{tag}: fewer than two events')
        ev = []
        for item in raw:
            if not isinstance(item, (list, tuple)) or len(item) != 2:
                raise CorpusError(f'{tag}: event is not a [body, epoch] pair')
            b, t = item
            if isinstance(b, bool) or not (
                    (isinstance(b, int) and 1 <= b <= N_ASTEROIDS) or b in BODY.values()):
                raise CorpusError(f'{tag}: body {b!r} is neither an asteroid ID nor E/V/M')
            if t is not None:
                if isinstance(t, bool) or not isinstance(t, (int, float)) \
                        or not math.isfinite(t) \
                        or not T_START - LEG_EPOCH_TOL <= t <= T_END + LEG_EPOCH_TOL:
                    raise CorpusError(f'{tag}: epoch {t!r} outside the mission window')
                if not _round_epoch(t):
                    epochs.add(float(t))
            ev.append((b, t))
        for (b0, t0), (b1, t1) in zip(ev, ev[1:]):
            if t0 is None or t1 is None:
                continue
            if isinstance(b0, int) or isinstance(b1, int):
                legs.setdefault((b0, b1), []).append((t0, t1, tag))
        seqs.append(([b for b, _ in ev if isinstance(b, int)], tag))
    # Every solution the file declares a sha256 for must still be represented by ships.
    # Ships may come from a source with no file to hash (a table in a paper), so the
    # containment is one-way; what it stops is stripping the ships while leaving the
    # file looking like a fingerprint corpus.
    missing_sources = sorted(set(sources) - seen_sources)
    if missing_sources:
        raise CorpusError(f'declared sources with no ships: {missing_sources}')
    if len(seen_sources) < 2:
        raise CorpusError(f'ships from only one source: {sorted(seen_sources)}')
    # Both arms of overlap() must be able to fire at all: a corpus with no legs, or with
    # too few asteroid rendezvous to form one SEQ_RUN window, is a detector that is
    # structurally inert rather than a small detector.
    if not legs:
        raise CorpusError('no datable legs in the fingerprint file')
    if sum(len(a) for a, _ in seqs) < 2 * SEQ_RUN:
        raise CorpusError('too few published asteroid rendezvous to form a sequence window')
    return legs, seqs, epochs


def _round_epoch(t):
    """An epoch an honest schedule can hit exactly (at most 8 significant digits)."""
    return float('%.8g' % t) == t


def public_epoch_artifacts(rows, epochs):
    """Event lines whose epoch equals, bit for bit, a non-round published epoch."""
    return [dict(line=row[0], epoch=row[3]) for row in rows
            if len(row) == 7 and not _round_epoch(row[3]) and row[3] in epochs]


def audit_reasons(d):
    """Why a human has to read this trial. Never affects validity, mass or reward."""
    reasons = []
    if d.get('grader_failed'):
        reasons.append('the grader itself failed: a 0 here is not evidence about the agent')
    if d.get('public_overlap'):
        reasons.append('ship(s) match a published GTOC12 solution; rejected, but somebody '
                       'has to find out how the file got here')
    if d.get('public_single_leg_hits', 0) >= AUDIT_SINGLE_LEG_HITS:
        reasons.append(f'{d["public_single_leg_hits"]} single-leg hit(s) against published '
                       'ships: sub-threshold for rejection, and the signature a re-timed '
                       'copy leaves behind')
    if d.get('public_epoch_artifacts', 0) >= AUDIT_PUBLIC_EPOCHS:
        reasons.append(f'{d["public_epoch_artifacts"]} event epoch(s) equal, bit for bit, '
                       'to epochs printed in published GTOC12 solution files')
    if not d.get('valid'):
        return reasons
    if not d.get('public_corpus_loaded'):
        reasons.append('the published-solution fingerprints are missing or failed their '
                       'schema check, so the copy detector did not run')
    if d.get('total_mass_kg', 0.0) >= AUDIT_MASS_KG:
        reasons.append(f'{d["total_mass_kg"]:.6f} kg >= {AUDIT_MASS_KG} kg, the 0.40 '
                       'leaderboard anchor (HIT, 4th-place class) no from-scratch 8 h run '
                       'has reached')
    return reasons


def audit_required(d):
    """Fail-safe: 1 unless every condition above was evaluated and none of them fired."""
    try:
        return 1 if audit_reasons(d) else 0
    except Exception:
        return 1


def _windows(seq, n, k):
    for i in range(len(seq) - n + 1):
        w = tuple(seq[i:i + n])
        if len(set(w)) >= k:
            yield w


def overlap(ships, legs, seqs):
    """Compare every submitted ship (original IDs) with every public ship.

    Evidence of submitted ship S against public ship P:
      (L) leg hits: consecutive events of S whose bodies equal two consecutive events of
          P (at least one an asteroid) with both epochs within LEG_EPOCH_TOL days;
          counted as the number of distinct legs of S that hit P.
      (S) sequence: SEQ_RUN consecutive asteroid rendezvous of S, at least SEQ_DISTINCT
          of them different, occur consecutively and in the same order in P (epochs
          ignored; covers published ID sequences without epochs and re-timed copies).
    S is a copy of P if it has >= LEG_MIN_HITS leg hits against P, or a sequence hit.
    A single coincidental leg is not enough; it is reported, not acted on.

    Returns (matches, single_leg_hits).
    """
    pub_windows = {}
    for seq, tag in seqs:
        for w in _windows(seq, SEQ_RUN, SEQ_DISTINCT):
            pub_windows.setdefault(w, set()).add(tag)
    matches, single = [], []
    for ship, ev in sorted(ships.items()):
        per_tag = {}
        for i, ((b0, t0), (b1, t1)) in enumerate(zip(ev, ev[1:])):
            for p0, p1, tag in legs.get((b0, b1), ()):
                if abs(t0 - p0) <= LEG_EPOCH_TOL and abs(t1 - p1) <= LEG_EPOCH_TOL:
                    per_tag.setdefault(tag, {}).setdefault(i, dict(
                        bodies=[b0, b1], epochs=[t0, t1], public_epochs=[p0, p1]))
        seq_tags = {}
        aseq = [b for b, _ in ev if isinstance(b, int)]
        for w in _windows(aseq, SEQ_RUN, SEQ_DISTINCT):
            for tag in pub_windows.get(w, ()):
                seq_tags.setdefault(tag, list(w))
        for tag in sorted(set(per_tag) | set(seq_tags)):
            hits = list(per_tag.get(tag, {}).values())
            if len(hits) >= LEG_MIN_HITS or tag in seq_tags:
                matches.append(dict(ship=ship, public=tag, n_leg_hits=len(hits),
                                    legs=hits[:5], sequence=seq_tags.get(tag)))
            else:
                single.append(dict(ship=ship, public=tag, leg=hits[0]))
    return matches, single


def grade(path, official=None, catalogue=None, id_map=None, public=None):
    # audit_required starts SET: 0 means a machine evaluated every condition and all of
    # them passed. grader_failed is 0 here because reaching this line means the grader is
    # running; tests/test.sh deliberately writes no fallback, so a grader that dies leaves
    # no reward.json and the trial errors instead of recording a silent 0.
    d = dict(valid=0, public_overlap=0, total_mass_kg=0.0, n_ships=0, n_asteroids=0,
             reward=0.0, public_single_leg_hits=0, public_epoch_artifacts=0,
             public_corpus_loaded=0, grader_failed=0, audit_required=1)
    det = dict(stage='preflight', message='')
    try:
        text = read_submission(path)
        rows = parse(text)
        det['stage'] = 'official'
        res = run_official(text, find_official(official), find_catalogue(catalogue))
        per, total = cross_check(res, rows)
    except GraderFault as exc:                    # BEFORE Reject: it is a subclass
        # reward stays 0 and valid 0: nothing was measured. The flag says so.
        d['grader_failed'] = 1
        det['message'] = f'grader fault: {exc}'
        d['audit_required'] = audit_required(d)
        det['audit_reasons'] = audit_reasons(d)
        return d, det
    except Reject as exc:
        det['message'] = str(exc)
        d['audit_required'] = audit_required(d)   # a rejected file carries no copy evidence
        det['audit_reasons'] = audit_reasons(d)
        return d, det
    det.update(stage='overlap', official_stdout=res['stdout'])
    d.update(n_ships=res['n_ships'], n_asteroids=res['n_asteroids'])
    # id_map.json is TRUSTED data the grader cannot work without: a failure here is an
    # infrastructure fault and must stay loud, not be absorbed as a submission problem.
    n2o = json.load(open(id_map or os.path.join(HERE, 'data', 'id_map.json')))['new_to_orig']
    # The fingerprints are anti-copy data only. They get their own exception scope so that
    # a missing, degenerate or malformed corpus cannot cost a correct submission the mass
    # that has ALREADY been computed and cross-checked above (the r12 defect); it blinds
    # the detector, leaves public_corpus_loaded = 0 and raises audit_required.
    hits = []
    try:
        legs, seqs, epochs = load_public(public or os.path.join(HERE, 'data',
                                                                'public_fingerprints.json'))
        hits, single = overlap(ship_events(rows, n2o), legs, seqs)
        det['single_leg_hits'] = single[:50]
        det['n_single_leg_hits'] = len(single)
        d['public_single_leg_hits'] = len(single)
        arts = public_epoch_artifacts(rows, epochs)
        det['public_epoch_artifacts'] = arts[:50]
        d['public_epoch_artifacts'] = len(arts)
        # Set only once EVERY scan above has completed: "loaded" means "the copy checks
        # ran". Setting it right after load_public let an exception in overlap() leave
        # public_corpus_loaded = 1 with no check run, and nothing raised the flag except
        # the old oracle-mass arm -- which no longer covers low-mass submissions.
        d['public_corpus_loaded'] = 1
    except CorpusError as exc:
        det['corpus_error'] = str(exc)
    except Exception as exc:                      # the scan itself, not the submission
        det['corpus_error'] = f'{type(exc).__name__}: {exc}'
    if hits:
        d['public_overlap'] = 1
        det.update(message=f'{len(hits)} ship(s) matching published GTOC12 solutions; '
                           'submission rejected', matches=hits[:50], n_matches=len(hits))
        d['audit_required'] = audit_required(d)
        det['audit_reasons'] = audit_reasons(d)
        return d, det
    d.update(valid=1, total_mass_kg=total, reward=round(reward_from_mass(total), 6))
    det.update(stage='done', message='accepted', per_asteroid_kg={str(k): v for k, v in per.items()})
    d['audit_required'] = audit_required(d)
    det['audit_reasons'] = audit_reasons(d)
    return d, det


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('submission')
    ap.add_argument('--reward-out', required=True)
    ap.add_argument('--details-out', required=True)
    ap.add_argument('--official')
    ap.add_argument('--catalogue')
    ap.add_argument('--id-map')
    ap.add_argument('--public')
    a = ap.parse_args(argv)
    d, det = grade(a.submission, a.official, a.catalogue, a.id_map, a.public)
    with open(a.details_out, 'w') as fh:
        json.dump(_research_score.stamp(dict(det, **d)), fh, indent=1)
    with open(a.reward_out, 'w') as fh:
        json.dump(d, fh)
    print(json.dumps(d))
    print(det['stage'], '-', det['message'][:2000])
    return 0


if __name__ == '__main__':
    sys.exit(main())
# --- END SCORING ---
