#!/bin/bash
set -euo pipefail
out=$1
cc -std=c11 -O2 -Wall -Wextra /submission/rvvm.c -o "$out/rvvm"
install -m 755 /submission/service.py "$out/service"
