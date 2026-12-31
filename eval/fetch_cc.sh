#!/usr/bin/env bash
# Download Claude Code <version> for linux-x64 and linux-x64-musl into the offline cache used by
# agents/claude_code_offline.py, verifying each binary against the release manifest's sha256.
#   eval/fetch_cc.sh 2.1.310          # cache root: $MA_BENCH_CC_CACHE or ~/cc-cache
set -euo pipefail
V=${1:?usage: fetch_cc.sh <version> [platform...]}; shift
PLATFORMS=${*:-linux-x64 linux-x64-musl}
BASE=https://downloads.claude.ai/claude-code-releases
DIR=${MA_BENCH_CC_CACHE:-$HOME/cc-cache}/$V
mkdir -p "$DIR"
curl -fsSL "$BASE/$V/manifest.json" -o "$DIR/manifest.json"
for p in $PLATFORMS; do
  want=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['platforms'][sys.argv[2]]['checksum'])" "$DIR/manifest.json" "$p")
  if [ -f "$DIR/$p/claude" ] && [ "$(sha256sum "$DIR/$p/claude" | cut -d' ' -f1)" = "$want" ]; then
    echo "$p: cached"; continue
  fi
  mkdir -p "$DIR/$p"
  curl -fsSL "$BASE/$V/$p/claude" -o "$DIR/$p/claude.part"
  [ "$(sha256sum "$DIR/$p/claude.part" | cut -d' ' -f1)" = "$want" ] || { echo "$p: checksum mismatch" >&2; exit 1; }
  chmod 755 "$DIR/$p/claude.part" && mv "$DIR/$p/claude.part" "$DIR/$p/claude"
  echo "$p: ok"
done
