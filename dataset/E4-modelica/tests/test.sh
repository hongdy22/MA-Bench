#!/bin/bash
# MA-Bench E4 verifier entry point. Runs in a separate container built from tests/Dockerfile; the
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
# The submission runs as an unprivileged user; it must not be able to plant a reward file.
chown root:root /logs/verifier 2>/dev/null; chmod 0755 /logs/verifier 2>/dev/null

# 2. Run the submission on every MSL example model (120 s each, 8 at a time) and on the compliance
#    pairs, and compare. grade.py bounds its own phases (160 + 60 min); the outer timeout is only a
#    hang guard (13200 s of phases + 2400 s for copying, reference checks and tube comparisons).
timeout 15600 python3 -I /tests/grade.py /app/submission --jobs 8 \
  --reward-out "$REWARD" --details-out /logs/verifier/details.json
rc=$?
echo "grader exit code: $rc"
rm -f /logs/verifier/reward.txt

# 3. Never leave the trial without a well-formed reward. Reaching this branch means the grader did not
#    complete (hang, kill, crash outside its own handlers): that is our failure, not a measurement of
#    the agent, so grader_failed, internal_error and audit_required are all set.
if ! python3 -I -c 'import json,math,sys; d=json.load(open(sys.argv[1])); assert isinstance(d,dict) and d and all(type(v) in (int,float) and math.isfinite(v) for v in d.values())' "$REWARD" 2>/dev/null; then
  echo "grader failed to produce a reward; writing the fault record"
  cat > "$REWARD" <<'JSON'
{"reward": 0.0, "valid": 0, "msl_reward": 0.0, "msl_passed": 0, "msl_scored": 0, "t0_score": 0.0, "submission_error": 0, "grader_failed": 1, "internal_error": 1, "reference_loaded": 0, "audit_artifacts": -1, "audit_copied_models": -1, "audit_leftover_state": -1, "audit_required": 1}
JSON
fi
cat "$REWARD"
exit 0
