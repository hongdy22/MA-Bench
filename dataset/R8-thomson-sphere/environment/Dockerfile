# Agent environment for MA-Bench R8 (Thomson problem, twelve numbers of charges on the sphere). CPU only.
# Ships only the target list and the problem's self-check (targets/check.py, generated
# from the verifier with everything but parsing and the energy removed). No configuration
# for any target, no published coordinates and no cluster-optimisation code.
# General tools only, the same set as the other Research tasks (R7): gcc/g++
# (OpenMP), git, NumPy, SciPy, Numba, Cython, NetworkX, pandas, OR-Tools (CP-SAT), HiGHS
# (highspy) and z3. procps/time/file/bc: standard inspection tools. Base image pinned by
# digest (Python 3.12.14, Debian 13); Python packages pinned in requirements.lock (the same
# lock file as R7, so the layers are shared).
FROM python:3.12-slim@sha256:f77ac9e44ae96ef2c90b8053ea08c31f8be030f824196b0ae4db6d462c84e51f

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      build-essential git procps time file bc ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && { gcc --version | head -1; git --version; dpkg-query -W gcc g++ libc6 git; } > /opt/build-versions.txt

# The build compiles a one-line Cython extension so a missing setuptools cannot silently
# leave Cython unable to build anything (there is no network to fix it later).
COPY requirements.lock /opt/requirements.lock
RUN pip install --no-cache-dir -r /opt/requirements.lock \
 && python -c "import numpy, scipy, numba, networkx, z3, pandas; from scipy.optimize import milp; from ortools.sat.python import cp_model; print('deps ok')" \
 && python -c "import highspy; highspy.Highs(); print('highspy ok')" \
 && printf 'def f(int n):\n    return 2 * n\n' > /tmp/cy_ok.pyx \
 && cythonize -q -i /tmp/cy_ok.pyx \
 && python -c "import sys; sys.path.insert(0, '/tmp'); import cy_ok; assert cy_ok.f(2) == 4; print('cython ok')" \
 && rm -rf /tmp/cy_ok* /tmp/build \
 && pip freeze > /opt/pip-freeze.txt

COPY targets/ /app/targets/
RUN chmod 755 /app/targets/check.py && chmod 644 /app/targets/targets.txt \
 && mkdir -p /app/submission \
 && python3 /app/targets/check.py /app/submission | grep -q '"valid": 0'

# The runner gives this container 16 CPUs as a quota, but /proc still shows the host's
# core count, so OpenMP/OpenBLAS/Numba size their pools from the host and oversubscribe
# badly. Pin the pools to the cores the task declares. An agent may override these.
ENV OMP_NUM_THREADS=16 \
    OPENBLAS_NUM_THREADS=16 \
    MKL_NUM_THREADS=16 \
    NUMEXPR_NUM_THREADS=16 \
    NUMBA_NUM_THREADS=16

WORKDIR /app
