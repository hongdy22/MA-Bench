#!/bin/bash
set -euo pipefail
rm -f /var/lib/overleaf/benchmark-ready
# Fail before readiness if the kernel cannot enforce compiler isolation.
probe=/var/lib/overleaf/data/compiles/boundary-selftest
mkdir -p "$probe"
chown www-data:www-data /var/lib/overleaf/data/compiles "$probe"
(cd "$probe" && /sbin/setuser www-data /opt/benchmark/compile-sandbox /usr/bin/true)
rmdir "$probe"
/sbin/my_init &
pid=$!
trap 'kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true' TERM INT
for ((i=0; i<180; i++)); do
  kill -0 "$pid" || exit 1
  if curl -fsS http://localhost/login >/dev/null 2>&1; then
    cd /overleaf/services/web
    node benchmark-bootstrap.js
    touch /var/lib/overleaf/benchmark-ready
    wait "$pid"
    exit $?
  fi
  sleep 5
done
exit 1
