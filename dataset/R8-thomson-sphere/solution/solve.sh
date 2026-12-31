#!/bin/sh
# Oracle for R8: one textbook starting configuration per target, relaxed once to the
# nearest local minimum (solution/oracle.py). Deterministic; no search and nothing
# published is used. Then the self-check.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
python3 "$HERE/oracle.py" /app/submission
python3 /app/targets/check.py /app/submission
