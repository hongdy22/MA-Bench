# Agent environment for MA-Bench E8 (GTOC12 asteroid-mining fleet). CPU only.
# Ships: the official GTOC12 problem and format documents, the official Linux
# verification program (unmodified), the asteroid catalogue (asteroid IDs relabelled
# for this benchmark, orbital elements unchanged), the official one-ship example file
# with its ID relabelled, and a self-check wrapper around the official program.
# No trajectory design code for this problem and no published solution is shipped.
#
# procps/time/file/bc: standard inspection tools (-slim ships none of them).
# poppler-utils: pdftotext, so the PDFs can be read from a shell.
# pykep 3.0.1 pins heyoka==7.10.1. hapsira 0.18.0 pins matplotlib<3.8, whose only
# py3.12 build is compiled against NumPy 1.x and breaks pykep's import under NumPy 2,
# so hapsira is installed with --no-deps next to a current matplotlib.
# The pykep 3.0.1 cp312 wheel (the only cp312 build on PyPI) omits the TOPS benchmark
# data that pykep/trajopt/gym/__init__.py loads at import time, so `import pykep`
# fails. pykep_tops/ holds those four files verbatim from github.com/esa/pykep master
# (last changed 2026-05-22, before the 3.0.1 upload); they are generic low-thrust
# test problems, unrelated to this task.
# hapsira 0.18.0 (latest) imports astropy's matrix_product, removed in astropy 6.1;
# its single use is rewritten to the equivalent `@` product.
# All Python packages are pinned in requirements.lock (a pip freeze of this image).
FROM python:3.12.14-slim-bookworm@sha256:392307d22300de8b5986851a12d9176dfc0fc073e65bf6523ebd7dcbeb23564e

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      build-essential gfortran procps time file bc poppler-utils ca-certificates \
 && rm -rf /var/lib/apt/lists/*

COPY requirements.lock /opt/requirements.lock
RUN pip install --no-cache-dir -r /opt/requirements.lock \
 && pip install --no-cache-dir --no-deps hapsira==0.18.0 \
 && f=/usr/local/lib/python3.12/site-packages/hapsira/frames/ecliptic.py \
 && grep -q 'matrix_product(rot_matrix, _earth_detilt_matrix)' $f \
 && sed -i -e '/^    matrix_product,$/d' \
           -e 's/matrix_product(rot_matrix, _earth_detilt_matrix)/rot_matrix @ _earth_detilt_matrix/' $f \
 && ! grep -q matrix_product $f

COPY pykep_tops/ /usr/local/lib/python3.12/site-packages/pykep/trajopt/gym/tops/

RUN python -c "import numpy, scipy, sympy, numba, pykep, heyoka, pygmo, casadi, ortools, pyscipopt, highspy, hapsira; print('deps ok')" \
 && python -c "import casadi as ca; x = ca.SX.sym('x'); r = ca.nlpsol('s', 'ipopt', {'x': x, 'f': (x - 2)**2}, {'ipopt.print_level': 0, 'print_time': 0})(x0=0); assert abs(float(r['x']) - 2) < 1e-6; print('ipopt ok')" \
 && python -c "from hapsira.bodies import Sun; from hapsira.twobody import Orbit; import astropy.units as u; print(Orbit.from_classical(Sun, 1.5e8*u.km, 0.1*u.one, 1*u.deg, 0*u.deg, 0*u.deg, 0*u.deg).period.to(u.day))" \
 && python -c "import pykep as pk; print(pk.__version__)" \
 && pip freeze > /opt/pip-freeze.txt

COPY gtoc12/ /app/gtoc12/
RUN chmod 755 /app/gtoc12/GTOC12_Verify /app/gtoc12/gtoc12_check.py \
 && ln -s /app/gtoc12/GTOC12_Verify /usr/local/bin/GTOC12_Verify \
 && mkdir /tmp/smoke && cd /tmp/smoke \
 && cp /app/gtoc12/GTOC12_Asteroids_Data.txt . && cp /app/gtoc12/Result_example.txt Result.txt \
 && /app/gtoc12/GTOC12_Verify | grep -q 'Check successfully' \
 && python /app/gtoc12/gtoc12_check.py /app/gtoc12/Result_example.txt \
 && cd / && rm -rf /tmp/smoke

WORKDIR /app
