#!/bin/sh
set -eu
src=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
out=${1:?output binary path required}
"${CC:-riscv64-linux-gnu-gcc}" -std=c11 -O2 -static -Wall -Wextra "$src/net-ledger.c" -o "$out"
