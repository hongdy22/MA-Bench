#!/bin/sh
# Oracle for E8. Copies a precomputed one-ship solution into place.
# solution/oracle_Result.txt was produced by solution/build_ship.py on the shipped
# (relabelled) catalogue:
#   python3 solution/build_ship.py --catalogue environment/gtoc12/GTOC12_Asteroids_Data.txt \
#       --out solution/oracle_Result.txt --ids 8637
# One ship, one asteroid, launch -> rendezvous (deploy) -> stay -> collect -> Earth flyby.
# Our own Lambert + Newton-shooting legs; nothing taken from any published solution.
# The precomputed file is used (instead of rebuilding here) to keep the oracle run fast
# and independent of numba; rebuilding is deterministic and gives the same bytes.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
cp "$HERE/oracle_Result.txt" /app/submission.txt
python3 /app/gtoc12/gtoc12_check.py /app/submission.txt
