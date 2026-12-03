FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    BRIDGE_CONFIG=/config/config.yaml \
    BRIDGE_PORT=8787

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bridge ./bridge

RUN useradd --system --uid 10001 bridge \
 && mkdir -p /config && chown bridge:bridge /config
USER bridge
VOLUME /config

EXPOSE 8787
HEALTHCHECK --interval=60s --timeout=5s --start-period=20s \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ['BRIDGE_PORT'], timeout=4)"

CMD ["python", "-m", "bridge.main"]
