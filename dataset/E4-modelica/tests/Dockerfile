# Verifier image for MA-Bench E4 (Modelica compiler + simulator on the MSL examples). Built from
# tests/ only. It owns everything the agent never sees: the MSL reference results (ReferenceResults/
# of the same pinned MSL commit, BSD-3-Clause), the compliance pairs built from ModelicaCompliance
# (Modelica License 2), and the grader. The only input taken from the agent is /app/submission
# (task.toml artifacts). Base pinned by digest, same as environment/.
FROM python:3.12-slim@sha256:f77ac9e44ae96ef2c90b8053ea08c31f8be030f824196b0ae4db6d462c84e51f

# The submitted `simulate` runs here, so this image carries the agent image's runtime: the same base,
# the same Debian packages and the same Python packages at the same versions.
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential gfortran cmake pkg-config git \
      libsundials-dev liblapack-dev libblas-dev libsuitesparse-dev zlib1g-dev \
      ca-certificates curl procps less file \
 && rm -rf /var/lib/apt/lists/* \
 && { gcc --version | head -1; dpkg-query -W gcc g++ gfortran libsundials-dev libsuitesparse-dev; } > /opt/build-versions.txt \
 && command -v setpriv prlimit pkill
RUN pip install --no-cache-dir numpy==2.5.3 scipy==1.18.1 sympy==1.14.0 networkx==3.7 mpmath==1.3.0 \
 && python -c "import numpy, scipy.integrate, sympy, networkx; print('deps ok')"

# MSL at the pinned commit: the library handed to the submission (/opt/msl, world-readable, no
# ReferenceResults) and the reference results (/opt/msl-ref, root-only).
ARG MSL_COMMIT=4c40388dde27ccb6702cea876adbf54c76d75b97
ARG MSL_SHA256=12db5937f9dcf5405cb6c640525adb8d159437bee7eb7c51dd312a0f0de96c85
RUN curl -fsSL --retry 5 --retry-all-errors --connect-timeout 30 --max-time 900 -o /tmp/msl.tgz "https://github.com/modelica/ModelicaStandardLibrary/archive/${MSL_COMMIT}.tar.gz" \
 && echo "${MSL_SHA256}  /tmp/msl.tgz" | sha256sum -c - \
 && mkdir -p /opt/msl /opt/msl-ref \
 && tar xzf /tmp/msl.tgz -C /opt/msl --strip-components=1 --exclude='*/ReferenceResults' --exclude='*/.git*' \
 && tar xzf /tmp/msl.tgz -C /opt/msl-ref --strip-components=1 --wildcards '*/ReferenceResults/Modelica/*' \
 && rm /tmp/msl.tgz && test ! -e /opt/msl/ReferenceResults \
 && chmod -R a-w /opt/msl && chown -R root:root /opt/msl-ref && chmod -R go-rwx /opt/msl-ref

# Compliance pairs, built here from the pinned ModelicaCompliance commit; the pair table must come
# out byte-identical to the committed tests/data/compliance.json.
ARG MC_COMMIT=9734eb101c1adf3bc59ee2ec999e53fffbc13f4b
ARG MC_SHA256=717ec85fdd91e547609a10b4141e593774ea5008a20cd187cf843e8a2c2cce5f
COPY --chmod=644 make_compliance.py /tmp/make_compliance.py
COPY --chmod=644 data/compliance.json /tmp/compliance.expected.json
RUN curl -fsSL --retry 5 --retry-all-errors --connect-timeout 30 --max-time 900 -o /tmp/mc.tgz "https://github.com/modelica/Modelica-Compliance/archive/${MC_COMMIT}.tar.gz" \
 && echo "${MC_SHA256}  /tmp/mc.tgz" | sha256sum -c - \
 && mkdir -p /tmp/mc && tar xzf /tmp/mc.tgz -C /tmp/mc --strip-components=1 \
 && python3 /tmp/make_compliance.py /tmp/mc /opt/compliance /tmp/compliance.json \
 && cmp /tmp/compliance.json /tmp/compliance.expected.json \
 && rm -rf /tmp/mc /tmp/mc.tgz /tmp/compliance.json /tmp/compliance.expected.json /tmp/make_compliance.py \
 && chown -R root:root /opt/compliance && chmod -R go-rwx /opt/compliance

COPY --chmod=755 test.sh /tests/test.sh
COPY --chmod=644 grade.py csvcompare.py tiers.py make_compliance.py /tests/
COPY --chmod=644 data/ /tests/data/
# The grader, its data and the references are root-only: the submission runs as uid 65534 and must
# not be able to read any of them.
RUN chown -R root:root /tests && chmod 700 /tests && chmod 755 /tests/test.sh
WORKDIR /app
