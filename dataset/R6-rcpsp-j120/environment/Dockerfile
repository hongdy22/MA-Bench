# Agent environment for MA-Bench R6 (RCPSP, the 272 open PSPLIB j120 instances). CPU only.
# Ships the unmodified PSPLIB instance files (data/<name>.sm), the instance list, the published
# best known makespans and lower bounds as values (data/bounds.json; PSPLIB publishes no
# schedules, so none exist to ship), and a self-check (check.py, generated from the verifier
# with everything but the mechanical rules removed). No schedules, no solver code from any
# record holder. General tools only: compilers, NumPy,
# SciPy (HiGHS inside scipy.optimize), Numba, Cython, NetworkX, pandas, OR-Tools (CP-SAT) and
# z3. highspy is deliberately NOT installed: highspy 1.15.1 and
# ortools 9.15 bundle different HiGHS builds and cannot be imported into one process.
# procps/time/file/bc: standard inspection tools (-slim ships none of them).
# Base image pinned by digest (python 3.12.14, Debian 13); pip versions pinned; apt versions
# recorded at build time in /opt/build-versions.txt.
FROM python:3.12-slim@sha256:f77ac9e44ae96ef2c90b8053ea08c31f8be030f824196b0ae4db6d462c84e51f

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      build-essential git procps time file bc ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && { gcc --version | head -1; git --version; dpkg-query -W gcc g++ libc6 git; } > /opt/build-versions.txt

# setuptools: Python 3.12 dropped distutils, and without setuptools Cython can be imported
# but cannot build anything, with no network to fix it later. The build compiles a
# one-line extension (absolute /tmp paths only) so this cannot silently regress.
# (Shared base toolchain layers across tasks.)
RUN pip install --no-cache-dir \
      numpy==2.5.3 scipy==1.18.1 numba==0.67.0 cython==3.3.0 setuptools==84.0.0 \
      networkx==3.7 ortools==9.15.6755 z3-solver==4.15.4.0 \
 && python -c "import numpy, scipy, numba, networkx, z3; from scipy.optimize import milp; from ortools.sat.python import cp_model; print('deps ok')" \
 && printf 'def f(int n):\n    return 2 * n\n' > /tmp/cy_ok.pyx \
 && cythonize -q -i /tmp/cy_ok.pyx \
 && python -c "import sys; sys.path.insert(0, '/tmp'); import cy_ok; assert cy_ok.f(2) == 4; print('cython ok')" \
 && rm -rf /tmp/cy_ok* /tmp/build \
 && pip freeze > /opt/pip-freeze.txt

COPY data/ /app/data/
COPY check.py /app/check.py
RUN chmod 644 /app/data/* && chmod 755 /app/check.py \
 && mkdir -p /app/submission \
 && python3 -I -B -c "import sys; sys.path.insert(0, '/app'); import check; assert len(check.load_instances()) == 272; print('instances ok')"

# The runner gives this container 16 CPUs as a quota, but /proc still shows the host's core
# count, so OpenMP/OpenBLAS/Numba size their pools from the host and oversubscribe. Pin the
# pools to the cores the task declares. An agent may override these.
ENV OMP_NUM_THREADS=16 \
    OPENBLAS_NUM_THREADS=16 \
    MKL_NUM_THREADS=16 \
    NUMEXPR_NUM_THREADS=16 \
    NUMBA_NUM_THREADS=16

WORKDIR /app
