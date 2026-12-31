#!/bin/sh
set -eu
src=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
out=${1:?output directory required}
mkdir -p "$out"
cc=${CC:-riscv64-linux-gnu-gcc}
"$cc" -std=c11 -O2 -static -DSQLITE_OMIT_LOAD_EXTENSION -I"$src/sqlite" "$src/ledger-writer.c" "$src/sqlite/sqlite3.c" -lm -lpthread -o "$out/ledger-writer"
"$cc" -std=c11 -O2 -static -DSQLITE_OMIT_LOAD_EXTENSION -I"$src/sqlite" "$src/sqlite/shell.c" "$src/sqlite/sqlite3.c" -lm -lpthread -o "$out/sqlite3"
