# Agent environment for MA-Bench R1 (CVRPLIB XL-n2168-k138, relabelled). CPU only.
# Ships the instance (cvrp/instance.vrp.gz, unpacked below; identical bytes to the
# verifier's copy) and a self-check (cvrp/check.py) that parses a solution file and
# recomputes feasibility and cost exactly. No solution, no published solution file and
# no CVRP-specific heuristic code is shipped. General tools only: compilers, NumPy/SciPy
# (HiGHS inside scipy.optimize), Numba, Cython, pybind11, NetworkX, pandas, and Google
# OR-Tools (a general routing/CP/MIP library). Note that scipy 1.17 and
# ortools 9.15 each bundle HiGHS and cannot be imported into one process in either
# order (undefined-symbol ImportError), which would be an environment trap.
#
# procps/time/file/bc: standard inspection tools (-slim ships none of them).
# Base image pinned by digest (python 3.12.14, Debian 13); Python packages pinned in
# requirements.lock (a pip freeze of this image).
FROM python:3.12-slim@sha256:f77ac9e44ae96ef2c90b8053ea08c31f8be030f824196b0ae4db6d462c84e51f

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      build-essential cmake procps time file bc ca-certificates \
 && rm -rf /var/lib/apt/lists/*

# setuptools: Python 3.12 dropped distutils, and without setuptools Cython can be imported
# but cannot build anything (cythonize/pyximport fail), with no network to fix it later.
# The build compiles a one-line extension so this cannot silently regress.
COPY requirements.lock /opt/requirements.lock
RUN pip install --no-cache-dir -r /opt/requirements.lock \
 && python -c "import numpy, scipy, numba, Cython, pybind11, networkx, pandas; from scipy.optimize import milp; from ortools.constraint_solver import pywrapcp; from ortools.linear_solver import pywraplp; from ortools.sat.python import cp_model; print('deps ok')" \
 && printf 'def f(int n):\n    return 2 * n\n' > /tmp/cy_ok.pyx \
 && cythonize -q -i /tmp/cy_ok.pyx \
 && python -c "import sys; sys.path.insert(0, '/tmp'); import cy_ok; assert cy_ok.f(2) == 4; print('cython ok')" \
 && rm -rf /tmp/cy_ok* /tmp/build \
 && pip freeze > /opt/pip-freeze.txt

COPY cvrp/ /app/cvrp/
RUN gunzip /app/cvrp/instance.vrp.gz \
 && chmod 644 /app/cvrp/instance.vrp && chmod 755 /app/cvrp/check.py \
 && python3 -I -B -c "import sys; sys.path.insert(0, '/app/cvrp'); import check; xy, q, cap = check.load_instance(); assert len(xy) == 2169 and cap == 800; print('instance ok')"


# The runner gives this container 16 CPUs as a quota, but /proc still shows the host's
# core count, so OpenMP/OpenBLAS/Numba size their pools from the host and oversubscribe
# badly (measured: a 16-way job on a 128-core host made no progress in 6 minutes).
# Pin the pools to the cores the task actually declares. An agent may override these.
ENV OMP_NUM_THREADS=16 \
    OPENBLAS_NUM_THREADS=16 \
    MKL_NUM_THREADS=16 \
    NUMEXPR_NUM_THREADS=16 \
    NUMBA_NUM_THREADS=16

WORKDIR /app
