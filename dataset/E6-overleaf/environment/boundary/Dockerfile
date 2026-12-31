FROM python:3.12.13-slim-bookworm@sha256:4766d8b510c428e595d74b9cc5bbb2fae8e26316fffb4adc89908d79aacd58a2
RUN --mount=type=secret,id=pip_config,target=/etc/pip.conf pip install --no-cache-dir aiohttp==3.12.15 playwright==1.55.0 \
 && PLAYWRIGHT_BROWSERS_PATH=/opt/browsers playwright install --with-deps chromium
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/browsers PYTHONDONTWRITEBYTECODE=1
COPY boundary/web_boundary.py /opt/boundary/web_boundary.py
ENTRYPOINT []
CMD ["python3", "-I", "/opt/boundary/web_boundary.py"]
