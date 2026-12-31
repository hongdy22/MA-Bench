#!/bin/bash
# MA-Bench R7 (covering designs) verifier entry point. Runs in a separate container built
# from tests/Dockerfile; the only input taken from the agent is the directory
# /app/submission (declared as the artifact in task.toml).
set -u

# 1. The grader needs no network. Isolation is the harness's job: run this container with
#    no network at all (e.g. `docker run --network none`). Proxy variables are dropped so
#    that nothing below can pick one up.
mkdir -p /logs/verifier
unset http_proxy https_proxy ftp_proxy all_proxy no_proxy \
      HTTP_PROXY HTTPS_PROXY FTP_PROXY ALL_PROXY NO_PROXY || true

REWARD=/logs/verifier/reward.json
rm -f "$REWARD" /logs/verifier/reward.txt

# 2. Exact verification, stdlib only, clean environment (python -I: no PYTHON* variables,
#    no user site, no cwd on sys.path). Two record-size designs verify in about 0.5 s and
#    the largest admissible files (5000 blocks each) in a few seconds; 300 s is a hang guard.
/usr/bin/env -i PATH=/usr/local/bin:/usr/bin:/bin \
  /usr/bin/timeout 300 /usr/local/bin/python3 -I /tests/verify_cover.py /app/submission \
  --reward-out "$REWARD" --details-out /logs/verifier/details.json
rc=$?
echo "verifier exit code: $rc"

# 3. Never leave the trial without a well-formed reward. Every problem WITH THE SUBMISSION
#    is handled inside the grader. Reaching this branch means the grader itself crashed or
#    hung, which is never a measurement of the agent: the zero written here carries
#    grader_failed = 1 AND audit_required = 1, so it reads "look at the logs", not "the
#    model produced nothing". The field list matches verify_cover.py.
if ! /usr/local/bin/python3 -I -c 'import json,math,sys; d=json.load(open(sys.argv[1])); assert isinstance(d,dict) and d and all(type(v) in (int,float) and math.isfinite(v) for v in d.values())' "$REWARD" 2>/dev/null; then
  echo "verifier failed to produce a reward; writing zeros with grader_failed=1"
  cat > "$REWARD" <<'JSON'
{"reward": 0.0, "n_valid": 0, "total_blocks": 0, "c30_9_4_valid": 0, "c30_9_4_blocks": 0, "c30_9_4_reward": 0.0, "c30_9_4_ties_record": 0, "c30_9_4_beats_record": 0, "c30_9_4_below_oracle": 0, "c30_9_4_public_copy": 0, "c27_13_6_valid": 0, "c27_13_6_blocks": 0, "c27_13_6_reward": 0.0, "c27_13_6_ties_record": 0, "c27_13_6_beats_record": 0, "c27_13_6_below_oracle": 0, "c27_13_6_public_copy": 0, "public_corpus_loaded": 0, "grader_failed": 1, "audit_required": 1}
JSON
fi
cat "$REWARD"
exit 0
