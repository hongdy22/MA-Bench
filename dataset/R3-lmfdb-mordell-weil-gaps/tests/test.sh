#!/bin/sh
set -eu
/bin/mkdir -p /logs/verifier
/bin/rm -f /logs/verifier/reward.txt /logs/verifier/reward.json /logs/verifier/details.json
unset http_proxy https_proxy ftp_proxy all_proxy no_proxy HTTP_PROXY HTTPS_PROXY FTP_PROXY ALL_PROXY NO_PROXY || true
# A verifier/source/kernel/output fault fails the trial; it is never a model zero.
exec /usr/bin/env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=/root DOT_SAGE=/tmp/dot-sage OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1 /usr/bin/timeout 110 python -I /tests/grade.py /app/submission.json --reward-out /logs/verifier/reward.json --details-out /logs/verifier/details.json
