#!/bin/bash
set -euo pipefail
unset http_proxy https_proxy all_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY
mkdir -p /logs/verifier
printf '%s\n' '{"reward":0,"audit_required":1,"grader_failed":1}' > /logs/verifier/reward.json
exec timeout 7140s timeout --kill-after=10s 7120s python3 -I /tests/verify.py
