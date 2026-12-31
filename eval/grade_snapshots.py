#!/usr/bin/env python3
"""Grade agent trials after the fact, at points along their run (score-over-time curves).

Agent jobs run with `--disable-verification` and the Kubernetes backend's
`snapshot_interval_sec` (600 s in eval/job.kubernetes-pool.yaml), which leaves
`snapshots/<UTC time>/` (same layout as `artifacts/`) in every trial. Once the queue has
finished, this script grades, per trial, chosen minutes of agent time and always the final
submission (the trial's own artifacts/).

Budget: the minutes are laid out against the trial's actual agent time limit, computed from the
trial's config.json as harbor computes it: `agent.override_timeout_sec` (set by
`eval/run.sh --agent-time`, 14400 s by default), or the task's `[agent] timeout_sec` only when no
override was recorded; capped by `agent.max_timeout_sec`, times `agent_timeout_multiplier`
(else `timeout_multiplier`). Minutes beyond the budget are dropped.

Minutes to grade, first match wins:
- `--task-minutes E7=60,120` (repeatable; a task id such as E7 or the full task name;
  `E7=` grades only the final submission);
- `--minutes 10,30,60,120`, for every task;
- `--step-min N`, every N minutes for every task; default 10, matching the snapshot
  interval of eval/job.kubernetes-pool.yaml, so every snapshot is graded.

Each point takes the latest snapshot taken by that agent time (+2 min tolerance); points after the
agent stopped use the final submission. `--dry-run` (alias `--list`) prints, per trial, the budget
and its source and the planned (minute, snapshot) pairs, without grading or cluster access.

Identical content is graded once. The cache is addressed by the content of the grading inputs
(submitted files, task, verifier, image manifest), not by the minute: a point whose submission is
identical to an earlier point of the same trial (the agent changed nothing in between, or the
final submission equals the last snapshot) reuses that score, within a run and from earlier runs
into the same --out. Its points.csv row carries its own minute and source.

Grading is `harbor trial regrade` with the task's own verifier in a separate Kubernetes verifier
environment, at --concurrency, resumable. Results go to <out>/points.csv; regraded trials to
<out>/trials/. A regrade whose inputs cannot be verified (no or different grading-inputs.json, or
inputs that changed while it ran) is never reused: it is moved to <out>/unverified/ and graded
again (on the next run, if it changed during this one). A point that fails is recorded with its
error; the other points are still written.

    python3 eval/grade_snapshots.py jobs/single jobs/multi --env-config <pool config> \\
        --out <dir> [--concurrency 2] [--minutes 10,30,60,120] \\
        [--task-minutes E7=60,120 ...] [--step-min N] [--dry-run]
"""
import argparse
import csv
import glob
import json
import os
import shutil
import subprocess
import sys
import tomllib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from reward_contract import normalize
from trial_policy import TrialIndex, trial_arm
from task_identity import digest, task_identity, tree_digest

ROOT = Path(__file__).resolve().parents[1]
ENV = "kubernetes_native:KubernetesEnvironment"
HARBOR = shutil.which("harbor", path=str(Path(sys.executable).parent)) or "harbor"
# A timer-driven snapshot lands a little after its mark; accept it as that point.
TOLERANCE = timedelta(minutes=2)
# Default grading step: every snapshot (snapshot_interval_sec 600 in eval/job.kubernetes-pool.yaml).
DEFAULT_STEP_MIN = 10
FIELDS = ["trial", "task", "arm", "minute", "source", "reward", "valid", "audit_required",
          "grader_failed", "error", "task_version", "score_version", "identity_sha256"]


