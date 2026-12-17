#!/usr/bin/env bash
# Installs worker_shell: deps, settings, Firecrawl, systemd service, and the worker-shell command.
# Usage: ./install.sh [--no-service] [api_key=KEY] [server_address=https://host:port] [key=value ...]
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
SERVICE_NAME="worker-shell"
UNIT_PATH="/etc/systemd/system/${SERVICE_NAME}.service"
COMMAND_PATH="/usr/local/bin/worker-shell"
VENV_CLI="${PROJECT_DIR}/.venv/bin/worker-shell"
FIRECRAWL_WAIT_SECONDS=180
# User the service runs as: the caller, root included.
RUN_USER="$(id -un)"
# Root runs system commands directly; other users go through sudo.
if [ "$EUID" -eq 0 ]; then SUDO=(); else SUDO=(sudo); fi

step() { printf '\n==> %s\n' "$*"; }
fail() { printf 'error: %s\n' "$*" >&2; exit 1; }

# Reads 1 key from .env; prints an empty string when missing.
env_get() {
  [ -f "${PROJECT_DIR}/.env" ] || return 0
  grep -E "^$1=" "${PROJECT_DIR}/.env" | tail -n 1 | cut -d= -f2- | sed -e "s/^[\"']//" -e "s/[\"']$//"
}

USE_SERVICE=1
SETTINGS=()
for arg in "$@"; do
  case "$arg" in
    --no-service) USE_SERVICE=0 ;;
    -h|--help) sed -n '2,3p' "$0" | sed 's/^# //'; exit 0 ;;
    *) SETTINGS+=("$arg") ;;
  esac
done

cd "$PROJECT_DIR"

step "Checking requirements"
[ "$(uname -s)" = "Linux" ] || fail "Linux only"
command -v docker >/dev/null || fail "Docker not found; install it: https://docs.docker.com/engine/install/"
docker compose version >/dev/null 2>&1 || fail "Docker Compose v2 not found; install docker-compose-plugin"
docker info >/dev/null 2>&1 || fail "cannot reach Docker as $RUN_USER; run: sudo usermod -aG docker $RUN_USER, then log in again"
if [ "$USE_SERVICE" -eq 1 ]; then
  [ -d /run/systemd/system ] || fail "systemd not found; rerun with --no-service"
  [ "$EUID" -eq 0 ] || command -v sudo >/dev/null || fail "sudo not found; run as root instead"
fi
echo "ok"

step "Installing Python deps"
if ! command -v uv >/dev/null; then
  echo "installing uv"
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi
uv sync
[ -x "$VENV_CLI" ] || fail "$VENV_CLI missing after uv sync"

step "Writing settings to .env"
if [ ! -f .env ]; then
  cp .env.example .env
  chmod 600 .env
  echo "created .env"
fi
if [ "${#SETTINGS[@]}" -gt 0 ]; then
  "$VENV_CLI" set "${SETTINGS[@]}"
fi
server="$(env_get SERVER_WS_URL)"
if [ -z "$server" ] || [[ "$server" == *example.com* ]]; then
  server=""
  while [ -z "$server" ]; do read -r -p "server address (https://host:port): " server; done
  "$VENV_CLI" set "server_address=$server"
fi
if [ -z "$(env_get WORKER_API_KEY)" ]; then
  api_key=""
  while [ -z "$api_key" ]; do read -r -s -p "worker API key: " api_key; echo; done
  "$VENV_CLI" set "api_key=$api_key"
fi

step "Starting Firecrawl"
docker compose pull
docker compose up -d
firecrawl_url="$(env_get FIRECRAWL_URL)"
firecrawl_url="${firecrawl_url:-http://localhost:3002}"
echo "waiting for Firecrawl at $firecrawl_url"
up=0
for _ in $(seq 1 "$FIRECRAWL_WAIT_SECONDS"); do
  if curl -s -o /dev/null "$firecrawl_url"; then up=1; break; fi
  sleep 1
done
if [ "$up" -eq 1 ]; then
  echo "Firecrawl is up"
else
  echo "Firecrawl did not answer in ${FIRECRAWL_WAIT_SECONDS}s; check: worker-shell logs --firecrawl"
fi

if [ "$USE_SERVICE" -eq 0 ]; then
  step "Done"
  echo "Service skipped. Run the worker with: $VENV_CLI run"
  exit 0
fi

step "Creating systemd service $UNIT_PATH"
"${SUDO[@]}" tee "$UNIT_PATH" >/dev/null <<EOF
[Unit]
Description=worker_shell: self-hosted Firecrawl worker for scraper_manager
After=network-online.target docker.service
Wants=network-online.target
Requires=docker.service

[Service]
Type=simple
User=${RUN_USER}
WorkingDirectory=${PROJECT_DIR}
Environment=PYTHONUNBUFFERED=1
# Starts Firecrawl, then the worker.
ExecStartPre=$(command -v docker) compose up -d
ExecStart=${VENV_CLI} run
Restart=always
RestartSec=5
TimeoutStartSec=900

[Install]
WantedBy=multi-user.target
EOF
"${SUDO[@]}" systemctl daemon-reload
"${SUDO[@]}" systemctl enable "$SERVICE_NAME"
"${SUDO[@]}" systemctl restart "$SERVICE_NAME"

step "Creating command $COMMAND_PATH"
"${SUDO[@]}" tee "$COMMAND_PATH" >/dev/null <<EOF
#!/usr/bin/env bash
# Created by worker_shell/install.sh; runs the worker_shell CLI from ${PROJECT_DIR}.
exec "${VENV_CLI}" "\$@"
EOF
"${SUDO[@]}" chmod 755 "$COMMAND_PATH"

step "Done; the worker starts on boot"
sleep 2
"$COMMAND_PATH" status
