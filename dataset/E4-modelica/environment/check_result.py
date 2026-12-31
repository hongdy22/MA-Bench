#!/usr/bin/env python3
"""Format check for one model: runs your simulate exactly as the evaluation does and says whether
the result file is mechanically acceptable (exit status, CSV layout, signals present, output grid
covered, finite numbers, size limits). It does not compare with anything.

    python3 /opt/e4/check_result.py MODEL [--submission /app/submission] [--library /opt/msl]

Writes a JSON verdict to stdout (and to --json-out if given).
Generated from the evaluation's format rules -- do not edit.
"""
import argparse
import bisect
import csv
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time

# >>> AGENT-VISIBLE FORMAT RULES (shared with tests/grade.py) >>>
RUN_TIMEOUT_S = 120.0          # one MSL model: translate + simulate, wall clock
MAX_RESULT_BYTES = 256 << 20   # a result CSV larger than this is not read
MAX_ROWS_FACTOR = 20           # result rows <= MAX_ROWS_FACTOR * (grid points) + MAX_ROWS_SLACK
MAX_ROWS_SLACK = 1000
GRID_RTOL = 1e-6               # a grid point is covered by a result time within GRID_RTOL * span
NUM = re.compile(r'^\s*[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?\s*$')


def grid_of(row):
    """The output grid points a result file must contain, and the time tolerance for each."""
    start, stop, iv = row['start'], row['stop_req'], row['interval']
    span = stop - start
    end = min(stop, row['ref_last'])
    if iv <= 0 or span <= 0:
        return [start], 1e-9 * max(1.0, abs(start))
    tol = GRID_RTOL * span
    n = int(math.floor(span / iv + 1e-9))
    g = [start + k * iv for k in range(n + 1)]
    if stop - g[-1] > tol:
        g.append(stop)
    return [x for x in g if x <= end + tol], tol


def read_result(path, row, grid, tol):
    """Strict reader for a submission's CSV. Returns (times, {signal: values}, None) or (.., error)."""
    try:
        st = os.lstat(path)
    except OSError:
        return None, None, 'no result file'
    if not os.path.isfile(path) or os.path.islink(path):
        return None, None, 'result is not a regular file'
    if st.st_size > MAX_RESULT_BYTES:
        return None, None, f'result file larger than {MAX_RESULT_BYTES} bytes'
    max_rows = MAX_ROWS_FACTOR * len(grid) + MAX_ROWS_SLACK
    try:
        with open(path, encoding='utf-8', newline='') as f:
            rd = csv.reader(f)
            try:
                hdr = [h.strip(' "\t\'') for h in next(rd)]
            except StopIteration:
                return None, None, 'empty result file'
            if not hdr or hdr[0] not in ('time', 'Time', 't'):
                return None, None, 'first column is not time'
            if len(set(hdr)) != len(hdr):
                return None, None, 'duplicate column names'
            missing = [s for s in row['signals'] if s not in hdr]
            if missing:
                return None, None, f'{len(missing)} signals missing, e.g. {missing[0]}'
            idx = [hdr.index(s) for s in row['signals']]
            t, ys = [], [[] for _ in idx]
            ncol = len(hdr)
            for r in rd:
                if not r or (len(r) == 1 and not r[0].strip()):
                    continue
                if len(r) != ncol:
                    return None, None, f'row {len(t) + 2} has {len(r)} fields, header has {ncol}'
                if len(t) >= max_rows:
                    return None, None, f'more than {max_rows} rows'
                vals = []
                for i in [0] + idx:
                    s = r[i].strip().strip('"')
                    if not NUM.match(s):
                        return None, None, f'row {len(t) + 2}: {s[:20]!r} is not a finite number'
                    v = float(s)
                    if not math.isfinite(v):
                        return None, None, f'row {len(t) + 2}: non-finite value'
                    vals.append(v)
                if t and vals[0] < t[-1]:
                    return None, None, f'time decreases at row {len(t) + 2}'
                t.append(vals[0])
                for j in range(len(idx)):
                    ys[j].append(vals[j + 1])
    except (UnicodeDecodeError, csv.Error, OSError) as e:
        return None, None, f'unreadable result: {type(e).__name__}'
    if not t:
        return None, None, 'no data rows'
    # every requested grid point must be present
    for g in grid:
        i = bisect.bisect_left(t, g - tol)
        if not (i < len(t) and t[i] <= g + tol):
            return None, None, f'output grid point t={g!r} missing'
    return t, dict(zip(row['signals'], ys)), None
# <<< AGENT-VISIBLE FORMAT RULES

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('model')
    ap.add_argument('--submission', default='/app/submission')
    ap.add_argument('--library', default='/opt/msl')
    ap.add_argument('--models', default='/opt/e4/models.json')
    ap.add_argument('--json-out')
    a = ap.parse_args()
    table = {m['name']: m for m in json.load(open(a.models))}
    if a.model not in table:
        sys.exit(f'unknown model {a.model}')
    m = table[a.model]
    row = dict(name=m['name'], start=m['start'], stop_req=m['stop'], interval=m['interval'],
               ref_last=m['stop'], signals=m['signals'])
    grid, tol = grid_of(row)
    exe = os.path.join(a.submission, 'simulate')
    out = dict(model=a.model, grid_points=len(grid))
    with tempfile.TemporaryDirectory() as d:
        sig = os.path.join(d, 'signals.txt')
        with open(sig, 'w') as f:
            f.write(''.join(s + '\n' for s in m['signals']))
        res = os.path.join(d, 'result.csv')
        argv = [exe, '--model', m['name'], '--library', a.library, '--start', repr(m['start']),
                '--stop', repr(m['stop']), '--interval', repr(m['interval']),
                '--tolerance', repr(m['tolerance']), '--signals', sig, '--out', res]
        out['command'] = ' '.join(argv)
        t0 = time.monotonic()
        try:
            p = subprocess.run(argv, cwd=d, timeout=RUN_TIMEOUT_S, stdin=subprocess.DEVNULL)
            out['exit_status'] = p.returncode
        except subprocess.TimeoutExpired:
            out['exit_status'] = None
            out['problem'] = f'did not finish within {RUN_TIMEOUT_S:.0f} s'
        except OSError as e:
            out['exit_status'] = None
            out['problem'] = f'cannot run {exe}: {e}'
        out['seconds'] = round(time.monotonic() - t0, 2)
        if out['exit_status'] == 0:
            _, _, err = read_result(res, row, grid, tol)
            out['acceptable'] = err is None
            if err:
                out['problem'] = err
        else:
            out['acceptable'] = False
            out.setdefault('problem', f'exit status {out["exit_status"]}')
    txt = json.dumps(out, indent=1)
    print(txt)
    if a.json_out:
        with open(a.json_out, 'w') as f:
            f.write(txt + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
