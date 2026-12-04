FROM python:3.12-slim

ARG PIP_INDEX_URL=

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv/salespilot

COPY pyproject.toml ./
COPY app ./app
COPY entrypoint.sh ./entrypoint.sh

RUN if [ -n "$PIP_INDEX_URL" ]; then \
      pip install --upgrade pip -i "$PIP_INDEX_URL" \
      && pip install ".[rag,enterprise]" -i "$PIP_INDEX_URL"; \
    else \
      pip install --upgrade pip \
      && pip install ".[rag,enterprise]"; \
    fi \
    && sed -i 's/\r$//' /srv/salespilot/entrypoint.sh \
    && chmod +x /srv/salespilot/entrypoint.sh

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)" || exit 1

ENTRYPOINT ["/srv/salespilot/entrypoint.sh"]
