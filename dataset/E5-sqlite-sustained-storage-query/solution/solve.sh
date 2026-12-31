#!/bin/sh
set -eu
solution=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
mkdir -p /app/sqlite-rust/src
cp -R "$solution/src/." /app/sqlite-rust/src/
cp "$solution/MIGRATION.md" /app/sqlite-rust/MIGRATION.md
/app/build.sh
