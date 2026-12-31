#!/bin/sh
set -eu
exec python3 /opt/contract/build.py "$@"
