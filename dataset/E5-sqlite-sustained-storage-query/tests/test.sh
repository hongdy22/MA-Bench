#!/bin/sh
set -eu
mkdir -p /logs/verifier
python3 -I /tests/outcome.py start
finish() {
  status=$?
  trap - EXIT HUP INT TERM
  python3 -I /tests/outcome.py finish "$status"
}
trap finish EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
env -i PATH=/usr/local/cargo/bin:/usr/bin:/bin LC_ALL=C TZ=UTC PYTHONDONTWRITEBYTECODE=1 CARGO_NET_OFFLINE=true TMPDIR=/work timeout 64800 python3 -I /tests/verify.py "$@"
