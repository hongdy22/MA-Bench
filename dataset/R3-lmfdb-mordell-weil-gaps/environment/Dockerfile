# Public upstream Sage 10.9 release, pinned to its immutable OCI index.
FROM sagemath/sagemath:10.9@sha256:e068670ae5863b54b2550e72437ec637b0283acb0dc712c8584c124dbf44e667
USER root
ENTRYPOINT []
ENV PATH=/usr/local/bin:/usr/bin:/bin PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 DOT_SAGE=/tmp/dot-sage HOME=/home/solver
RUN printf '%s\n' '#!/bin/sh' 'exec /usr/bin/sage -python "$@"' > /usr/local/bin/python \
    && chmod 755 /usr/local/bin/python \
    && ln -s python /usr/local/bin/python3 \
    && /usr/sbin/useradd --create-home --shell /bin/bash --groups sage solver \
    && mkdir -p /app \
    && chown solver:solver /app
COPY --chown=solver:solver pool.json calibration.json /app/
WORKDIR /app
USER solver
CMD ["sleep", "infinity"]
