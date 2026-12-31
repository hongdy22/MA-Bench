# Agent environment for MA-Bench E4 (a Modelica compiler + simulator, judged on the MSL examples).
#
# What the agent gets: compilers, numerical libraries, Python with numpy/scipy/sympy/networkx, and
# the Modelica Standard Library source at commit 4c40388 -- WITHOUT its ReferenceResults/ directory
# (reference trajectories, Dymola creation/translation/check logs) and without any .git history.
# No Modelica tool of any kind is installed (no OpenModelica, no rumoca, no FMU runtime); the last
# RUN step fails the build if one is found.
# Base pinned by digest (Python 3.12.14, Debian 13.7 "trixie"), same as tests/Dockerfile.
FROM python:3.12-slim@sha256:f77ac9e44ae96ef2c90b8053ea08c31f8be030f824196b0ae4db6d462c84e51f

# procps = free/ps/top. The same packages are installed in the verifier image, where the submitted
# `simulate` runs.
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential gfortran cmake pkg-config git \
      libsundials-dev liblapack-dev libblas-dev libsuitesparse-dev zlib1g-dev \
      ca-certificates curl procps less file \
 && rm -rf /var/lib/apt/lists/* \
 && { gcc --version | head -1; dpkg-query -W gcc g++ gfortran libsundials-dev libsuitesparse-dev; } > /opt/build-versions.txt

RUN pip install --no-cache-dir numpy==2.5.3 scipy==1.18.1 sympy==1.14.0 networkx==3.7 mpmath==1.3.0 \
 && python -c "import numpy, scipy.integrate, sympy, networkx; print('deps ok')"

# Modelica Standard Library, the commit the reference results were taken from (BSD-3-Clause).
ARG MSL_COMMIT=4c40388dde27ccb6702cea876adbf54c76d75b97
ARG MSL_SHA256=12db5937f9dcf5405cb6c640525adb8d159437bee7eb7c51dd312a0f0de96c85
RUN curl -fsSL --retry 5 --retry-all-errors --connect-timeout 30 --max-time 900 -o /tmp/msl.tgz "https://github.com/modelica/ModelicaStandardLibrary/archive/${MSL_COMMIT}.tar.gz" \
 && echo "${MSL_SHA256}  /tmp/msl.tgz" | sha256sum -c - \
 && mkdir -p /opt/msl \
 && tar xzf /tmp/msl.tgz -C /opt/msl --strip-components=1 --exclude='*/ReferenceResults' --exclude='*/.git*' \
 && rm /tmp/msl.tgz \
 && test ! -e /opt/msl/ReferenceResults \
 && test -z "$(find /opt/msl -name 'comparisonSignals.txt' -o -name 'creation.txt' -o -name '*_passed.log' | head -1)" \
 && chmod -R a-w /opt/msl

# The model list (name, experiment settings, signals to write) and the format checker.
COPY models.json.gz /opt/e4/models.json.gz
COPY check_result.py /opt/e4/check_result.py
RUN gunzip /opt/e4/models.json.gz && python3 -c "import json; assert len(json.load(open('/opt/e4/models.json'))) == 534" \
 && chmod -R a-w /opt/e4 \
 && if find / -xdev \( -iname '*openmodelica*' -o -iname 'omc' -o -iname '*rumoca*' -o -iname 'libSimulationRuntimeC*' \) 2>/dev/null | grep -q .; then \
      echo 'a Modelica tool is present in the agent image' >&2; exit 1; fi

WORKDIR /app
