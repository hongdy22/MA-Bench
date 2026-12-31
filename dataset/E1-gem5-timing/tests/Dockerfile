# Verifier image for MA-Bench E1 (pinned gem5 timing replication). Built from tests/ only.
# It owns the oracle: gem5 v25.1.0.1 built from the release source (sha256-pinned), the
# hidden-scenario generator, the no-simulation anchor fakes and the grader. None of this is
# ever in the agent image; the only input taken from the agent is /app/model (task.toml
# artifacts). Base pinned by digest, same as environment/.
FROM python:3.12-slim@sha256:f77ac9e44ae96ef2c90b8053ea08c31f8be030f824196b0ae4db6d462c84e51f

# Build gem5.opt for RISCV. Every simulation result the task depends on comes from this
# binary, so the source is pinned by sha256 and the build is checked by running one
# scenario whose statistics are pinned (see grade.py: GEM5_SELFTEST).
ARG GEM5_TAG=v25.1.0.1
ARG GEM5_SHA256=86bf3123e68c953db3d5358017e1649419a2c02944cf8b4c390911c06aa119b9
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential m4 zlib1g-dev ca-certificates curl procps \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir scons==4.10.1 \
 && curl -fsSL -o /tmp/gem5.tgz "https://github.com/gem5/gem5/archive/refs/tags/${GEM5_TAG}.tar.gz" \
 && echo "${GEM5_SHA256}  /tmp/gem5.tgz" | sha256sum -c - \
 && mkdir -p /opt/gem5 && tar xzf /tmp/gem5.tgz -C /opt/gem5 --strip-components=1 && rm /tmp/gem5.tgz \
 && cd /opt/gem5 && (yes | scons build/RISCV/gem5.opt -j"$(nproc)" --ignore-style > /opt/gem5-build.log 2>&1 || (tail -50 /opt/gem5-build.log; exit 1)) \
 && strip --strip-debug build/RISCV/gem5.opt \
 && mv build/RISCV/gem5.opt /opt/gem5.opt \
 && find /opt/gem5 -mindepth 1 -maxdepth 1 ! -name configs ! -name COPYING ! -name LICENSE -exec rm -rf {} + \
 && mkdir -p /opt/gem5/build/RISCV && mv /opt/gem5.opt /opt/gem5/build/RISCV/gem5.opt \
 && /opt/gem5/build/RISCV/gem5.opt --version 2>&1 | head -5 > /opt/gem5-version.txt; cat /opt/gem5-version.txt

# The submitted predictor runs here, so this image carries the agent image's runtime: the same base,
# build-essential (from the gem5 step above) and the same Python packages, at the same versions.
RUN pip install --no-cache-dir numpy==2.5.3 numba==0.67.0 cython==3.3.0 setuptools==84.0.0 \
 && python -c "import numpy, numba, Cython; print('deps ok')" \
 && command -v setpriv prlimit pkill

COPY --chmod=755 test.sh /tests/test.sh
COPY --chmod=644 grade.py scenario_gen.py anchor_fakes.py rvasm.py /tests/
COPY --chmod=644 data/ /tests/data/
# gem5, the generator, the hidden-set seeds and the grader are root-only: the predictor runs as
# uid 65534 and must not be able to read or execute any of them.
RUN chmod 700 /opt/gem5 /tests && chmod 755 /tests/test.sh && chown -R root:root /opt/gem5 /tests \
 && chmod 700 /opt/gem5-build.log 2>/dev/null; true
WORKDIR /app
