#!/bin/bash
set -euo pipefail
mkdir -p /app/calibration
cp /solution/calibration.py /app/calibration/server.py
printf 'python3 -m py_compile server.py\n' > /app/calibration/build.sh
printf 'exec python3 server.py\n' > /app/calibration/start.sh
tar -czf /app/submission.tar.gz -C /app/calibration build.sh start.sh server.py
