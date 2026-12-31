FROM python:3.12.13-slim-bookworm@sha256:4766d8b510c428e595d74b9cc5bbb2fae8e26316fffb4adc89908d79aacd58a2
LABEL org.ma-bench.task="E7-factorio"
RUN apt-get -o Acquire::Retries=3 update \
 && apt-get install -y --no-install-recommends bash build-essential cmake ninja-build git procps util-linux \
 && rm -rf /var/lib/apt/lists/*
RUN useradd --uid 20161 --create-home candidate && useradd --uid 20162 --create-home tester \
 && install -d -m 700 -o candidate -g candidate /home/candidate/tmp \
 && install -d -m 700 -o tester -g tester /home/tester/tmp \
 && chmod 700 /home/candidate /home/tester
COPY . /tests/
RUN chown -R root:tester /tests && chmod -R u+rwX,g+rX,o-rwx /tests && chmod 750 /tests
WORKDIR /app
