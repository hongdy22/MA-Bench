"""Paired single-vs-multi comparison over tasks (used by aggregate_results.py --single/--multi).

The headline metric of the dataset is the collaboration gain, multi reward minus single
reward. Averaging raw rewards over tasks lets one task with a large swing decide the result,
counts our own failures as the model's, and gives no error bar, so the comparison is fixed in
advance as follows (rationale and references: eval/README.md, "Aggregation, Auditing & Comparison").

1. Every trial is classified. Counted: the agent ended or used its budget and the grader
   scored it, or the run failed for a reason of the model's own (output-token limit, agent
   exit) -- those keep the reward the grader gave. Not counted, because they are not the
   model's result: the environment never started, the verifier never got a
   slot, the grader reported its own fault, or the agent process was killed from outside
   (exit 137/143). These are listed per arm so they can be rerun. A flagged
   trial (`audit_required`) stays out of the main result until a human clears it.
2. Per task, with k_s and k_m counted trials: gain_t = mean(multi) - mean(single), and
   A_t = P(a random multi trial beats a random single trial), ties counting one half
   (Vargha-Delaney A12).
3. Over tasks, each weighted equally: P(improve) = mean A_t; gain G = mean gain_t; and the
   interquartile mean of gain_t. 95 % intervals come from a stratified bootstrap (tasks
   resampled, then trials within each task and arm); p-values from permuting the arm labels
   within each task; a Bayesian signed-rank test with a region of practical equivalence
   (+-ROPE on gain_t) gives P(single better), P(equivalent), P(multi better).
4. Decision: "multi better" only if both the P(improve) interval lies above 0.5 and the G
   interval above 0; "single better" symmetrically; otherwise "no detectable difference".
   With fewer than MIN_TASKS paired tasks no verdict is given.

Trials of both arms must share one configuration apart from the arm switches (hint,
removed tools, teams flag); a mismatch is reported and refused unless allowed.
"""
import json
import os
import random

from reward_contract import normalize
from trial_policy import ARM_KEY, TEAMS_KEY, TrialIndex, outcome, trial_arm
from task_identity import identity_key, read_trial_identity
from measurements import trial_measurements

ARM_KWARGS = {"append_system_prompt", "user_prompt_suffix", "disallowed_tools", "config"}
ARM_ENV = {ARM_KEY, TEAMS_KEY, "CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"}
MIN_TASKS = 5   # below this many paired tasks no verdict is given


def _rewards(trial, result):
    rewards = (result.get("verifier_result") or {}).get("rewards") or {}
    if not rewards:
        path = os.path.join(trial, "verifier", "reward.json")
        try:
            with open(path, encoding="utf-8") as fh:
                rewards = json.load(fh)
        except (OSError, ValueError):
            rewards = {}
    return rewards


def fingerprint(config):
    """The configuration two arms must share: everything except the arm switches."""
    agent = config.get("agent") or {}
    env = config.get("environment") or {}
    return json.dumps({
        "agent": agent.get("name"),
        "model": agent.get("model_name"),
        "agent_timeout_sec": agent.get('override_timeout_sec'),
        "agent_max_timeout_sec": agent.get('max_timeout_sec'),
        "timeouts": {k: config.get(k, 1.0 if k == 'timeout_multiplier' else None) for k in
                     ('timeout_multiplier', 'agent_timeout_multiplier', 'verifier_timeout_multiplier',
                      'agent_setup_timeout_multiplier', 'environment_build_timeout_multiplier')},
        "verifier": config.get('verifier') or {},
        "extra_instructions": config.get('extra_instructions') or [],
        "extra_instruction_paths": config.get('extra_instruction_paths') or [],
        "kwargs": {k: v for k, v in (agent.get("kwargs") or {}).items() if k not in ARM_KWARGS},
        "env": {k: v for k, v in (agent.get("env") or {}).items() if k not in ARM_ENV},
        "cpus": env.get("override_cpus"),
        "memory_mb": env.get("override_memory_mb"),
        "compose": sorted(os.path.basename(p) for p in env.get("extra_docker_compose") or []),
    }, sort_keys=True)


