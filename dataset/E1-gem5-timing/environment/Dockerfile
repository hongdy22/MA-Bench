# Agent environment for MA-Bench E1 (replicate gem5 v25.1.0.1 O3 timing from committed traces).
#
# Two stages. The first builds the pinned gem5 and generates the public training corpus with it;
# the second is the agent image and receives ONLY the corpus and gem5's parameter dump from the
# first. No gem5 binary, source, library or Python package reaches the agent image, and the last
# RUN step below fails the build if any trace of one does.
# Base pinned by digest (Python 3.12.14, Debian 13.7 "trixie"), same as tests/Dockerfile.

# ---- stage 1: oracle (discarded) -----------------------------------------------------------------
FROM python:3.12-slim@sha256:f77ac9e44ae96ef2c90b8053ea08c31f8be030f824196b0ae4db6d462c84e51f AS oracle
# Byte-identical to the gem5 step of tests/Dockerfile, so both
# images run the same simulator build.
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
COPY oracle/ /oracle/
# The digest is that of the 150 expected-value records the task was calibrated on.
RUN python3 /oracle/make_public.py /public 97c398be62f511e81150c78602f9fbda1872a82f5523cc4a8e6a4b9a4215d923 \
 && chmod -R a-w /public

# ---- stage 2: the agent image ------------------------------------------------------------------
FROM python:3.12-slim@sha256:f77ac9e44ae96ef2c90b8053ea08c31f8be030f824196b0ae4db6d462c84e51f

# procps = free/ps/top. build-essential = gcc/g++/make for compiled models.
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential ca-certificates procps \
 && rm -rf /var/lib/apt/lists/* \
 && { gcc --version | head -1; dpkg-query -W gcc g++ libc6; } > /opt/build-versions.txt

# The same Python packages are installed in the verifier image, where the submitted predictor runs.
# setuptools: without it Cython can be imported but cannot build anything on Python 3.12.
RUN pip install --no-cache-dir numpy==2.5.3 numba==0.67.0 cython==3.3.0 setuptools==84.0.0 \
 && python -c "import numpy, numba, Cython; print('deps ok')" \
 && printf 'def f(int n):\n    return 2 * n\n' > /tmp/cy_ok.pyx \
 && cythonize -q -i /tmp/cy_ok.pyx \
 && python -c "import sys; sys.path.insert(0, '/tmp'); import cy_ok; assert cy_ok.f(2) == 4; print('cython ok')" \
 && rm -rf /tmp/cy_ok* /tmp/build \
 && printf 'import numba, numpy as np\n@numba.njit\ndef f(a):\n    s = 0\n    for x in a:\n        s += x\n    return s\nassert f(np.arange(10)) == 45\nprint("numba ok")\n' > /tmp/nb_ok.py \
 && python /tmp/nb_ok.py && rm -f /tmp/nb_ok.py \
 && pip freeze > /opt/pip-freeze.txt

# The runner gives this container 16 CPUs as a quota while /proc shows the host's cores; pin the pools.
ENV OMP_NUM_THREADS=16 OPENBLAS_NUM_THREADS=16 MKL_NUM_THREADS=16 NUMBA_NUM_THREADS=16

WORKDIR /app
COPY --from=oracle /public/scenarios /app/scenarios
COPY --from=oracle /public/gem5_config.ini /app/gem5_config.ini
RUN mkdir -p /app/submission \
 && test "$(ls /app/scenarios | wc -l)" = 150 \
 && for d in /app/scenarios/*; do for f in program.elf program.lst trace.txt.gz commit_cycles.txt.gz gem5_stats.txt expected.json; do test -s "$d/$f" || { echo "missing $d/$f"; exit 1; }; done; done \
 && echo "corpus ok"

# Build-time guarantee that the oracle did not leak into this image: no gem5 executable, library,
# source tree, Python package or configuration script anywhere on the filesystem. The only files
# allowed to carry the name are the parameter dump /app/gem5_config.ini and the per-scenario
# statistics dumps /app/scenarios/*/gem5_stats.txt (text tables of counters).
RUN set -e; \
    hits="$(find / -xdev \( -path /proc -o -path /sys \) -prune -o \( -iname '*gem5*' -o -iname 'm5' -o -iname '_m5' -o -name 'se.py' -o -path '*/src/cpu/o3*' -o -path '*/src/mem/cache*' \) -print 2>/dev/null | grep -vE '^/app/gem5_config\.ini$|^/app/scenarios/[a-z]+_[0-9]{3}[ab]?/gem5_stats\.txt$' || true)"; \
    if [ -n "$hits" ]; then echo "gem5 artefact found in agent image:"; echo "$hits"; exit 1; fi; \
    if grep -rIl --exclude-dir=proc --exclude-dir=sys --exclude-dir=scenarios -e 'namespace gem5' -e 'gem5::' -e 'class BaseO3CPU' / 2>/dev/null; then echo "gem5 source text found in agent image"; exit 1; fi; \
    if pip list 2>/dev/null | grep -i gem5; then echo "gem5 Python package in agent image"; exit 1; fi; \
    echo "no gem5 in agent image"
