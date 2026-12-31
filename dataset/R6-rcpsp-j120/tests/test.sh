#!/bin/bash
# MA-Bench R6 verifier entry point. Runs in a separate container built from tests/Dockerfile;
# the only input taken from the agent is the directory /app/submission (declared as an
# artifact in task.toml).
set -u

# 1. The grader needs no network. Isolation is the harness's job: run this container with no
#    network at all (e.g. `docker run --network none`). Proxy variables are dropped so that
#    nothing below can pick one up.
mkdir -p /logs/verifier
unset http_proxy https_proxy ftp_proxy all_proxy no_proxy \
      HTTP_PROXY HTTPS_PROXY FTP_PROXY ALL_PROXY NO_PROXY

REWARD=/logs/verifier/reward.json
rm -f "$REWARD" /logs/verifier/reward.txt

# 2. Exact verification (python -I: ignore PYTHON* variables, user site, cwd on sys.path).
#    A full bundle verifies in under a second; 120 s is only a hang guard.
/usr/bin/env -i PATH=/usr/local/bin:/usr/bin:/bin \
  timeout 120 python3 -I /tests/verify_rcpsp.py /app/submission \
  --reward-out "$REWARD" --details-out /logs/verifier/details.json
rc=$?
echo "verifier exit code: $rc"

# 3. Never leave the trial without a well-formed reward, and never let that fallback look like
#    a measurement. Every problem WITH THE SUBMISSION is handled inside the grader (reward 0,
#    grader_failed 0). Reaching this branch means the grader itself crashed or hung, which is
#    our failure, so the zero carries grader_failed = 1 AND audit_required = 1: a human reads
#    the logs before the number is used.
if ! python3 -I -c 'import json,math,sys; d=json.load(open(sys.argv[1])); assert isinstance(d,dict) and d and all(type(v) in (int,float) and math.isfinite(v) for v in d.values())' "$REWARD" 2>/dev/null; then
  echo "verifier failed to produce a reward; writing zeros"
  cat > "$REWARD" <<'JSON'
{"reward": 0.0, "valid": 0, "total_makespan": 0, "excess_over_best_known": 0, "n_instances": 272, "n_feasible": 0, "n_invalid": 0, "n_equal_best_known": 0, "n_below_best_known": 0, "n_above_best_known": 0, "improvement_below_best_known": 0, "n_at_lower_bound": 0, "n_below_lower_bound": 0, "gap_to_lower_bound_sum": 0, "apd_vs_critical_path": 0.0, "better_than_oracle": 0, "rank_score": 0.0, "grader_failed": 1, "audit_required": 1}
JSON
fi
cat "$REWARD"
exit 0
