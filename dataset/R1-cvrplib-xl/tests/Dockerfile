# Verifier image for MA-Bench R1 (CVRPLIB XL-n2168-k138, relabelled). Built from tests/
# only; shares nothing with the agent image. Pure-stdlib Python; no network needed.
# data/instance.vrp is the verifier's own copy of the instance (the agent's copy is
# never read); data/public_routes.json holds hashes of the published solution's routes.
FROM python:3.12.10-slim-bookworm@sha256:fd95fa221297a88e1cf49c55ec1828edd7c5a428187e67b5d1805692d11588db
COPY --chmod=644 research_score.py /tests/research_score.py
COPY --chmod=755 test.sh /tests/test.sh
COPY --chmod=644 verify_cvrp.py /tests/verify_cvrp.py
COPY data/ /tests/data/
RUN chmod -R go-w /tests \
 && python3 -I -B -c "import sys; sys.path.insert(0, '/tests'); import verify_cvrp as v; xy, q, cap = v.load_instance(); assert len(xy) == 2169 and cap == 800; print('verifier ok')"
WORKDIR /app
