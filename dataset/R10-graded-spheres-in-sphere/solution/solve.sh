#!/bin/sh
# Oracle for R10: a scaled face-centred cubic ball per target (solution/oracle.py), no
# optimisation. Deterministic; nothing published is used. Then the self-check.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
python3 "$HERE/oracle.py" /app/submission
python3 /app/targets/check.py /app/submission
