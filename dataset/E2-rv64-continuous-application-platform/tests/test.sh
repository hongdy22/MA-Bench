#!/bin/bash
set -euo pipefail
mkdir -p /logs/verifier
infra_failure(){ printf '%s\n' '{"valid":0,"grader_failed":1,"internal_error":1,"audit_required":1}' >/logs/verifier/reward.json; }
trap infra_failure ERR
chown -hR 0:0 /app/submission
mkdir -p /work
chmod 755 /work
python3 /tests/preflight.py >/logs/verifier/preflight.json
control=()
if [[ "${RVVM_TRUSTED_CONTROL:-0}" == 1 ]]; then control+=(--trusted-control); fi
timeout -k 30 59000 python3 /tests/grade.py "${control[@]}" --submission /app/submission --work /work/run
cp /work/run/reward.json /logs/verifier/reward.json
cp /work/run/report.json /logs/verifier/report.json