def classify(trial, index=None, config=None):
    """One trial -> dict(task, reward, status, reason, flagged, fingerprint)."""
    with open(os.path.join(trial, "result.json"), encoding="utf-8") as fh:
        result = json.load(fh)
    if config is None:
        with open(os.path.join(trial, "config.json"), encoding="utf-8") as fh:
            config = json.load(fh)
    task = os.path.basename((config.get("task") or {}).get("path", "")) or result.get("task_name")
    if index is not None:
        index.add(trial, result, config)
    raw_rewards = _rewards(trial, result)
    rewards = normalize(raw_rewards)
    identity = read_trial_identity(trial, result)
    status, reason = outcome(trial, result, rewards)
    return {
        "task": task, "trial": trial, "arm": trial_arm(config),
        "reward": None if status == "env" else rewards["reward"], "status": status, "reason": reason,
        "flagged": bool(rewards["audit_required"]), "fingerprint": fingerprint(config),
        "identity": identity, "identity_key": identity_key(identity),
        "raw_metrics": trial_measurements(trial, config, raw_rewards, identity),
    }


def _trial_dirs(job, *, jobs_root=True):
    """Accept a job or the jobs root from run.sh -o. Skip Harbor job summaries."""
    for name in sorted(os.listdir(job)):
        path = os.path.join(job, name)
        if name.startswith(".") or not os.path.isdir(path):
            continue
        config = os.path.join(path, "config.json")
        if not os.path.isfile(config):
            continue
        with open(config, encoding="utf-8") as fh:
            data = json.load(fh)
        if "agents" in data and "agent" not in data:
            # A Harbor JobConfig wraps trials under <jobs_dir>/<job_name>/.
            if jobs_root:
                yield from _trial_dirs(path, jobs_root=False)
        elif os.path.isfile(os.path.join(path, "result.json")):
            yield path, data


def collect(job_dirs, index):
    trials = []
    for job in job_dirs:
        before = len(trials)
        for trial, config in _trial_dirs(job):
            trials.append(classify(trial, index, config))
        if len(trials) == before:
            raise ValueError(f"no trial directories with result.json and config.json under {job}")
    return trials


def _a12(ms, ss):
    wins = sum((m > s) + 0.5 * (m == s) for m in ms for s in ss)
    return wins / (len(ms) * len(ss))


def _iqm(xs):
    xs = sorted(xs)
    cut = len(xs) // 4
    core = xs[cut:len(xs) - cut] or xs
    return sum(core) / len(core)


def _summary(pairs):
    gains = [sum(m) / len(m) - sum(s) / len(s) for s, m in pairs]
    return {"P_improve": sum(_a12(m, s) for s, m in pairs) / len(pairs),
            "gain": sum(gains) / len(gains), "gain_iqm": _iqm(gains)}


def _bayes_signed_rank(gains, rope, samples, rng, s=0.5):
    """Benavoli et al. (2014, 2017): Dirichlet-process signed-rank test with a ROPE."""
    z = [0.0] + gains                       # pseudo-observation z0 = 0 with prior weight s
    alpha = [s] + [1.0] * len(gains)
    wins = [0, 0, 0]
    for _ in range(samples):
        w = [rng.gammavariate(a, 1.0) for a in alpha]
        tot = sum(w)
        w = [x / tot for x in w]
        theta = [0.0, 0.0, 0.0]
        for i, zi in enumerate(z):
            for j, zj in enumerate(z):
                v = zi + zj
                theta[0 if v < -2 * rope else 2 if v > 2 * rope else 1] += w[i] * w[j]
        wins[theta.index(max(theta))] += 1
    return {k: n / samples for k, n in zip(("single_better", "equivalent", "multi_better"), wins)}


