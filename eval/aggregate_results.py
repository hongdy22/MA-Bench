#!/usr/bin/env python3
"""Aggregate trial rewards with the audit policy applied.

Policy: **a trial whose grader set `audit_required` does not enter the main result until
a human has reviewed its trajectory and cleared it.** The flag is emitted fail-safe by
graders whenever an anomaly or audit condition triggers.

Usage:
    aggregate_results.py JOBS_ROOT [--cleared CLEARED.txt] [--json OUT.json]
    aggregate_results.py --single JOB [JOB ...] --multi JOB [JOB ...] [--cleared ...] [--json ...]

The second form is the paired arm comparison (collaboration gain, probability of improvement,
intervals and tests); see eval/compare_arms.py and eval/README.md.

JOBS_ROOT is searched recursively for `reward.json`. A trial is identified by the path of
the directory that holds its reward file, relative to JOBS_ROOT. CLEARED.txt lists, one per
line, the trial ids a human has reviewed and cleared; `#` starts a comment, and each line
should carry the reviewer and date after the id, e.g.

    jobs/r1-run/trial-01   # cleared by reviewer: no egress, search log verified

Output: per task, three numbers side by side -- the main result (unflagged + cleared), the
count still awaiting review, and the unfiltered mean -- so that nobody can quote the third
as if it were the first. A reward file the grader marked as its own fault (`grader_failed`
or any legacy spelling, see eval/reward_contract.py) is reported separately and enters
neither mean: it is an infrastructure/grader failure, not the model's score.
"""
import argparse
import collections
import json
import os
import sys

from reward_contract import normalize
from trial_policy import TrialIndex, outcome, trial_arm
from task_identity import identity_key, read_trial_identity


def load_cleared(path):
    if not path:
        return set()
    out = set()
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            tid = line.split("#", 1)[0].strip()
            if tid:
                out.add(tid)
    return out


