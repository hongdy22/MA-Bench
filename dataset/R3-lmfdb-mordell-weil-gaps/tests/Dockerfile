FROM sagemath/sagemath:10.9@sha256:e068670ae5863b54b2550e72437ec637b0283acb0dc712c8584c124dbf44e667
COPY --chmod=644 research_score.py /tests/research_score.py
USER root
ENTRYPOINT []
ENV PATH=/usr/local/bin:/usr/bin:/bin PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 DOT_SAGE=/tmp/dot-sage HOME=/root
RUN printf '%s\n' '#!/bin/sh' 'exec /usr/bin/sage -python "$@"' > /usr/local/bin/python \
    && chmod 755 /usr/local/bin/python \
    && ln -s python /usr/local/bin/python3
COPY . /tests/
RUN chmod +x /tests/test.sh
WORKDIR /tests
CMD ["sleep", "infinity"]
