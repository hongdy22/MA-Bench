#!/bin/sh
# Oracle for R11: a scaled hexagonal disc per target (solution/oracle.py), no
# optimisation. Deterministic; nothing published is used. Then the self-check.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
python3 "$HERE/oracle.py" /app/submission
python3 /app/targets/check.py /app/submission