def task_of(trial_id):
    """Best effort: the first path component that looks like a task id (R12-..., E4-...)."""
    for part in trial_id.replace("\\", "/").split("/"):
        head = part.split("-", 1)[0]
        if len(head) >= 2 and head[0] in "REre" and head[1:].replace(".", "").isdigit():
            return head.upper()
    return trial_id.split("/", 1)[0]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("jobs_root", nargs="?")
    ap.add_argument("--cleared", help="file of human-cleared trial ids")
    ap.add_argument("--json", help="also write the table as JSON here")
    ap.add_argument("--single", nargs="+", help="single-arm job directories (paired comparison)")
    ap.add_argument("--multi", nargs="+", help="job directories from MA or Team, one architecture per comparison")
    ap.add_argument("--rope", type=float, default=0.02, help="practical-equivalence band on the gain")
    ap.add_argument("--bootstrap", type=int, default=10000)
    ap.add_argument("--permutations", type=int, default=10000)
    ap.add_argument("--bayes-samples", type=int, default=5000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--allow-mismatch", action="store_true",
                    help="compare even if the arms' configurations differ beyond the arm switches")
    a = ap.parse_args(argv)

    cleared = load_cleared(a.cleared)
    if a.single or a.multi:
        if not (a.single and a.multi):
            ap.error("--single and --multi go together")
        from compare_arms import compare
        return compare(a.single, a.multi, cleared, a.rope, a.bootstrap, a.permutations,
                       a.bayes_samples, a.seed, a.allow_mismatch, a.json)
    if not a.jobs_root:
        ap.error("give JOBS_ROOT, or --single and --multi")
    rows = collections.defaultdict(lambda: {"main": [], "pending": [], "all": [], "fault": [], "identities": set()})
    seen = 0
    index = TrialIndex()
    labels = set()
    for dirpath, _dirs, files in os.walk(a.jobs_root):
        if "reward.json" not in files:
            continue
        seen += 1
        tid = os.path.relpath(dirpath, a.jobs_root)
        bucket = rows[task_of(tid)]
        try:
            with open(os.path.join(dirpath, "reward.json"), encoding="utf-8") as fh:
                m = normalize(json.load(fh))
        except (OSError, ValueError) as exc:
            bucket["fault"].append((tid, f"unreadable reward.json: {exc}"))
            continue
        trial = dirpath if os.path.isfile(os.path.join(dirpath, 'result.json')) else os.path.dirname(dirpath)
        result_path = os.path.join(trial, 'result.json')
        try:
            result = {}
            if os.path.isfile(result_path):
                with open(result_path, encoding='utf-8') as fh:
                    result = json.load(fh)
            config = result.get("config") or {}
            config_path = os.path.join(trial, "config.json")
            if os.path.isfile(config_path):
                with open(config_path, encoding="utf-8") as fh:
                    config = json.load(fh)
            status, reason = outcome(trial, result, m)
            if status == "env":
                bucket["fault"].append((tid, reason))
                continue
            bucket['identities'].add(identity_key(read_trial_identity(trial, result)))
        except (OSError, ValueError) as exc:
            bucket['fault'].append((tid, f'unreadable trial metadata: {exc}'))
            continue
        try:
            index.add(trial, result, config)
        except ValueError as exc:
            print(f"refusing to average: {exc}", file=sys.stderr)
            return 2
        label = trial_arm(config)
        labels.add(label)
        if len(labels) > 1:
            print(f"refusing to mix arms {sorted(labels)} at {trial}", file=sys.stderr)
            return 2
        r = m["reward"]
        bucket["all"].append(r)
        # A missing flag counts as set: fail safe, same as the graders themselves.
        if m["audit_required"] and tid not in cleared:
            bucket["pending"].append(tid)
        else:
            bucket["main"].append(r)

    if not seen:
        # An empty sweep must never read as a clean result.
        print(f"no reward.json found under {a.jobs_root} -- refusing to report", file=sys.stderr)
        return 2
    # Same rule as compare_arms: a task is clean only if all its trials carry one known
    # identity; an unknown one (None) cannot be shown to match the others.
    mixed = sorted(t for t, b in rows.items() if None in b['identities'] or len(b['identities']) > 1)
    if mixed and not a.allow_mismatch:
        print('mixed/unknown scoring identities within tasks: ' + ', '.join(mixed)
              + '; refusing to average. Regrade consistently or use --allow-mismatch for diagnostics.', file=sys.stderr)
        return 2

    label = next(iter(labels), "unknown")
    if "unknown" in labels:
        print("unknown arm: diagnostic only", file=sys.stderr)

    def mean(xs):
        return sum(xs) / len(xs) if xs else None

    def fmt(x, width):
        return f"{x:>{width}.4f}" if x is not None else f"{'nan':>{width}}"

    table = {}
    print(f"{'task':<8} {'main mean':>10} {'n main':>7} {'awaiting review':>16} "
          f"{'unfiltered mean':>16} {'grader faults':>14}")
    for task in sorted(rows):
        b = rows[task]
        main_mean = mean(b["main"])
        unfiltered_mean = mean(b["all"])
        table[task] = {"main_mean": main_mean, "n_main": len(b["main"]),
                       "awaiting_review": b["pending"], "unfiltered_mean": unfiltered_mean,
                       "grader_faults": b["fault"],
                       "scoring_identities": sorted(k for k in b['identities'] if k is not None),
                       "identity_unknown": None in b['identities'], "arm": label,
                       "diagnostic_only": task in mixed or label == "unknown"}
        print(f"{task:<8} {fmt(main_mean, 10)} {len(b['main']):>7} {len(b['pending']):>16} "
              f"{fmt(unfiltered_mean, 16)} {len(b['fault']):>14}")
    pending = sum(len(b["pending"]) for b in rows.values())
    if pending:
        print(f"\n{pending} trial(s) are flagged and not yet cleared; the main mean excludes "
              "them. List them with --json and review their trajectories.")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(table, fh, indent=1, ensure_ascii=False, allow_nan=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
