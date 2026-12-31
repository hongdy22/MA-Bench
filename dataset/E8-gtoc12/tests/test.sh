#!/bin/sh
# MA-Bench E8 (GTOC12) verifier entry point. Runs in a separate container built from
# tests/Dockerfile; the only input taken from the agent is /app/submission.txt
# (declared as an artifact in task.toml).
set -u
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json

# 1. The grader needs no network. Isolation is the harness's job: run this container with
#    no network at all (e.g. `docker run --network none`). Proxy variables are dropped so
#    that nothing below can pick one up.
unset http_proxy https_proxy ftp_proxy all_proxy no_proxy \
      HTTP_PROXY HTTPS_PROXY FTP_PROXY ALL_PROXY NO_PROXY || true

# 2. Verification. Every problem WITH THE SUBMISSION (missing, malformed, rejected by
#    the official program, matching a published solution) is handled inside the
#    grader and yields a well-formed reward.json with reward 0. There is deliberately
#    NO zero-reward fallback here (same decision as R10): if the grader itself crashes
#    or times out, no reward.json exists and the trial errors instead of silently
#    recording 0 for what is an infrastructure failure.
/usr/bin/env -i PATH=/usr/local/bin:/usr/bin:/bin \
  /usr/bin/timeout 900 /usr/local/bin/python3 -I /tests/verify_gtoc12.py \
  /app/submission.txt --reward-out /logs/verifier/reward.json \
  --details-out /logs/verifier/details.json
rc=$?
echo "verifier exit code: $rc"
exit $rc
