FROM python:3.12.13-slim-bookworm@sha256:4766d8b510c428e595d74b9cc5bbb2fae8e26316fffb4adc89908d79aacd58a2 AS sandbox-builder
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev linux-libc-dev
COPY reference/compile-sandbox.c /tmp/compile-sandbox.c
RUN cc -static -O2 -Wall -Wextra -Werror /tmp/compile-sandbox.c -o /tmp/compile-sandbox
FROM sharelatex/sharelatex:5.5.4@sha256:1b7fce9d49b70b11559923d098a022378dcf7332d643d8dabb891a7d3fe1b518
COPY reference/start.sh /opt/benchmark/start.sh
COPY reference/bootstrap.js /overleaf/services/web/benchmark-bootstrap.js
ENTRYPOINT ["bash", "/opt/benchmark/start.sh"]
COPY --from=sandbox-builder /tmp/compile-sandbox /opt/benchmark/compile-sandbox
COPY reference/harden.js /opt/benchmark/harden.js
# setuid + an empty mount point: only used where the kernel lacks Landlock (see compile-sandbox.c)
RUN node /opt/benchmark/harden.js && rm /opt/benchmark/harden.js \
 && chmod 4755 /opt/benchmark/compile-sandbox && mkdir -m 0755 /opt/benchmark/compile-root
