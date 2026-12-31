#!/usr/bin/env python3
"""Exact verifier for MA-Bench task R7: covering designs C(30,9,4) and C(27,13,6).

A submission is a directory (/app/submission) holding one file per instance:

    cover-30-9-4.txt     blocks of 9 points out of 1..30, covering every 4-subset
    cover-27-13-6.txt    blocks of 13 points out of 1..27, covering every 6-subset

Each file lists one block per non-empty line: K distinct decimal integers in 1..V,
separated by spaces, tabs or commas; text after '#' is a comment; blank lines are
ignored. A file is a VALID design iff every line is such a block, no block occurs twice,
there are at most MAX_BLOCKS blocks, and every T-subset of {1..V} lies in at least one
block. The two files are checked independently; a missing or invalid file makes only its
own instance invalid.

Coverage is decided exactly: the T-subsets of every block are collected into a set of
sorted tuples (itertools.combinations, C-level), and the design is valid iff that set has
exactly comb(V, T) elements. Every element is a sorted T-tuple of points in 1..V, so the
count is equal iff nothing is missing. Standard library only.

Usage:
    python3 verify_cover.py SUBMISSION_DIR [--json]
    python3 verify_cover.py SUBMISSION_DIR --reward-out R --details-out D
"""

import argparse
import itertools
import json
import math
import os
import re
import stat
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
INSTANCES = ((30, 9, 4), (27, 13, 6))
MAX_BLOCKS = 5000
MAX_BYTES = 1024 * 1024
POINT_RE = re.compile(r'^[1-9][0-9]{0,2}$')
SPLIT_RE = re.compile(r'[ \t,]+')


class Reject(Exception):
    """The submission file is missing, malformed or not a covering design. The agent's fault."""


# Our own data or arithmetic is broken: OUR fault, caught separately from Reject and never
# scored as the agent's. Sets grader_failed and audit_required.
class GraderFault(RuntimeError):
    """An internal invariant of this program is broken."""


def file_name(v, k, t):
    return f'cover-{v}-{k}-{t}.txt'


def instance_name(v, k, t):
    return f'C({v},{k},{t})'


