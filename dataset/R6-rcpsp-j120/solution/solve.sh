#!/bin/sh
# Oracle for R6. Priority-rule sampling (latest finish time, regret-biased) with
# forward-backward improvement, 300 samples per instance, fixed seeds: a textbook
# construction of the 1990s, run inside the agent container on its 16 cores (about a
# minute). Nothing published is used; the output is identical on every machine.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
mkdir -p /app/submission
python3 "$HERE/sampling_fbi.py" /app/data /app/submission 300
python3 /app/check.py /app/submission --out /app/check.json > /dev/null
python3 -c "import json; d = json.load(open('/app/check.json')); print('valid', d['valid'], 'total makespan', d['total_makespan'])"
