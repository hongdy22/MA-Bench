FROM python:3.13-slim-bookworm@sha256:a1165e272e578941b84abc79e4ab38a0305cd12803a5c4247979ac7655f4d641
COPY --chmod=644 research_score.py /tests/research_score.py
COPY grade.py secure_io.py test.sh frozen.json /tests/
RUN chmod 755 /tests/test.sh && mkdir -p /logs/verifier /app
WORKDIR /app
