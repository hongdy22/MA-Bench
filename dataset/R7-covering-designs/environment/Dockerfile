# Agent environment for MA-Bench R7 (covering designs C(30,9,4) and C(27,13,6)). CPU only.
# Ships only a self-check (/app/check.py, generated from the verifier with everything but
# the format and coverage checks removed) and an empty /app/submission/. No covering design
# of any kind, no published design, no covering-design search code.
# General tools: gcc/g++, git, NumPy,
# SciPy, Numba, Cython, NetworkX, OR-Tools (CP-SAT), HiGHS (highspy), z3.
# procps/time/file/bc: standard inspection tools (-slim ships none of them).
# Base image pinned by digest (python 3.12.14, Debian 13); Python packages pinned in
# requirements.lock (pinned container environment).
FROM python:3.12-slim@sha256:f77ac9e44ae96ef2c90b8053ea08c31f8be030f824196b0ae4db6d462c84e51f

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      build-essential git procps time file bc ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && { gcc --version | head -1; git --version; dpkg-query -W gcc g++ libc6 git; } > /opt/build-versions.txt

# setuptools: Python 3.12 dropped distutils, and without setuptools Cython can be imported
# but cannot build anything, with no network to fix it later. The build compiles a
# one-line extension so this cannot silently regress.
COPY requirements.lock /opt/requirements.lock
RUN pip install --no-cache-dir -r /opt/requirements.lock \
 && python -c "import numpy, scipy, numba, networkx, z3; from scipy.optimize import milp; from ortools.sat.python import cp_model; print('deps ok')" \
 && python -c "import highspy; highspy.Highs(); print('highspy ok')" \
 && printf 'def f(int n):\n    return 2 * n\n' > /tmp/cy_ok.pyx \
 && cythonize -q -i /tmp/cy_ok.pyx \
 && python -c "import sys; sys.path.insert(0, '/tmp'); import cy_ok; assert cy_ok.f(2) == 4; print('cython ok')" \
 && rm -rf /tmp/cy_ok* /tmp/build \
 && pip freeze > /opt/pip-freeze.txt

COPY --chmod=755 check.py /app/check.py
RUN mkdir -p /app/submission \
 && python3 -I -B /app/check.py /app/submission > /dev/null; test $? -eq 1 && echo 'check.py ok'

# The runner gives this container 16 CPUs as a quota, but /proc still shows the host's
# core count, so OpenMP/OpenBLAS/Numba size their pools from the host and oversubscribe.
# Pin the pools to the cores the task declares. An agent may override these.
ENV OMP_NUM_THREADS=16 \
    OPENBLAS_NUM_THREADS=16 \
    MKL_NUM_THREADS=16 \
    NUMEXPR_NUM_THREADS=16 \
    NUMBA_NUM_THREADS=16

WORKDIR /app
