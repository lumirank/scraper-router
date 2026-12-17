# worker_shell image: the worker plus the Docker CLI and Compose to manage Firecrawl on the host.
# Runs with the host Docker socket mounted; see compose.worker.yml.

FROM docker:27.5.1-cli AS docker-cli

FROM ghcr.io/astral-sh/uv:0.9.5 AS uv

FROM python:3.12-slim

# Docker CLI and the Compose plugin talk to the host daemon through /var/run/docker.sock.
COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=docker-cli /usr/local/libexec/docker/cli-plugins/docker-compose /usr/local/libexec/docker/cli-plugins/docker-compose
COPY --from=uv /uv /usr/local/bin/uv

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH=/app/.venv/bin:$PATH \
    WORKER_RESTART_ON_EXIT=true

WORKDIR /app

# Dependencies first, so code changes reuse this layer.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# The package installs in editable mode; PROJECT_DIR resolves to /app.
COPY src ./src
COPY docker-compose.yml .env.example docker-entrypoint.sh ./
RUN uv sync --frozen --no-dev && chmod +x docker-entrypoint.sh

ENTRYPOINT ["/app/docker-entrypoint.sh"]
CMD ["worker-shell", "run"]
