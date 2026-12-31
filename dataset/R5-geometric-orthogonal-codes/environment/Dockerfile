FROM python:3.12.10-slim-bookworm@sha256:fd95fa221297a88e1cf49c55ec1828edd7c5a428187e67b5d1805692d11588db
RUN apt-get update && apt-get install -y --no-install-recommends build-essential procps \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir numpy==2.2.6 scipy==1.15.3 sympy==1.13.3 \
       networkx==3.4.2 \
    && useradd -m -u 1000 solver && mkdir /app && chown solver:solver /app
WORKDIR /app
WORKDIR /app
USER solver
