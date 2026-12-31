#!/bin/sh
# Oracle for R7. Inside the agent container: compile the textbook randomised greedy
# covering (solution/greedy_cover.c: point-by-point greedy extension, then removal of
# redundant blocks), run 16 seeds per instance in parallel, keep the smallest design, and
# run the container's self-check. Takes a few seconds; nothing published is used.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
gcc -O2 -o "$WORK/greedy_cover" "$HERE/greedy_cover.c"
mkdir -p /app/submission
for vkt in "30 9 4" "27 13 6"; do
  set -- $vkt
  for s in 0 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
    "$WORK/greedy_cover" "$1" "$2" "$3" "$s" "$WORK/d_$1_$s.txt" > /dev/null &
  done
  wait
  best=$(for f in "$WORK"/d_"$1"_*.txt; do echo "$(grep -c . "$f") $f"; done | sort -n -k1,1 -k2,2 | head -1 | cut -d' ' -f2)
  cp "$best" "/app/submission/cover-$1-$2-$3.txt"
done
python3 /app/check.py /app/submission
