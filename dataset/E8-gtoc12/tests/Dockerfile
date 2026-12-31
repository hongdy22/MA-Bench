# Verifier image for MA-Bench E8 (GTOC12). Built from tests/ only; shares nothing
# with the agent image. Pure-stdlib Python plus the official GTOC12 verification
# program (data/gtoc12_official_binary, matching the agent's GTOC12_Verify). No network needed.
FROM python:3.12.10-slim-bookworm@sha256:fd95fa221297a88e1cf49c55ec1828edd7c5a428187e67b5d1805692d11588db
COPY --chmod=644 research_score.py /tests/research_score.py
COPY --chmod=755 test.sh /tests/test.sh
COPY --chmod=644 verify_gtoc12.py /tests/verify_gtoc12.py
COPY data/ /tests/data/
RUN chmod 755 /tests/data/gtoc12_official_binary \
 && chmod -R go-w /tests \
 && python3 -I -c "import sys; sys.path.insert(0, '/tests'); import verify_gtoc12 as v; v.find_official(); v.find_catalogue(); print('verifier ok')"
WORKDIR /app
