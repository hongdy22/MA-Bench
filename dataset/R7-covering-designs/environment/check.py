#!/usr/bin/env python3
"""Self-check for the covering-design submission.

    python3 /app/check.py [DIRECTORY] [--out FILE]      (default directory: /app/submission)

For each instance it reads DIRECTORY/cover-V-K-T.txt and checks, exactly:
1. the file is a regular ASCII file (not a symlink) of at most 1 MiB;
2. every non-empty line (text after '#' ignored) is one block: K distinct decimal
   integers in 1..V, separated by spaces, tabs or commas;
3. no block occurs twice, and there are at most 5000 blocks;
4. every T-subset of {1..V} lies in at least one block.

Prints ACCEPTED with the number of blocks, or REJECTED with the reason, for each instance,
then one JSON line {"all_valid": 0/1, "blocks": {...}, "errors": {...}} (also written to
FILE with --out). Exit code 0 if every instance is accepted, 1 otherwise.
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


class InternalFault(RuntimeError):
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
        raise InternalFault(f'internal error: {len(covered)} distinct {t}-subsets counted '
                          f'out of {total} possible')
    missing = total - len(covered)
    if not missing:
        return 0, None
    for c in itertools.combinations(range(1, v + 1), t):
        if c not in covered:
            return missing, list(c)
    raise InternalFault('internal error: a missing subset was counted but not found')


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


def main(argv=None):
    ap = argparse.ArgumentParser(description='covering-design self-check')
    ap.add_argument('submission', nargs='?', default='/app/submission')
    ap.add_argument('--out')
    a = ap.parse_args(argv)
    res = {'all_valid': 1, 'blocks': {}, 'errors': {}}
    try:
        check_dir(a.submission)
        dir_error = None
    except Reject as exc:
        dir_error = str(exc)
    for inst in INSTANCES:
        name = instance_name(*inst)
        try:
            if dir_error:
                raise Reject(dir_error)
            blocks = check_instance(a.submission, *inst)
        except Reject as exc:
            res['all_valid'] = 0
            res['blocks'][name] = None
            res['errors'][name] = str(exc)
            print(f'REJECTED {name} ({file_name(*inst)}): {exc}')
        else:
            res['blocks'][name] = len(blocks)
            print(f'ACCEPTED {name} ({file_name(*inst)}): {len(blocks)} blocks')
    line = json.dumps(res)
    print(line)
    if a.out:
        with open(a.out, 'w') as fh:
            fh.write(line + '\n')
    return 0 if res['all_valid'] else 1


if __name__ == '__main__':
    sys.exit(main())
