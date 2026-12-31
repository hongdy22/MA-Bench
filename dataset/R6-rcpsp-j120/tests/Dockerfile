# Verifier image for MA-Bench R6 (RCPSP, open PSPLIB j120 instances). Built from tests/ only;
# shares nothing with the agent image except the problem data (data/sm/*.sm and
# data/instances.txt are byte-identical to the agent's copies; the grader checks them against
# a pinned digest at load). data/bounds.json holds the literature values per instance and
# never reaches the agent in this form. Pure-stdlib Python; no network needed.
# Base pinned by digest (Python 3.12.14, Debian 13), same image as environment/.
FROM python:3.12-slim@sha256:f77ac9e44ae96ef2c90b8053ea08c31f8be030f824196b0ae4db6d462c84e51f
COPY --chmod=644 research_score.py /tests/research_score.py
COPY --chmod=755 test.sh /tests/test.sh
COPY --chmod=644 verify_rcpsp.py /tests/verify_rcpsp.py
COPY data/ /tests/data/
RUN chmod -R go-w /tests && chmod -R a+rX /tests \
 && python3 -I -B -c "import sys; sys.path.insert(0, '/tests'); import verify_rcpsp as v; ins = v.load_instances(); v.load_bounds([i.name for i in ins]); print('verifier ok')"
WORKDIR /app
