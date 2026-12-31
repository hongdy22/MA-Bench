#!/bin/sh
# MA-Bench R2 verifier entry point. Runs in a separate container built from
# tests/Dockerfile; the only input taken from the agent is /app/submission.json
# (declared as an artifact in task.toml). The verifier imports nothing beyond the
# standard library, so the image needs no packages at all.
set -eu
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json

# 1. Network isolation is enforced by the evaluation harness. Drop every proxy
#    variable before touching agent data so the verifier itself has no network path.
unset http_proxy https_proxy ftp_proxy all_proxy no_proxy \
      HTTP_PROXY HTTPS_PROXY FTP_PROXY ALL_PROXY NO_PROXY || true

# 2. Exact verification. Unlike fallback-tolerant tasks, this has NO zero-reward fallback on
#    purpose: an infrastructure failure must leave no reward and error the trial rather
#    than silently scoring 0. A malformed or absent submission is a different thing --
#    the verifier handles that itself and writes reward 0.
#
#    110 s is a wide margin: the adversarial worst case the grader admits is
#    MAX_PER_TARGET = 2 candidates at each of the 12 targets, every one of them a full
#    valid 1-factorisation (the 2n = 100 cell alone is C(99,2) = 4851 cycle walks per
#    candidate), which still completes well within the limit.
exec /usr/bin/env -i PATH=/usr/local/bin:/usr/bin:/bin \
  /usr/bin/timeout 110 /usr/local/bin/python3 -I /tests/verify_p1f.py \
  /app/submission.json --reward-out /logs/verifier/reward.json \
  --details-out /logs/verifier/details.json
