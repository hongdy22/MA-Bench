#!/bin/sh
# Reference attempt. The budget is a parameter because the oracle is a search: it spends
# whatever it is given and reports the best defect it reached, so a short replay is a
# smoke test and the full agent budget is the honest baseline.
set -eu
P1F_OUT=/app/submission.json P1F_BUDGET_SEC="${P1F_BUDGET_SEC:-600}" \
  python3 -I /solution/oracle.py
