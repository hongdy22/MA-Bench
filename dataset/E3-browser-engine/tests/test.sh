#!/bin/bash
# MA-Bench E3 verifier entry point. Runs in a separate container built from tests/Dockerfile; the only input
# taken from the agent is the directory /app/submission (task.toml artifacts).
set -u

# 1. Network isolation of this container comes from the harness (it runs with no network); nothing here
#    depends on the network. Proxy variables are dropped so that nothing even tries.
mkdir -p /logs/verifier
unset http_proxy https_proxy ftp_proxy all_proxy no_proxy \
      HTTP_PROXY HTTPS_PROXY FTP_PROXY ALL_PROXY NO_PROXY

REWARD=/logs/verifier/reward.json
rm -f "$REWARD" /logs/verifier/reward.txt
# The submission runs as unprivileged slot users; it must not be able to plant a reward file, read the grader,
# or keep state anywhere between two pages: no world-writable directory may remain.
chown root:root /logs/verifier 2>/dev/null; chmod 0755 /logs/verifier 2>/dev/null
chmod 700 /tests 2>/dev/null
for d in /tmp /var/tmp /dev/shm /run/lock /dev/mqueue; do [ -d "$d" ] && chmod 0755 "$d" 2>/dev/null; done

# 2. Render every hidden page (each in its own sandboxed process, 7 at a time on the 8-CPU / 32 GiB verifier) and
#    score. grade.py bounds the renders to 24,686 s itself (3 h at 16 at a time, scaled by 16/7); the outer timeout
#    (that + 1800 s for loading, scanning and scoring, as before) is only a hang guard.
timeout 26500 python3 -I /tests/grade.py /app/submission --jobs 7 \
  --reward-out "$REWARD" --details-out /logs/verifier/details.json
rc=$?
echo "grader exit code: $rc"
rm -f /logs/verifier/reward.txt

# 3. Never leave the trial without a well-formed reward. Reaching this branch means the grader did not complete
#    (hang, kill, crash outside its own handlers): that is our failure, not a measurement of the agent, so
#    grader_failed, internal_error and audit_required are all set.
if ! python3 -I -c 'import json,math,sys; d=json.load(open(sys.argv[1])); assert isinstance(d,dict) and d and all(type(v) in (int,float) and math.isfinite(v) for v in d.values())' "$REWARD" 2>/dev/null; then
  echo "grader failed to produce a reward; writing the fault record"
  cat > "$REWARD" <<'JSON'
{"reward": 0.0, "valid": 0, "passed": 0, "p3_passed": 0, "n_scored": 0, "submission_error": 0, "grader_failed": 1, "internal_error": 1, "data_loaded": 0, "dev_mode": 0, "audit_artifacts": -1, "audit_chrome_identical": -1, "audit_leftover_processes": -1, "audit_required": 1}
JSON
fi
cat "$REWARD"
exit 0
