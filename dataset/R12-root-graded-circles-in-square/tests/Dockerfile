# Verifier image for MA-Bench R12. Built from tests/ only; shares nothing with the
# agent image. Pure-stdlib Python; no network needed.
FROM python:3.12-slim@sha256:f77ac9e44ae96ef2c90b8053ea08c31f8be030f824196b0ae4db6d462c84e51f
COPY --chmod=644 research_score.py /tests/research_score.py
COPY --chmod=755 test.sh /tests/test.sh
COPY --chmod=644 verify_packing.py /tests/verify_packing.py
RUN chmod -R go-w /tests \
 && python3 -I -B -c "import sys; sys.path.insert(0, '/tests'); import verify_packing as v; v._tables_ok(); print('verifier ok')"
WORKDIR /app
