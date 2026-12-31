#!/usr/bin/env bash
# Download Codex CLI <version> (linux-x64 npm package) into the offline cache used by
# agents/codex_offline.py, verifying the tarball against the registry's sha512 integrity.
#   eval/fetch_codex.sh 0.167.0       # cache root: $MA_BENCH_CODEX_CACHE or ~/codex-cache
# Registry: $NPM_REGISTRY (default https://registry.npmjs.org). The package's vendored static musl
# `codex`, `codex-code-mode-host` (runs the shell tool) and `rg` binaries are cached as
# <root>/<version>/linux-x64/; they run on glibc and musl images alike, so trials need neither
# node nor npm.
set -euo pipefail
V=${1:?usage: fetch_codex.sh <version>}
REG=${NPM_REGISTRY:-https://registry.npmjs.org}
DIR=${MA_BENCH_CODEX_CACHE:-$HOME/codex-cache}/$V/linux-x64
TOOLS="bin/codex bin/codex-code-mode-host codex-path/rg"
if [ -x "$DIR/codex" ] && [ -x "$DIR/codex-code-mode-host" ] && [ -x "$DIR/rg" ]; then echo "codex $V: cached"; exit 0; fi
mkdir -p "$DIR"; tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
curl -fsSL "$REG/@openai%2fcodex/$V-linux-x64" -o "$tmp/meta.json"
read -r url integrity < <(python3 -c "import json,sys;d=json.load(open(sys.argv[1]))['dist'];print(d['tarball'],d['integrity'])" "$tmp/meta.json")
curl -fsSL --retry 5 "$url" -o "$tmp/pkg.tgz"
got=$(python3 -c "import base64,hashlib,sys;print('sha512-'+base64.b64encode(hashlib.sha512(open(sys.argv[1],'rb').read()).digest()).decode())" "$tmp/pkg.tgz")
[ "$got" = "$integrity" ] || { echo "codex $V: integrity mismatch" >&2; exit 1; }
p=package/vendor/x86_64-unknown-linux-musl
tar xzf "$tmp/pkg.tgz" -C "$tmp" $(for t in $TOOLS; do echo "$p/$t"; done)
for t in $TOOLS; do
  n=$(basename "$t"); install -m 755 "$tmp/$p/$t" "$DIR/$n.part" && mv "$DIR/$n.part" "$DIR/$n"
done
"$DIR/codex" --version
