#!/bin/sh
set -eu
mkdir -p /logs/verifier
unset http_proxy https_proxy all_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY PYTHONPATH || true
exec timeout 110 python3 -I /tests/grade.py /app/submission.json \
  --reward-out /logs/verifier/reward.json --details-out /logs/verifier/details.json