def analyse(pairs, rope, boot, perms, bayes, seed):
    rng = random.Random(seed)
    point = _summary(pairs)
    reps = {k: [] for k in point}
    for _ in range(boot):
        rep = []
        for s, m in (pairs[rng.randrange(len(pairs))] for _ in pairs):
            rep.append(([rng.choice(s) for _ in s], [rng.choice(m) for _ in m]))
        for k, v in _summary(rep).items():
            reps[k].append(v)
    ci = {}
    for k, vs in reps.items():
        vs.sort()
        ci[k] = (vs[int(0.025 * len(vs))], vs[min(len(vs) - 1, int(0.975 * len(vs)))])
    extreme = {"P_improve": 0, "gain": 0}
    for _ in range(perms):
        rep = []
        for s, m in pairs:
            pool = s + m
            rng.shuffle(pool)
            rep.append((pool[:len(s)], pool[len(s):]))
        sm = _summary(rep)
        extreme["P_improve"] += abs(sm["P_improve"] - 0.5) >= abs(point["P_improve"] - 0.5) - 1e-12
        extreme["gain"] += abs(sm["gain"]) >= abs(point["gain"]) - 1e-12
    pval = {k: (n + 1) / (perms + 1) for k, n in extreme.items()}
    gains = [sum(m) / len(m) - sum(s) / len(s) for s, m in pairs]
    posterior = _bayes_signed_rank(gains, rope, bayes, rng)
    lo_p, hi_p = ci["P_improve"]
    lo_g, hi_g = ci["gain"]
    if len(pairs) < MIN_TASKS:
        verdict = f"too few tasks for a verdict (< {MIN_TASKS})"
    elif lo_p > 0.5 and lo_g > 0:
        verdict = "multi better"
    elif hi_p < 0.5 and hi_g < 0:
        verdict = "single better"
    else:
        verdict = "no detectable difference"
    return {"n_tasks": len(pairs), **point, "ci95": ci, "p_permutation": pval,
            "bayes_signed_rank": posterior, "verdict": verdict}