def ts(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def trials(jobs):
    for job in jobs:
        for result in sorted(Path(job).rglob("result.json")):
            trial = result.parent
            if (trial / "config.json").is_file() and "__" in trial.name:
                yield trial


def task_key(name):
    """The task id used by --task-minutes: E7 for E7-factorio."""
    return name.split("-", 1)[0]


def agent_budget(config, task):
    """(minutes, source) of the trial's agent time limit, as harbor computes it
    (Trial._compute_agent_timeout_sec in harbor 0.23)."""
    agent = config.get("agent") or {}
    seconds, source = agent.get("override_timeout_sec"), "config.json agent.override_timeout_sec"
    if not seconds:
        seconds = tomllib.loads((task / "task.toml").read_text())["agent"]["timeout_sec"]
        source = "task.toml [agent].timeout_sec"
    if agent.get("max_timeout_sec"):
        seconds, source = min(seconds, agent["max_timeout_sec"]), source + ", max_timeout_sec"
    multiplier = config.get("agent_timeout_multiplier")
    if multiplier is None:
        multiplier = config.get("timeout_multiplier")
    if multiplier is None:
        multiplier = 1.0
    if multiplier != 1:
        source += f" x{multiplier:g}"
    return seconds * multiplier / 60, source


@dataclass
class Schedule:
    """Which minutes of agent time to grade (before the final submission)."""
    step: float = DEFAULT_STEP_MIN
    minutes: list | None = None
    task_minutes: dict = field(default_factory=dict)

    def for_task(self, name, budget):
        """(minutes, description); minutes may exceed the budget (dropped by plan())."""
        for key in (name, task_key(name)):
            if key in self.task_minutes:
                return sorted(set(self.task_minutes[key])), f"--task-minutes {key}"
        if self.minutes is not None:
            return sorted(set(self.minutes)), "--minutes"
        what = f"every {self.step:g} min" + (
            " (default)" if self.step == DEFAULT_STEP_MIN else " (--step-min)")
        out, minute = [], self.step
        while minute < budget + 1e-6:
            out.append(round(minute))
            minute += self.step
        return sorted(set(out)), what


def plan(trial, schedule=None, index=None):
    """The grading plan of one trial: task, budget, its source and [(minute, source_dir)]."""
    schedule = schedule or Schedule()
    config = json.loads((trial / "config.json").read_text())
    result = json.loads((trial / "result.json").read_text())
    if index is not None:
        index.add(trial, result, config)
    task = Path(config["task"]["path"])
    budget, budget_source = agent_budget(config, task)
    info = {"task": task, "budget": budget, "budget_source": budget_source, "schedule": "",
            "ran": None, "snapshots": {}, "points": []}
    execution = result.get("agent_execution") or {}
    if not execution.get("started_at"):
        return info
    start, end = ts(execution["started_at"]), ts(execution.get("finished_at") or execution["started_at"])
    wanted, info["schedule"] = schedule.for_task(task.name, budget)
    snaps = []
    for snap in sorted((trial / "snapshots").glob("*/snapshot.json")):
        record = json.loads(snap.read_text())
        if not record.get("skipped"):  # dropped by the backend for size
            snaps.append((ts(record["taken_at"]), snap.parent))
    info["snapshots"] = {path: (taken - start).total_seconds() / 60 for taken, path in snaps}
    info["ran"] = (end - start).total_seconds() / 60
    out = []
    for minute in wanted:
        if minute <= 0 or minute > budget + 1e-6:
            continue
        moment = start + timedelta(minutes=minute)
        if moment + TOLERANCE >= end:
            break  # from here on (or this close to the end) the final submission stands
        earlier = [path for taken, path in snaps if taken <= moment + TOLERANCE]
        if earlier:
            out.append((round(minute), earlier[-1]))
    out.append((round(min(budget, info["ran"])), trial / "artifacts"))
    info["points"] = out
    return info


def points(trial, schedule=None):
    """[(minute, source_dir)] to grade for one trial; source is a snapshot or artifacts/."""
    info = plan(trial, schedule)
    return info["task"], info["points"]


def content(source):
    """Digest of a submission as grading_inputs() binds it (artifacts_sha256)."""
    return tree_digest(source, exclude=('snapshot.json',), use_git_index=False)


def arm(trial):
    return trial_arm(json.loads((trial / "config.json").read_text()))


def seed(trial, source, directory):
    """A copy of the trial whose artifacts/ is the chosen snapshot (regrade reads artifacts/)."""
    if directory.exists():
        shutil.rmtree(directory)
    shutil.copytree(trial, directory, ignore=shutil.ignore_patterns("artifacts", "snapshots", "verifier"))
    shutil.copytree(source, directory / "artifacts", ignore=shutil.ignore_patterns("snapshot.json"))
    return directory


def grade(item, out, env):
    trial, task, minute, source = item
    binding = grading_inputs(trial, task, source, env)
    key = digest(binding)
    name = f"{trial.name}__t{minute:04d}__{key[:20]}"
    target = out / "trials" / name
    if not ((target / "result.json").is_file() and verified(target / "grading-inputs.json", binding)):
        target = same_content(out, trial, key, binding) or target
    row = {"trial": str(trial), "task": task.name, "arm": arm(trial), "minute": minute,
           "source": source.name,
           **{k: binding['task'].get(k) for k in ("task_version", "score_version", "identity_sha256")}}
    cache = target / "grading-inputs.json"
    if (target / "result.json").is_file() and not verified(cache, binding):
        # E.g. the process died between harbor's result.json and our grading-inputs.json.
        set_aside(target, out)
    if not (target / "result.json").is_file():
        base = trial if source.name == "artifacts" else seed(trial, source, out / "seeds" / name)
        run = subprocess.run(
            [HARBOR, "trial", "regrade", str(base), "-p", str(task),
             "--env", ENV, "-o", str(out / "trials"), "--trial-name", name],
            env=env, capture_output=True, text=True, check=False)
        if base != trial:
            shutil.rmtree(base, ignore_errors=True)
        if not (target / "result.json").is_file():
            return {**row, "error": (run.stderr or run.stdout)[-300:].replace("\n", " ")}
        # Do not certify a result if its source changed while the verifier ran.
        if grading_inputs(trial, task, source, env) != binding:
            aside = set_aside(target, out)
            return {**row, "error": f"inputs changed during regrade; result set aside in {aside}"}
        runtime_path = target / 'kubernetes' / 'verifier-identity.json'
        runtime = json.loads(runtime_path.read_text()) if runtime_path.is_file() else {}
        (target / "grading-identity.json").write_text(json.dumps({
            **runtime,
            **binding['task'], "agent_task_checksum": binding['agent_task_checksum'],
            "verifier_config_sha256": binding['verifier_config_sha256'],
        }, sort_keys=True, indent=2) + "\n")
        temporary = cache.with_suffix('.tmp')
        temporary.write_text(json.dumps(binding, sort_keys=True, indent=2) + "\n")
        temporary.replace(cache)
    result = json.loads((target / "result.json").read_text())
    rewards = (result.get("verifier_result") or {}).get("rewards") or {}
    error = (result.get("exception_info") or {}).get("exception_type") or ""
    # Every reward field through the contract, so points.csv agrees with aggregate_results and
    # compare_arms: a missing audit flag or any fault reads as audit_required=1, and a
    # non-finite reward as no reward.
    contract = normalize(rewards)
    return {**row, **{k: contract[k] for k in ("reward", "valid", "audit_required", "grader_failed")},
            "error": error}


def same_content(out, trial, key, binding):
    """A verified regrade of this trial with the same grading inputs, at any minute."""
    pattern = f"{glob.escape(trial.name)}__t*__{key[:20]}"
    for target in sorted((out / "trials").glob(pattern)):
        if (target / "result.json").is_file() and verified(target / "grading-inputs.json", binding):
            return target
    return None


def verified(cache, binding):
    try:
        return cache.is_file() and json.loads(cache.read_text()) == binding
    except ValueError:
        return False


def set_aside(target, out):
    """Keep an uncertified regrade as evidence, out of the content-addressed cache."""
    aside = out / "unverified" / f"{target.name}__{datetime.now().strftime('%Y%m%dT%H%M%S%f')}"
    aside.parent.mkdir(parents=True, exist_ok=True)
    target.rename(aside)
    return aside


def grade_point(item, out, env):
    """grade(), but a failing point becomes a row with its error instead of ending the sweep."""
    try:
        return grade(item, out, env)
    except Exception as exc:  # noqa: BLE001 - recorded per point
        trial, task, minute, source = item
        return {"trial": str(trial), "task": task.name, "minute": minute, "source": source.name,
                "error": f"{type(exc).__name__}: {exc}"[-300:].replace("\n", " ")}


def grading_inputs(trial, task, source, env):
    """A cache binds the frozen submission, current grader and selected image manifest."""
    config_path = env.get("MA_BENCH_K8S_ENV_CONFIG")
    config_digest = image_digest = None
    if config_path:
        import hashlib
        import yaml
        config_bytes = Path(config_path).read_bytes()
        config_digest = hashlib.sha256(config_bytes).hexdigest()
        config = yaml.safe_load(config_bytes)
        manifest = (config.get('environment') or {}).get('kwargs', {}).get('image_manifest')
        if manifest:
            image_digest = hashlib.sha256(Path(manifest).expanduser().read_bytes()).hexdigest()
    result_path = trial / 'result.json'
    result = json.loads(result_path.read_text()) if result_path.is_file() else {}
    return {"schema_version": 1, "task": task_identity(task),
            "artifacts_sha256": tree_digest(source, exclude=('snapshot.json',), use_git_index=False),
            "agent_task_checksum": result.get('task_checksum'),
            "verifier_config_sha256": digest([config_digest, image_digest])}


def minute_list(text):
    values = {int(v) for v in text.split(",") if v.strip()}
    if any(v <= 0 for v in values):
        raise argparse.ArgumentTypeError(f"minutes must be positive: {text}")
    return sorted(values)


def task_minutes(text):
    key, sep, values = text.partition("=")
    if not sep or not key.strip():
        raise argparse.ArgumentTypeError(f"expected TASK=M1,M2,... (e.g. E7=60,120): {text}")
    return key.strip(), minute_list(values)


def describe(trial, info, entries):
    """Lines of the plan of one trial for --dry-run and the log."""
    task = info["task"].name
    if info["ran"] is None:
        return [f"{trial.name} [{task}]: agent never started, nothing to grade"]
    lines = [f"{trial.name} [{task}]: budget {info['budget']:g} min ({info['budget_source']}), "
             f"agent ran {info['ran']:.0f} min, {len(info['snapshots'])} snapshots; "
             f"minutes: {info['schedule']}"]
    for (_, _, minute, source), same in entries:
        if source.name == "artifacts":
            what = "artifacts (final submission)"
        else:
            what = f"{source.name} (taken at {info['snapshots'][source]:.1f} min)"
        if same is not None:
            what += f"  = same content as {same} min, score reused"
        lines.append(f"  {minute:5d} min  {what}")
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("jobs", nargs="+", help="harbor job directories (agent runs)")
    parser.add_argument("--env-config", help="pool-mode job config (outside the repo); "
                        "required unless --dry-run")
    parser.add_argument("--out", help="output directory (outside the repo); required unless --dry-run")
    parser.add_argument("--concurrency", type=int, default=2)
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--minutes", type=minute_list, metavar="M1,M2,...",
                       help="grade these minutes of agent time in every trial (plus the final)")
    which.add_argument("--step-min", type=int, metavar="N", default=DEFAULT_STEP_MIN,
                       help="grade every N minutes of agent time in every trial (plus the final); "
                            f"default {DEFAULT_STEP_MIN}, the snapshot interval")
    parser.add_argument("--task-minutes", type=task_minutes, action="append", default=[],
                        metavar="TASK=M1,M2,...",
                        help="minutes for one task (id like E7 or full name), overriding "
                             "--minutes/--step-min/default; repeatable; TASK= grades only the final")
    parser.add_argument("--dry-run", "--list", action="store_true",
                        help="print the planned (minute, snapshot) pairs per trial; grade nothing")
    args = parser.parse_args()
    if not args.dry_run and not (args.env_config and args.out):
        parser.error("--env-config and --out are required unless --dry-run")
    if args.step_min <= 0:
        parser.error("--step-min must be positive")
    schedule = Schedule(step=args.step_min, minutes=args.minutes,
                        task_minutes=dict(args.task_minutes))
    # (item, minute of the earlier point of the same trial with identical content, or None)
    entries, seen = [], set()
    index = TrialIndex()
    for trial in trials(args.jobs):
        try:
            info = plan(trial, schedule, index)
        except ValueError as exc:
            parser.error(str(exc))
        seen |= {info["task"].name, task_key(info["task"].name)}
        first, mine = {}, []
        for minute, source in info["points"]:
            try:
                key = content(source)
            except OSError:
                key = None  # grade() records the error
            same = first.get(key) if key else None
            if key and same is None:
                first[key] = (minute, len(entries) + len(mine))
            mine.append(((trial, info["task"], minute, source), same))
        entries += [(item, same[1] if same else None) for item, same in mine]
        print("\n".join(describe(trial, info, [(item, same[0] if same else None) for item, same in mine])))
    for key in sorted(set(schedule.task_minutes) - seen):
        print(f"warning: --task-minutes {key} matches no trial", file=sys.stderr)
    unique = [i for i, (_, same) in enumerate(entries) if same is None]
    print(f"{len(entries)} points, {len(unique)} to grade (identical content graded once)")
    if args.dry_run:
        return
    out = Path(args.out).resolve()
    env = {**os.environ, "MA_BENCH_K8S_ENV_CONFIG": str(Path(args.env_config).resolve()),
           "PYTHONPATH": f"{ROOT / 'eval' / 'environments'}:{os.environ.get('PYTHONPATH', '')}"}
    out.mkdir(parents=True, exist_ok=True)
    rows = reuse_rows(entries, lambda item: grade_point(item, out, env), args.concurrency)
    with (out / "points.csv").open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {out / 'points.csv'}: {sum(1 for r in rows if not r.get('error'))}/{len(rows)} graded")


def reuse_rows(entries, grade_one, concurrency=1):
    """Grade the entries without an earlier identical point; the others copy that point's row
    with their own minute and source."""
    unique = [i for i, (_, same) in enumerate(entries) if same is None]
    rows = [None] * len(entries)
    with ThreadPoolExecutor(concurrency) as pool:
        for i, row in zip(unique, pool.map(lambda i: grade_one(entries[i][0]), unique)):
            rows[i] = row
    for i, ((_, _, minute, source), same) in enumerate(entries):
        if same is not None:
            rows[i] = {**rows[same], "minute": minute, "source": source.name}
    return rows


if __name__ == "__main__":
    main()
