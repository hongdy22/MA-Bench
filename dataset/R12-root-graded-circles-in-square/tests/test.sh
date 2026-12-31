#!/bin/sh
# MA-Bench R12 verifier entry point. Runs in a separate container built from
# tests/Dockerfile; the only input taken from the agent is the directory /app/submission
# (declared as an artifact in task.toml).
set -u
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json /logs/verifier/details.json

# The grader needs no network; isolation is the harness's job. Proxy variables are dropped
# so that nothing below can pick one up.
unset http_proxy https_proxy ftp_proxy all_proxy no_proxy \
      HTTP_PROXY HTTPS_PROXY FTP_PROXY ALL_PROXY NO_PROXY || true

# Every problem WITH THE SUBMISSION yields a well-formed reward.json from the grader.
# Problems OF THE GRADER (its two energy routines disagree, an unexpected exception) also
# yield reward.json, with grader_failed = 1 and audit_required = 1. If the grader itself
# crashes or times out, the fallback below writes reward 0 WITH grader_failed = 1 and
# audit_required = 1, so an infrastructure failure is never a silent model zero
/usr/bin/env -i PATH=/usr/local/bin:/usr/bin:/bin \
  /usr/bin/timeout 400 /usr/local/bin/python3 -I -B /tests/verify_packing.py \
  /app/submission --reward-out /logs/verifier/reward.json \
  --details-out /logs/verifier/details.json
rc=$?
echo "verifier exit code: $rc"
if [ "$rc" -ne 0 ] || [ ! -s /logs/verifier/reward.json ]; then
  echo '{"reward": 0.0, "valid": 0, "grader_failed": 1, "audit_required": 1, "fallback": 1}' \
    > /logs/verifier/reward.json
fi
cat /logs/verifier/reward.json
exit 0
