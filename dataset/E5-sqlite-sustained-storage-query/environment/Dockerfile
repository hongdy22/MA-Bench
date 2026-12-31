FROM rust:1.85.1-bookworm@sha256:e51d0265072d2d9d5d320f6a44dde6b9ef13653b035098febd68cce8fa7c0bc4
ENV LC_ALL=C TZ=UTC CARGO_NET_OFFLINE=true PYTHONDONTWRITEBYTECODE=1 TMPDIR=/build-tmp
RUN mkdir -p /build-tmp /opt/contract /app && chmod 1777 /build-tmp
COPY toolchain /opt/toolchain
RUN python3 /opt/toolchain/install.py && python3 /opt/toolchain/probe.py /opt/toolchain/probe-record
COPY vendor /opt/contract/vendor
COPY raw /opt/contract/raw
COPY bridge.c BRIDGE.md PRODUCT.md build.py install_docs.py /opt/contract/
RUN python3 /opt/contract/install_docs.py && chmod 644 /opt/contract/PRODUCT.md \
    && useradd -m -u 1000 agent
COPY starter /app/sqlite-rust
COPY build.sh smoke.py /app/
RUN chmod 755 /app/build.sh && chown -R agent:agent /app
WORKDIR /app/sqlite-rust
USER agent
