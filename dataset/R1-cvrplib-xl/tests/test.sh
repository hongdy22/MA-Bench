#!/bin/sh
# MA-Bench R1 (CVRPLIB XL) verifier entry point. Runs in a separate container built from
# tests/Dockerfile; the only input taken from the agent is /app/submission.sol (declared
# as an artifact in task.toml).
set -u
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json

# 1. The grader needs no network. Isolation is the harness's job: run this container with
#    no network at all (e.g. `docker run --network none`). Proxy variables are dropped so
#    that nothing below can pick one up.
unset http_proxy https_proxy ftp_proxy all_proxy no_proxy \
      HTTP_PROXY HTTPS_PROXY FTP_PROXY ALL_PROXY NO_PROXY || true

# 2. Verification. Every problem WITH THE SUBMISSION (missing, symlinked, malformed,
#    infeasible, wrong Cost line, a copy of the published solution) is handled inside the
#    grader and yields a well-formed reward.json with reward 0. There is deliberately NO
#    zero-reward fallback here: if the grader itself crashes or
#    times out -- it normally takes well under a second -- no reward.json exists and the
#    trial errors, instead of an infrastructure failure being recorded as a real 0.
/usr/bin/env -i PATH=/usr/local/bin:/usr/bin:/bin \
  /usr/bin/timeout 120 /usr/local/bin/python3 -I /tests/verify_cvrp.py \
  /app/submission.sol --reward-out /logs/verifier/reward.json \
  --details-out /logs/verifier/details.json
rc=$?
echo "verifier exit code: $rc"
cat /logs/verifier/reward.json 2>/dev/null || true
exit $rc