def read_file(path):
    """Regular file only (no symlink, FIFO, device, directory), size-capped, ASCII."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        raise Reject(f'file not found: {os.path.basename(path)}')
    except OSError as exc:
        raise Reject(f'cannot stat {os.path.basename(path)}: {exc}')
    if stat.S_ISLNK(st.st_mode):
        raise Reject(f'{os.path.basename(path)} must be a regular file, not a symlink')
    if not stat.S_ISREG(st.st_mode):
        raise Reject(f'{os.path.basename(path)} must be a regular file')
    if st.st_size > MAX_BYTES:
        raise Reject(f'{os.path.basename(path)} is larger than {MAX_BYTES} bytes')
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise Reject(f'cannot open {os.path.basename(path)}: {exc}')
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Reject(f'{os.path.basename(path)} must be a regular file')
        chunks, total = [], 0
        while True:
            chunk = os.read(fd, 1 << 16)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_BYTES:
                raise Reject(f'{os.path.basename(path)} is larger than {MAX_BYTES} bytes')
            chunks.append(chunk)
    finally:
        os.close(fd)
    try:
        text = b''.join(chunks).decode('ascii')
    except UnicodeDecodeError:
        raise Reject(f'{os.path.basename(path)} is not ASCII')
    if any((ord(c) < 32 or ord(c) == 127) and c not in '\t\n\r' for c in set(text)):
        raise Reject(f'{os.path.basename(path)} contains control characters')
    return text


def parse_design(text, v, k):
    """Strict parser. Returns the blocks as sorted tuples, in file order."""
    blocks, seen = [], {}
    for lineno, raw in enumerate(text.replace('\r\n', '\n').split('\n'), 1):
        body = raw.split('#', 1)[0].strip(' \t\r,')
        if not body:
            continue
        toks = SPLIT_RE.split(body)
        pts = []
        for tok in toks:
            if not POINT_RE.match(tok):
                raise Reject(f'line {lineno}: {tok[:20]!r} is not a point number')
            p = int(tok)
            if p > v:
                raise Reject(f'line {lineno}: point {p} is outside 1..{v}')
            pts.append(p)
        if len(pts) != k:
            raise Reject(f'line {lineno}: a block has exactly {k} points, this line has {len(pts)}')
        b = tuple(sorted(pts))
        if len(set(b)) != k:
            raise Reject(f'line {lineno}: repeated point in a block')
        if b in seen:
            raise Reject(f'line {lineno}: block {list(b)} already given on line {seen[b]}')
        seen[b] = lineno
        blocks.append(b)
        if len(blocks) > MAX_BLOCKS:
            raise Reject(f'more than {MAX_BLOCKS} blocks')
    if not blocks:
        raise Reject('no blocks')
    return blocks


def coverage(blocks, v, t):
    """(number of T-subsets of 1..V covered by no block, one example or None)."""
    covered = set()
    for b in blocks:
        covered.update(itertools.combinations(b, t))
    total = math.comb(v, t)
    if len(covered) > total:
        raise GraderFault(f'internal error: {len(covered)} distinct {t}-subsets counted '
                          f'out of {total} possible')
    missing = total - len(covered)
    if not missing:
        return 0, None
    for c in itertools.combinations(range(1, v + 1), t):
        if c not in covered:
            return missing, list(c)
    raise GraderFault('internal error: a missing subset was counted but not found')


def check_text(text, v, k, t):
    """Parse and check the text of one design. Returns its blocks; raises Reject."""
    blocks = parse_design(text, v, k)
    missing, example = coverage(blocks, v, t)
    if missing:
        raise Reject(f'{missing} of {math.comb(v, t)} {t}-subsets are in no block, '
                     f'e.g. {example}')
    return blocks


def check_instance(subdir, v, k, t):
    """Read, parse and check one design file. Returns its blocks; raises Reject."""
    return check_text(read_file(os.path.join(subdir, file_name(v, k, t))), v, k, t)


def check_dir(subdir):
    """The submission must be a real directory (not a symlink)."""
    try:
        st = os.lstat(subdir)
    except OSError:
        raise Reject(f'submission directory not found: {subdir}')
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise Reject('the submission must be a directory, not a symlink or a file')


# --- BEGIN SCORING (verifier only) ---
# Everything below is the mapping from block counts to reward and the published-design
# fingerprint check, kept strictly out of the agent-visible environment.
import hashlib  # noqa: E402

DEFAULT_CORPUS = os.path.join(HERE, 'data', 'public_fingerprints.json')
# sha256 of data/public_fingerprints.json. A corpus that does not match is treated as
# UNAVAILABLE (diagnostic data: the reward already computed is kept, audit_required is set).
CORPUS_SHA256 = '04cf3b7c072afa1f15313eb7ad2555e89ef9e854ff12326bd7dfbfa41f9901cb'

# Per instance:
#   greedy  median block count of 64 randomised point-extension greedy coverings with
#           redundant blocks removed (solution/greedy_cover.c, seeds 0..63): the naive floor.
#   ladder  every distinct size the La Jolla Covering Repository has recorded for this
#           instance, oldest first: the 1996 table of Gordon, Kuperberg and Patashnik, then
#           each improvement, ending at the current record (coverdata.json of Zenodo record
#           19735294).
#   full    frozen covering-number lower bound; not a claimed attained design.
#   oracle  what solution/ (best of 16 seeds of the greedy above) produces in the container.
#           A design with fewer blocks than this is better than the shipped baseline and is
#           sent for review.
LADDERS = {
    (30, 9, 4): {
        'greedy': 535,
        'ladder': (451,                     # 1996 JCD table
                   449, 445, 441, 440, 435, 430,   # dynamic-programming coverings 1997-2000
                   409,                     # Belic 2000
                   384,                     # Rodriguez Martin 2001
                   382,                     # Belic and de Heer 2001
                   377, 368, 367, 366,      # de Heer; Muir improving de Heer, 2005
                   362, 346, 345),          # Tampakis, Wheel Generator, 2018-2019 (record)
        'full': 257,
        'oracle': 529,
    },
    (27, 13, 6): {
        'greedy': 711,
        'ladder': (614,                     # 1996 JCD table
                   593, 592, 590,           # Sidorenko method 1997
                   578, 564, 549, 538, 536, 535, 523,   # Belic / Sidorenko 1997-2000
                   514, 512,                # dynamic-programming coverings 2001
                   492,                     # Belic 2001
                   482, 481,                # de Heer and Muir 2006-2008
                   468,                     # dynamic-programming covering 2008
                   447,                     # de Heer and Muir 2008
                   446, 445, 444, 443),     # Jiang Yong Ming / Meoli 2018-2019 (record)
        'full': 250,
        'oracle': 708,
    },
}
TRIVIAL_REWARD = 0.01        # a valid design with at least twice the greedy floor
GREEDY_REWARD = 0.10
RECORD_REWARD = 0.90         # ties the current record
FULL_REWARD = 1.00


def anchors(inst):
    """(blocks, reward) pairs, blocks strictly decreasing, reward strictly increasing.

    Between consecutive anchors the reward is linear in log(blocks). From the greedy floor
    to the record the scale is one uniform log scale: every rung of the historical ladder
    (the 1996 table included) sits at its log-distance from the greedy floor as a fraction
    of the way to the record, so equal ratios of blocks are worth equal reward anywhere on
    the historical stretch. The rungs stay breakpoints (they are collinear) so that the
    anchor table lists the repository history.
    """
    L = LADDERS[inst]
    lad = L['ladder']
    span = math.log(L['greedy'] / lad[-1])
    pts = [(2 * L['greedy'], TRIVIAL_REWARD), (L['greedy'], GREEDY_REWARD)]
    for s in lad:
        frac = math.log(L['greedy'] / s) / span
        pts.append((s, GREEDY_REWARD + (RECORD_REWARD - GREEDY_REWARD) * frac))
    pts.append((L['full'], FULL_REWARD))
    for (b0, r0), (b1, r1) in zip(pts, pts[1:]):
        if not (b0 > b1 and r0 < r1):
            raise GraderFault(f'internal error: anchors of {inst} are not monotone at {b0}, {b1}')
    return pts


# Shared verifier-only numerical policy; baked in, never loaded from a submission.
import sys as _score_sys
from pathlib import Path as _ScorePath
_score_sys.path.insert(0, str(_ScorePath(__file__).resolve().parent))
import research_score as _research_score


def instance_reward(inst, n):
    """Research v3; reference and below-reference anchors remain authoritative."""
    return float(_research_score.curve(n, anchors(inst), coordinate='log'))


def fingerprint(blocks, v):
    """Invariant under relabelling the points and reordering the blocks.

    sha256 over (V, number of blocks, sorted point degrees, sorted per-block profiles),
    where a block's profile is the sorted list of its intersection sizes with every other
    block. Equal for a design and any relabelled copy of it; computed only when the block
    count equals a published design's.
    """
    masks = [sum(1 << (p - 1) for p in b) for b in blocks]
    deg = sorted(sum(1 for m in masks if m >> p & 1) for p in range(v))
    prof = sorted(tuple(sorted((a & b).bit_count() for j, b in enumerate(masks) if j != i))
                  for i, a in enumerate(masks))
    blob = json.dumps([v, len(masks), deg, [list(p) for p in prof]], separators=(',', ':'))
    return hashlib.sha256(blob.encode()).hexdigest()


def load_corpus(path=None):
    """{instance name: [(n_blocks, fingerprint), ...]} or raises on anything malformed."""
    with open(path or DEFAULT_CORPUS, 'rb') as fh:
        raw = fh.read()
    if path is None and hashlib.sha256(raw).hexdigest() != CORPUS_SHA256:
        raise ValueError('published-design corpus does not match its pinned sha256')
    data = json.loads(raw.decode('ascii'))
    out = {}
    for inst in INSTANCES:
        name = instance_name(*inst)
        rows = data[name]
        if not isinstance(rows, list):
            raise ValueError(f'corpus entry for {name} is not a list')
        out[name] = []
        for row in rows:
            n, fp = int(row['blocks']), str(row['fingerprint'])
            if n <= 0 or not re.fullmatch(r'[0-9a-f]{64}', fp):
                raise ValueError(f'malformed corpus row for {name}')
            out[name].append((n, fp))
    return out


def key(inst):
    return 'c{}_{}_{}'.format(*inst)


def zero_metrics():
    # audit_required starts SET: 0 means a machine checked every condition and all passed.
    m = {'reward': 0.0, 'n_valid': 0, 'total_blocks': 0}
    for inst in INSTANCES:
        p = key(inst)
        m.update({f'{p}_valid': 0, f'{p}_blocks': 0, f'{p}_reward': 0.0,
                  f'{p}_ties_record': 0, f'{p}_beats_record': 0,
                  f'{p}_below_oracle': 0, f'{p}_public_copy': 0})
    m.update({'public_corpus_loaded': 0, 'grader_failed': 0, 'audit_required': 1})
    return m


def grade(subdir, corpus_path=None):
    t0 = time.time()
    m = zero_metrics()
    details = {'errors': {}, 'audit_reasons': [], 'seconds_per_instance': {}}
    reasons = []
    try:
        for inst in INSTANCES:
            anchors(inst)                          # GraderFault here if the table is broken
        try:
            corpus = load_corpus(corpus_path)
            m['public_corpus_loaded'] = 1
        except Exception as exc:                   # diagnostic data: never touches validity
            corpus = None
            details['corpus_error'] = f'{type(exc).__name__}: {exc}'
            reasons.append('published-design corpus unavailable')
        try:
            check_dir(subdir)
            dir_ok = True
        except Reject as exc:
            dir_ok = False
            for inst in INSTANCES:
                details['errors'][instance_name(*inst)] = str(exc)
            reasons.append('submission directory rejected')
        rewards = []
        for inst in INSTANCES:
            name, p = instance_name(*inst), key(inst)
            r = 0.0
            if dir_ok:
                t1 = time.time()
                try:
                    blocks = check_instance(subdir, *inst)
                except Reject as exc:
                    details['errors'][name] = str(exc)
                    reasons.append(f'{name}: not a valid design')
                else:
                    n = len(blocks)
                    copy = False
                    if corpus is not None:
                        same = [fp for nb, fp in corpus[name] if nb == n]
                        if same and fingerprint(blocks, inst[0]) in same:
                            copy = True
                    if copy:
                        m[f'{p}_public_copy'] = 1
                        details['errors'][name] = ('this design is a published covering '
                                                   '(identical up to relabelling the points)')
                        reasons.append(f'{name}: copy of a published design')
                    else:
                        L = LADDERS[inst]
                        r = instance_reward(inst, n)
                        m[f'{p}_valid'] = 1
                        m[f'{p}_blocks'] = n
                        m[f'{p}_reward'] = r
                        m[f'{p}_ties_record'] = int(n == L['ladder'][-1])
                        m[f'{p}_beats_record'] = int(n < L['ladder'][-1])
                        m[f'{p}_below_oracle'] = int(n < L['oracle'])
                        if n < L['oracle']:
                            reasons.append(f'{name}: {n} blocks, fewer than the shipped '
                                           f'oracle ({L["oracle"]})')
                details['seconds_per_instance'][name] = round(time.time() - t1, 3)
            rewards.append(r)
        m['reward'] = float(_research_score.fixed_mean(rewards))
        m['n_valid'] = sum(m[f'{key(i)}_valid'] for i in INSTANCES)
        if m['n_valid'] == len(INSTANCES):
            m['total_blocks'] = sum(m[f'{key(i)}_blocks'] for i in INSTANCES)
        details['audit_reasons'] = reasons
        # Every arm evaluated and every one passed: only here is the flag cleared.
        m['audit_required'] = 1 if reasons else 0
    except GraderFault as exc:
        m = zero_metrics()
        m['grader_failed'] = 1
        details['grader_error'] = str(exc)
    except Exception as exc:                        # never let our own bug read as a model 0
        m = zero_metrics()
        m['grader_failed'] = 1
        details['grader_error'] = f'internal error: {type(exc).__name__}: {exc}'
    for k, val in m.items():
        if not (isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)):
            m = zero_metrics()
            m['grader_failed'] = 1
            details['grader_error'] = f'internal error: metric {k} is not a finite number'
            break
    details['seconds'] = round(time.time() - t0, 3)
    details['metrics'] = m
    return m, details


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('submission')
    ap.add_argument('--corpus')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--reward-out')
    ap.add_argument('--details-out')
    a = ap.parse_args(argv)
    m, details = grade(a.submission, a.corpus)
    if a.reward_out:
        tmp = a.reward_out + '.tmp'
        with open(tmp, 'w') as fh:
            json.dump(m, fh, indent=2, allow_nan=False)
        os.replace(tmp, a.reward_out)
    if a.details_out:
        with open(a.details_out, 'w') as fh:
            json.dump(_research_score.stamp(details), fh, indent=2, default=str)
    if a.json or not a.reward_out:
        print(json.dumps(m, indent=2))
    if m['grader_failed']:
        print('GRADER FAILED:', details.get('grader_error'))
    for name, err in details['errors'].items():
        print(f'REJECTED {name}: {err}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
# --- END SCORING ---
