#!/bin/sh
# Migrates the database before the server starts, then runs the given command.
set -e

# A bind mount of a missing host file creates a folder.
if [ -d /app/.env ]; then
  echo "/app/.env is a folder; create the host .env file before mounting it" >&2
  exit 1
fi

if [ "$1" = "python" ] && [ "$2" = "main.py" ] && [ "$3" = "--serve" ] && [ "${DB_MIGRATE_ON_START:-true}" = "true" ]; then
  alembic upgrade head
fi

exec "$@"
