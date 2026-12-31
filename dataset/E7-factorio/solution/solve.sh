#!/bin/bash
set -euo pipefail
mkdir -p /app/submission
printf '#!/bin/sh
exit 0
' > /app/submission/build.sh
printf '#!/bin/sh
printf "{}\\n"
' > /app/submission/start.sh
tar -czf /app/submission.tar.gz -C /app/submission build.sh start.sh
