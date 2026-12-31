#!/bin/sh
# Oracle for R1. Builds a Clarke-Wright savings solution (+ 2-opt per route) on the
# shipped instance, inside the agent container, then runs the container's self-check.
# A textbook construction, far from the best known solution; nothing published is used.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
python3 "$HERE/savings.py" /app/cvrp/instance.vrp /app/submission.sol
python3 /app/cvrp/check.py /app/submission.sol
