#!/usr/bin/env bash
# Pre-build the task images once, sending apt traffic to a mirror, so that harbor's own builds
# afterwards are pure cache hits. Nothing in the dataset changes: the mirror is reached through
# Docker's predefined `http_proxy` build argument, which is not part of the build-cache key.
#
#   eval/prewarm.sh [task-glob ...]        # default: every admitted task
# Env switches (apt only; nothing else is redirected):
#   APT_MIRROR=<http url>  rewrite deb.debian.org/security.debian.org/ubuntu to this mirror
#                          (default: off, builds direct)
#   APT_PROXY=<url>        use this HTTP proxy for the build instead of the mirror rewriter
#   PREWARM_PORT           port of the local mirror rewriter (default 3142)
#   PREWARM_HTTPS_PROXY    proxy for HTTPS traffic during the build (pip, git, ...), which no
#                          mirror can rewrite; unset = direct. Must be reachable from a container.
#                          auto = host-side relay through HTTPS_PROXY (credentials stay on host).
#   --exec COMMAND ...    run an image publishing/build command with the host proxy lifecycle.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PORT=${PREWARM_PORT:-3142}
MIRROR=${APT_MIRROR:-off}
PX=
if [ "${PREWARM_HTTPS_PROXY:-}" = auto ]; then
  [ -n "${HTTPS_PROXY:-}" ] || { echo 'auto relay requires HTTPS_PROXY on the host' >&2; exit 2; }
  [ -z "${APT_PROXY:-}" ] && [ "$MIRROR" != off ] || { echo 'auto relay requires the built-in mirror proxy' >&2; exit 2; }
fi
if [ -n "${APT_PROXY:-}" ]; then
  PX=$APT_PROXY; echo "apt via proxy $PX" >&2
elif [ "$MIRROR" != off ]; then
  BRIDGE=$(docker network inspect bridge -f '{{(index .IPAM.Config 0).Gateway}}')
  RELAY_ARGS=()
  [ "${PREWARM_HTTPS_PROXY:-}" != auto ] || RELAY_ARGS=(--upstream-proxy-env HTTPS_PROXY)
  python3 "$ROOT/eval/apt_mirror_proxy.py" --bind "$BRIDGE" --port "$PORT" --mirror "$MIRROR" "${RELAY_ARGS[@]}" &
  PROXY_PID=$!
  trap 'kill $PROXY_PID 2>/dev/null || true' EXIT
  sleep 1
  kill -0 "$PROXY_PID" 2>/dev/null || { echo 'host mirror proxy failed to start' >&2; exit 2; }
  PX="http://$BRIDGE:$PORT"; echo "apt via mirror $MIRROR" >&2
else
  echo "apt direct (no mirror, no proxy)" >&2
fi
ARGS=(); [ -n "$PX" ] && ARGS=(--build-arg "http_proxy=$PX" --build-arg "HTTP_PROXY=$PX")
BUILD_HTTPS_PROXY=${PREWARM_HTTPS_PROXY:-}
if [ "$BUILD_HTTPS_PROXY" = auto ]; then
  [ -n "$PX" ] || { echo 'auto HTTPS relay requires an active mirror proxy' >&2; exit 2; }
  BUILD_HTTPS_PROXY=$PX
fi
if [ -n "${PREWARM_HTTPS_PROXY:-}" ]; then
  ARGS+=(--build-arg "https_proxy=$BUILD_HTTPS_PROXY" --build-arg "HTTPS_PROXY=$BUILD_HTTPS_PROXY")
  echo "https via proxy" >&2
fi
if [ "${1:-}" = --exec ]; then
  shift
  export MA_BENCH_BUILD_HTTP_PROXY="$PX"
  export MA_BENCH_BUILD_HTTPS_PROXY="$BUILD_HTTPS_PROXY"
  "$@"
  exit $?
fi
globs=("$@"); [ ${#globs[@]} -gt 0 ] || globs=("*")
for dir in "$ROOT"/dataset/*/; do
  t=$(basename "$dir"); [ -f "$dir/task.toml" ] || continue
  match=0; for g in "${globs[@]}"; do [[ $t == $g ]] && match=1; done; [ $match = 1 ] || continue
  for sub in environment tests; do
    [ -f "$dir/$sub/Dockerfile" ] || continue
    echo "== $t/$sub" >&2
    docker build -q "${ARGS[@]}" \
      -t "mabench-prewarm/$(echo "$t" | tr 'A-Z' 'a-z'):$sub" "$dir/$sub" >/dev/null \
      && echo "   ok" >&2 || echo "   FAILED (harbor will build it itself)" >&2
  done
done