def compare(single_dirs, multi_dirs, cleared, rope=0.02, boot=10000, perms=10000,
            bayes=5000, seed=0, allow_mismatch=False, json_out=None):
    index = TrialIndex()
    try:
        arms = {"single": collect(single_dirs, index), "multi": collect(multi_dirs, index)}
    except (OSError, ValueError) as exc:
        print(f"refusing to compare: {exc}")
        return 2
    counted = {arm: [t for t in ts if t["status"] in ("valid", "model")] for arm, ts in arms.items()}
    # --multi is the comparison side for either MA or Team, never a pool of both.
    labels = {}
    for side, trials in counted.items():
        allowed = {"single"} if side == "single" else {"multi", "team"}
        for t in trials:
            label = t["arm"]
            if label not in allowed or (side in labels and label != labels[side]):
                print(f"refusing {side} input: {t['trial']} has arm={label}, "
                      f"expected {labels.get(side) or '/'.join(sorted(allowed))}")
                return 2
            labels[side] = label
    identities = {}
    for ts in counted.values():
        for trial in ts:
            identities.setdefault(trial['task'], set()).add(trial['identity_key'])
    incompatible = sorted(t for t, keys in identities.items() if None in keys or len(keys) != 1)
    if incompatible:
        print('Unknown or incompatible task/scoring identities: ' + ', '.join(incompatible))
        if not allow_mismatch:
            print('refusing to compare; regrade consistently or explicitly use --allow-mismatch for diagnostics')
            return 2
    prints = {t["fingerprint"] for ts in counted.values() for t in ts}
    if len(prints) > 1:
        print("configurations differ between counted trials (beyond the arm switches):")
        for fp in sorted(prints):
            who = sorted({f"{arm}:{t['task']}" for arm, ts in counted.items() for t in ts
                          if t["fingerprint"] == fp})
            print(f"  {fp}\n    used by {len(who)} trial(s), e.g. {', '.join(who[:4])}")
        if not allow_mismatch:
            print("refusing to compare; pass --allow-mismatch to compare anyway")
            return 2

    def per_task(include_flagged):
        out = {}
        for arm, ts in counted.items():
            for t in ts:
                if t["flagged"] and not include_flagged and \
                        os.path.relpath(t["trial"]) not in cleared and t["trial"] not in cleared:
                    continue
                out.setdefault(t["task"], {"single": [], "multi": []})[arm].append(t["reward"])
        return {k: v for k, v in out.items() if v["single"] and v["multi"]}

    report = {"arm_labels": labels, "excluded": {}, "model_failures": {}, "pending_review": {}}
    for arm, ts in arms.items():
        report["excluded"][arm] = sorted((t["task"], t["reason"]) for t in ts if t["status"] == "env")
        report["model_failures"][arm] = sorted((t["task"], t["reason"]) for t in ts if t["status"] == "model")
        report["pending_review"][arm] = sorted(t["task"] for t in counted[arm] if t["flagged"]
                                               and os.path.relpath(t["trial"]) not in cleared
                                               and t["trial"] not in cleared)

    results = {}
    for label, include_flagged in (("main (audit policy)", False), ("including uncleared flags", True)):
        tasks = per_task(include_flagged)
        groups = {"all": sorted(tasks), "Research": sorted(t for t in tasks if t.startswith("R")),
                  "Engineering": sorted(t for t in tasks if t.startswith("E"))}
        results[label] = {
            "per_task": {t: {"single": tasks[t]["single"], "multi": tasks[t]["multi"],
                             "gain": sum(tasks[t]["multi"]) / len(tasks[t]["multi"])
                             - sum(tasks[t]["single"]) / len(tasks[t]["single"]),
                             "A12": _a12(tasks[t]["multi"], tasks[t]["single"])} for t in tasks},
            "groups": {g: analyse([(tasks[t]["single"], tasks[t]["multi"]) for t in ts],
                                  rope, boot, perms, bayes, seed) for g, ts in groups.items() if ts}}
    report["results"] = results
    report['task_identities'] = {task: [json.loads(s) for s in sorted({
        json.dumps(t['identity'], sort_keys=True) for ts in counted.values() for t in ts if t['task'] == task})]
        for task in identities}
    report['diagnostic_only'] = bool(incompatible or len(prints) > 1)
    if report['diagnostic_only']:
        for result in results.values():
            for group in result['groups'].values():
                group['verdict'] = 'diagnostic only: incompatible or unknown trial identities/configurations'
    report["settings"] = {"rope": rope, "bootstrap": boot, "permutations": perms,
                          "bayes_samples": bayes, "seed": seed,
                          "allow_mismatch": allow_mismatch, "incompatible_task_identities": incompatible}

    for arm in arms:
        print(f"{arm} ({labels.get(arm, 'no counted trials')}): {len(arms[arm])} trials, {len(counted[arm])} counted, "
              f"{len(report['excluded'][arm])} excluded, {len(report['pending_review'][arm])} awaiting review")
        for task, why in report["excluded"][arm]:
            print(f"    excluded  {task:<36} {why}")
        for task, why in report["model_failures"][arm]:
            print(f"    counted   {task:<36} model failure: {why}")
    for label, res in results.items():
        print(f"\n== {label}")
        print(f"{'task':<36} {'k_s':>3} {'k_m':>3} {'single':>7} {'multi':>7} {'gain':>7} {'A12':>5}")
        for t, r in sorted(res["per_task"].items(), key=lambda kv: kv[1]["gain"]):
            print(f"{t:<36} {len(r['single']):>3} {len(r['multi']):>3} "
                  f"{sum(r['single']) / len(r['single']):>7.3f} {sum(r['multi']) / len(r['multi']):>7.3f} "
                  f"{r['gain']:>+7.3f} {r['A12']:>5.2f}")
        for g, a in res["groups"].items():
            ci, bs = a["ci95"], a["bayes_signed_rank"]
            print(f"  {g:<12} n={a['n_tasks']:<3} P(improve)={a['P_improve']:.2f} "
                  f"[{ci['P_improve'][0]:.2f},{ci['P_improve'][1]:.2f}] p={a['p_permutation']['P_improve']:.2f}  "
                  f"gain={a['gain']:+.3f} [{ci['gain'][0]:+.3f},{ci['gain'][1]:+.3f}] "
                  f"p={a['p_permutation']['gain']:.2f}  IQM={a['gain_iqm']:+.3f}  "
                  f"Bayes(single/equiv/multi)={bs['single_better']:.2f}/{bs['equivalent']:.2f}/"
                  f"{bs['multi_better']:.2f}  -> {a['verdict']}")
    if json_out:
        with open(json_out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=1, ensure_ascii=False)
    return 0
