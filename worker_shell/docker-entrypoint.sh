#!/bin/sh
# Starts Firecrawl on the host Docker, then runs the given command.
set -e

# A bind mount of a missing host file creates a folder.
if [ -d /app/.env ]; then
  echo "/app/.env is a folder; create the host .env file before mounting it" >&2
  exit 1
fi

# No mounted .env: start from .env.example; env vars override its values.
if [ ! -f /app/.env ]; then
  cp /app/.env.example /app/.env
  chmod 600 /app/.env
fi

if [ "$1" = "worker-shell" ] && [ "$2" = "run" ] && [ "${FIRECRAWL_AUTOSTART:-true}" = "true" ]; then
  # A failed start leaves the worker running; its status checks report Firecrawl down.
  docker compose --project-directory /app up -d || echo "docker compose up failed" >&2
fi

exec "$@"
