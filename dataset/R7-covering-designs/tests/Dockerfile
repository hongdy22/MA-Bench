# Verifier image for MA-Bench R7 (covering designs C(30,9,4) and C(27,13,6)). Built from
# tests/ only; shares nothing with the agent image. Pure-stdlib Python; needs no network.
# data/public_fingerprints.json holds relabelling-invariant fingerprints of the published
# record designs (never the designs themselves); the grader pins its sha256.
# Base pinned by digest (Python 3.12.14, Debian 13), the same image as environment/.
FROM python:3.12-slim@sha256:f77ac9e44ae96ef2c90b8053ea08c31f8be030f824196b0ae4db6d462c84e51f
COPY --chmod=644 research_score.py /tests/research_score.py
COPY --chmod=755 test.sh /tests/test.sh
COPY --chmod=644 verify_cover.py /tests/verify_cover.py
COPY --chmod=644 data/public_fingerprints.json /tests/data/public_fingerprints.json
RUN chmod -R go-w /tests \
 && python3 -I -B -c "import sys; sys.path.insert(0, '/tests'); import verify_cover as v; c = v.load_corpus(); assert sorted(c) == ['C(27,13,6)', 'C(30,9,4)']; [v.anchors(i) for i in v.INSTANCES]; print('verifier ok')"
WORKDIR /app
