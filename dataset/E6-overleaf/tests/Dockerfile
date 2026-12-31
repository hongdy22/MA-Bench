FROM python:3.12.13-slim-bookworm@sha256:4766d8b510c428e595d74b9cc5bbb2fae8e26316fffb4adc89908d79aacd58a2
RUN apt-get -o Acquire::https::Timeout=30 -o Acquire::Retries=3 update \
 && apt-get install -y --no-install-recommends bash git curl ca-certificates build-essential nodejs npm procps util-linux texlive-latex-base texlive-latex-recommended latexmk poppler-utils \
 && rm -rf /var/lib/apt/lists/*
RUN --mount=type=secret,id=pip_config,target=/etc/pip.conf pip install --no-cache-dir requests==2.32.5 flask==3.1.2 playwright==1.55.0 websocket-client==1.8.0 pypdf==5.9.0 \
 && PLAYWRIGHT_BROWSERS_PATH=/opt/browsers playwright install --with-deps chromium
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/browsers
RUN useradd --uid 1001 --create-home candidate \
 && useradd --uid 1002 --create-home tester \
 && useradd --uid 1003 --create-home browser \
 && install -d -m 700 -o tester -g tester /home/tester/tmp \
 && install -d -m 700 -o browser -g browser /home/browser/tmp \
 && chmod 700 /home/candidate /home/tester /home/browser
COPY archive.py /tests/archive.py
COPY forbidden_material.json /tests/forbidden_material.json
COPY audit.py /tests/audit.py
COPY advanced_cases.py base.py browser_cases.py expanded_cases.py isolation.py matrix_cases.py suite.py verify.py advanced_cases.json cases.json fixture.json /tests/
COPY browser_cases.py /opt/browser-private/browser_cases.py
RUN chown -R root:tester /tests && chmod -R g+rX,o-rwx /tests \
 && chmod 750 /tests && chown -R root:browser /opt/browser-private \
 && chmod 750 /opt/browser-private && chmod 640 /opt/browser-private/browser_cases.py
COPY test.sh /tests/test.sh
WORKDIR /app
