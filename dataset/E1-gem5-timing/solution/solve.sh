#!/bin/bash
# Oracle for E1: installs a modest trace-driven O3 timing model as /app/submission.
#
# Minimal trace-driven O3 timing baseline for end-to-end oracle verification.
# Replays the committed trace through LRU L1I/L1D/L2 caches, a tournament predictor + BTB and a
# simplified 8-wide out-of-order dataflow model, then applies per-family linear corrections fitted
# on the public scenarios (model.json, P.json). It does not use anything the agent does not have.
set -euo pipefail
mkdir -p /app/submission
cp /solution/model/predict /solution/model/feats.py /solution/model/sim.py \
   /solution/model/P.json /solution/model/model.json /app/submission/
chmod 755 /app/submission/predict
# smoke test on one public scenario: must print one JSON object with the seven keys
/app/submission/predict /app/scenarios/core_000a | python3 -c 'import json,sys; d=json.loads(sys.stdin.read().strip().splitlines()[-1]); assert {"cycles","l1i_miss","l1d_miss","l2_miss","mispred","dram_read_row_hits","mem_order_violations"} <= set(d), d; print("oracle predictor ok:", d)'
