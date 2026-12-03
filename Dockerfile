# syntax=docker/dockerfile:1
FROM python:3.12-slim

LABEL org.opencontainers.image.title="lametric-bridge" \
      org.opencontainers.image.description="Self-hosted notification bridge for LaMetric Time" \
      org.opencontainers.image.source="https://github.com/mtbnunu/lametric-bridge"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    BRIDGE_CONFIG=/config/config.yaml \
    BRIDGE_PORT=8787 \
    PUID=10001 \
    PGID=10001 \
    TZ=America/Vancouver

WORKDIR /app

# Dependencies first, so code changes don't reinstall them.
# Every dependency ships prebuilt wheels for amd64 and arm64, so no compiler is needed.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY bridge ./bridge
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod 0755 /usr/local/bin/entrypoint.sh \
 && mkdir -p /config

VOLUME /config
EXPOSE 8787

HEALTHCHECK --interval=60s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ['BRIDGE_PORT'], timeout=4)"

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["python", "-m", "bridge.main"]
