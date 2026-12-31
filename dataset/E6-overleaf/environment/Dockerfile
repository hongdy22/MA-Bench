FROM python:3.12.13-slim-bookworm@sha256:4766d8b510c428e595d74b9cc5bbb2fae8e26316fffb4adc89908d79aacd58a2
RUN apt-get -o Acquire::https::Timeout=30 -o Acquire::Retries=3 update \
 && apt-get install -y --no-install-recommends bash git curl ca-certificates build-essential nodejs npm procps util-linux texlive-latex-base texlive-latex-recommended latexmk poppler-utils \
 && rm -rf /var/lib/apt/lists/*
RUN --mount=type=secret,id=pip_config,target=/etc/pip.conf pip install --no-cache-dir requests==2.32.5 flask==3.1.2 playwright==1.55.0 websocket-client==1.8.0 pypdf==5.9.0 \
 && PLAYWRIGHT_BROWSERS_PATH=/opt/browsers playwright install --with-deps chromium
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/browsers
# Harbor terminal tools are preinstalled; setup must not download at runtime.
RUN apt-get -o Acquire::Retries=3 update \
 && apt-get install -y --no-install-recommends tmux asciinema \
 && rm -rf /var/lib/apt/lists/*
COPY public/ /opt/benchmark/
WORKDIR /app
ENV REFERENCE_URL=http://reference
CMD ["sleep", "infinity"]
