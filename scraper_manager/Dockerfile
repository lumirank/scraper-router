# scraper_manager image: the job API, worker websocket, and dashboard.
# Postgres runs in its own container; see compose.server.yml and docker-compose.example.yml.

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    SERVER_HOST=0.0.0.0 \
    SERVER_PORT=8060

WORKDIR /app

# Dependencies first, so code changes reuse this layer.
COPY requirements.txt ./
RUN pip install -r requirements.txt

# .dockerignore keeps secrets, local state, tests, and docs out.
COPY . .
RUN chmod +x docker-entrypoint.sh

EXPOSE 8060

# GET /health answers 200 when Postgres answers.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"SERVER_PORT\", \"8060\")}/health', timeout=4)"

ENTRYPOINT ["/app/docker-entrypoint.sh"]
CMD ["python", "main.py", "--serve"]
