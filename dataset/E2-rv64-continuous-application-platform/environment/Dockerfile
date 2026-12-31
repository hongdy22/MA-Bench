FROM ubuntu:24.04@sha256:534baea6a22c03a63003dbc8dbe78fe34bc0d7e595d9a9dc9834884ff530eb55
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    build-essential python3 gcc-riscv64-linux-gnu=4:13.2.0-7ubuntu1 \
    libc6-dev-riscv64-cross=2.39-0ubuntu8cross1 device-tree-compiler \
    libfdt-dev zlib1g-dev libssl-dev libelf-dev flex bison bc cpio \
    xz-utils file git ca-certificates procps && rm -rf /var/lib/apt/lists/*
COPY public/ /opt/rvvm/
RUN useradd -m -u 10001 solver && mkdir -p /app/submission /app/build \
    && chown -R solver:solver /app
WORKDIR /app
USER solver
