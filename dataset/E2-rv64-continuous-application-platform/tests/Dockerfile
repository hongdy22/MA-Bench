FROM ubuntu:24.04@sha256:534baea6a22c03a63003dbc8dbe78fe34bc0d7e595d9a9dc9834884ff530eb55 AS qemu-build
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    build-essential python3 python3-venv python3-tomli python3-packaging meson \
    ninja-build pkg-config dpkg-dev quilt libglib2.0-dev libpixman-1-dev \
    libfdt-dev libslirp-dev zlib1g-dev ca-certificates xz-utils \
    && rm -rf /var/lib/apt/lists/*
COPY vendor/qemu /opt/qemu-source
COPY build_qemu.py /opt/build_qemu.py
RUN python3 /opt/build_qemu.py

FROM ubuntu:24.04@sha256:534baea6a22c03a63003dbc8dbe78fe34bc0d7e595d9a9dc9834884ff530eb55
COPY vendor/packages /opt/engine-packages
COPY check_packages.py /opt/check_packages.py
RUN printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d && chmod 755 /usr/sbin/policy-rc.d \
    && apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3 \
    && python3 /opt/check_packages.py \
    && apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
       /opt/engine-packages/*.deb build-essential python3 \
       gcc-riscv64-linux-gnu=4:13.2.0-7ubuntu1 libc6-dev-riscv64-cross=2.39-0ubuntu8cross1 \
       device-tree-compiler libfdt-dev libssl-dev libelf-dev zlib1g-dev \
       libslirp0 libpixman-1-0 bubblewrap xz-utils file e2fsprogs cpio procps \
    && rm -rf /var/lib/apt/lists/* /opt/engine-packages \
    && useradd --uid 2200 --create-home --shell /bin/bash vmnode \
    && mkdir -p /app/submission /app/build /work /logs/verifier /opt/vm-assets \
    && chmod 755 /work && chmod 700 /logs/verifier
COPY --from=qemu-build /build/qemu-system-riscv64 /usr/bin/qemu-system-riscv64
COPY --from=qemu-build /build/BUILD.json /opt/qemu-build.json
COPY . /tests
RUN cp -r /tests/boot/. /opt/vm-assets/ \
    && mkdir -p /opt/vm-assets/execution \
    && tar -xJf /tests/assets/execution.tar.xz -C /opt/vm-assets/execution \
    && python3 /tests/bind_runtime.py && chmod 700 /opt/vm-assets \
    && find /tests -type f -exec chmod 600 {} + \
    && chmod 711 /tests && chmod 644 /tests/node_supervisor.py
# The non-root namespace launcher binds only this public supervisor. All private
# inputs stay unreadable; the resulting candidate namespace contains no /tests.
ENV PYTHONDONTWRITEBYTECODE=1
ENV PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
WORKDIR /tests
CMD ["bash", "/tests/test.sh"]
