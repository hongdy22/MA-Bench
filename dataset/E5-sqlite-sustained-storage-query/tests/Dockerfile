FROM rust:1.85.1-bookworm@sha256:e51d0265072d2d9d5d320f6a44dde6b9ef13653b035098febd68cce8fa7c0bc4
ENV LC_ALL=C TZ=UTC CARGO_NET_OFFLINE=true PYTHONDONTWRITEBYTECODE=1 TMPDIR=/build-tmp
RUN mkdir -p /build-tmp /opt/contract /app && chmod 1777 /build-tmp
COPY toolchain /opt/toolchain
RUN python3 /opt/toolchain/install.py && python3 /opt/toolchain/probe.py /opt/toolchain/probe-record
RUN mkdir -p /work /app/sqlite-rust /logs/verifier
COPY . /tests
RUN python3 /tests/build_reference.py \
    && cc -O2 -I/tests/raw /tests/rpc.c -o /opt/service-rpc-x86_64 -ldl \
    && aarch64-linux-gnu-gcc-12 -O2 -I/tests/raw /tests/rpc.c -o /opt/service-rpc-aarch64 -ldl \
    && cc -O2 -shared -fPIC -I/tests/raw /tests/business_ext.c -o /opt/service-extension-x86_64.so \
    && aarch64-linux-gnu-gcc-12 -O2 -shared -fPIC -I/tests/raw /tests/business_ext.c -o /opt/service-extension-aarch64.so \
    && cp /tests/launch.py /tests/security.py /opt/ \
    && cp /tests/build.py /tests/bridge.c /tests/BRIDGE.md /opt/contract/ \
    && cp -r /tests/raw /opt/contract/raw \
    && python3 /tests/bind_runtime.py \
    && rm -rf /build-tmp/* \
    && chmod 700 /tests /opt/truth /logs/verifier
RUN useradd -u 2000 -M candidate && useradd -u 2001 -M compiler \
    && useradd -u 2002 -M oracle && useradd -u 2003 -M interop
WORKDIR /app
