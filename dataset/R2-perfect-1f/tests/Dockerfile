FROM python:3.12.10-slim-bookworm@sha256:fd95fa221297a88e1cf49c55ec1828edd7c5a428187e67b5d1805692d11588db
COPY --chmod=644 research_score.py /tests/research_score.py
COPY test.sh verify_p1f.py reference_floor.json /tests/
WORKDIR /app
