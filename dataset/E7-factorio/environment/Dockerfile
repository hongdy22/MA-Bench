FROM python:3.12.13-slim-bookworm@sha256:4766d8b510c428e595d74b9cc5bbb2fae8e26316fffb4adc89908d79aacd58a2
LABEL org.ma-bench.task="E7-factorio"
RUN apt-get -o Acquire::Retries=3 update \
 && apt-get install -y --no-install-recommends bash build-essential cmake ninja-build git procps util-linux tmux \
 && rm -rf /var/lib/apt/lists/*
# Harbor terminal tools are preinstalled; setup must not download at runtime.
RUN apt-get -o Acquire::Retries=3 update \
 && apt-get install -y --no-install-recommends tmux asciinema \
 && rm -rf /var/lib/apt/lists/*
COPY public/ /opt/benchmark/
WORKDIR /app
CMD ["sleep", "infinity"]
