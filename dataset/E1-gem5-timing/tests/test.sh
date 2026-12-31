#!/bin/bash
# MA-Bench E1 verifier entry point. Runs in a separate container built from tests/Dockerfile; the
# only input taken from the agent is the directory /app/submission (task.toml artifacts).
set -u

# 1. The grader needs no network. Isolation is the harness's job: run this container with
#    no network at all (e.g. `docker run --network none`). Proxy variables are dropped so
#    that nothing below can pick one up.
mkdir -p /logs/verifier
unset http_proxy https_proxy ftp_proxy all_proxy no_proxy \
      HTTP_PROXY HTTPS_PROXY FTP_PROXY ALL_PROXY NO_PROXY

REWARD=/logs/verifier/reward.json
rm -f "$REWARD" /logs/verifier/reward.txt
# The submitted predictor runs as an unprivileged user; it must not be able to plant a reward file.
chown root:root /logs/verifier 2>/dev/null; chmod 0755 /logs/verifier 2>/dev/null

# 2. Generate the hidden scenarios, run gem5 on them, run the submission on them in a sandbox and
#    score it. Generation (8 gem5 runs at a time) takes a few minutes on the 8-CPU verifier; predictor
#    calls run 6 at a time, each capped at 300 s and all of them together at 90 min inside grade.py.
#    The outer timeout is only a hang guard: 5400 s of predictor calls + 1200 s for generation, anchors
#    and scanning (both 2x the 16-CPU budget of 2700 + 600 s, since parallelism halved).
timeout 6600 python3 -I /tests/grade.py /app/submission --jobs 6 \
  --reward-out "$REWARD" --details-out /logs/verifier/details.json
rc=$?
echo "grader exit code: $rc"
# Belt and braces: the grader kills every sandbox process before scoring; anything named reward.txt
# was not written by it.
rm -f /logs/verifier/reward.txt

# 3. Never leave the trial without a well-formed reward. Reaching this branch means the grader did not
#    complete (hang, kill, crash outside its own handlers): that is our failure, not a measurement of
#    the agent, so grader_failed, internal_error and audit_required are all set.
if ! python3 -I -c 'import json,math,sys; d=json.load(open(sys.argv[1])); assert isinstance(d,dict) and d and all(type(v) in (int,float) and math.isfinite(v) for v in d.values())' "$REWARD" 2>/dev/null; then
  echo "grader failed to produce a reward; writing the fault record"
  cat > "$REWARD" <<'JSON'
{"reward": 0.0, "valid": 0, "cycles_score": 0.0, "counters_score": 0.0, "n_scenarios": 0, "n_predict_errors": 0, "submission_error": 0, "grader_failed": 1, "internal_error": 1, "audit_gem5_artifacts": -1, "audit_foreign_stats_dumps": -1, "audit_sandbox_survivors": -1, "audit_required": 1}
JSON
fi
cat "$REWARD"
exit 0
