#!/usr/bin/env bash
# Deploys the scraper_manager folder as it is on disk, committed or not, to the server over ssh.
# Ships every file git does not ignore, so .env, .venv, and data/ stay local.
# Cancels before any upload when the server .env lacks a key in REQUIRED_ENV_KEYS.
# Usage: DEPLOY_HOST=root@host deployment/deploy.sh; DEPLOY_DIR overrides the folder.
set -euo pipefail

DEPLOY_HOST="${DEPLOY_HOST:?set DEPLOY_HOST, e.g. root@scraper.example.com}"
DEPLOY_DIR="${DEPLOY_DIR:-/opt/scraper_manager}"
SERVICE_NAME="scraper_manager"
REMOTE_ARCHIVE="/tmp/scraper_manager_deploy.tar"

PART_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

step() { printf '\n==> %s\n' "$*"; }

# Tracked and untracked files, minus .gitignore matches and deleted files.
list_files() {
    git -C "$PART_DIR" ls-files -z --cached --others --exclude-standard . \
        | while IFS= read -r -d '' f; do
            if [ -e "$PART_DIR/$f" ]; then printf '%s\0' "$f"; fi
        done
}

# Keys the server .env must set; every other key has a default that works there.
REQUIRED_ENV_KEYS=(PUBLIC_URL)

# Prints the server .env; exits 3 when it is missing, other codes on ssh errors.
read_remote_env() {
    ssh "$DEPLOY_HOST" "if [ -f '$DEPLOY_DIR/.env' ]; then cat '$DEPLOY_DIR/.env'; else exit 3; fi"
}

# Prints the value of key $1 in env text $2; the last line for a key wins.
env_value() {
    local line value=""
    while IFS= read -r line || [ -n "$line" ]; do
        line="${line%$'\r'}"
        case "$line" in '' | '#'*) continue ;; esac
        if [[ "$line" =~ ^[[:space:]]*export[[:space:]]+(.*)$ ]]; then
            line="${BASH_REMATCH[1]}"
        fi
        [ "${line%%=*}" = "$1" ] || continue
        value="${line#*=}"
        # Strip 1 pair of surrounding quotes.
        if [[ "$value" =~ ^\"(.*)\"$ ]] || [[ "$value" =~ ^\'(.*)\'$ ]]; then
            value="${BASH_REMATCH[1]}"
        fi
    done <<< "$2"
    printf '%s' "$value"
}

# Reads and checks the server .env before anything on the server changes.
step "Checking $DEPLOY_HOST:$DEPLOY_DIR/.env"
status=0
REMOTE_ENV="$(read_remote_env)" || status=$?
if [ "$status" -eq 3 ]; then
    echo "No .env in $DEPLOY_DIR on $DEPLOY_HOST. Create it from .env.example, then deploy again." >&2
    exit 1
elif [ "$status" -ne 0 ]; then
    echo "Could not read $DEPLOY_DIR/.env on $DEPLOY_HOST: ssh exited $status. Deploy cancelled." >&2
    exit 1
fi
missing=()
for key in "${REQUIRED_ENV_KEYS[@]}"; do
    if [ -z "$(env_value "$key" "$REMOTE_ENV")" ]; then
        missing+=("$key")
    fi
done
if [ "${#missing[@]}" -gt 0 ]; then
    echo "Not set in $DEPLOY_DIR/.env on $DEPLOY_HOST: ${missing[*]}. Deploy cancelled." >&2
    exit 1
fi
PUBLIC_URL="$(env_value PUBLIC_URL "$REMOTE_ENV")"
if [[ ! "$PUBLIC_URL" =~ ^https?:// ]]; then
    echo "PUBLIC_URL in $DEPLOY_DIR/.env must start with http:// or https://, not '$PUBLIC_URL'. Deploy cancelled." >&2
    exit 1
fi
echo "Required keys set: ${REQUIRED_ENV_KEYS[*]}; PUBLIC_URL=$PUBLIC_URL"

# Goes on only when the user types yes, then Enter.
read -r -p "Deploy $PART_DIR to $DEPLOY_HOST:$DEPLOY_DIR? Type yes to continue: " reply
if [ "$reply" != yes ]; then
    echo "Nothing deployed."
    exit 1
fi

step "Uploading $PART_DIR to $DEPLOY_HOST"
list_files | tar -C "$PART_DIR" --null -T - -cf - \
    | ssh "$DEPLOY_HOST" "cat > $REMOTE_ARCHIVE"

step "Installing on $DEPLOY_HOST:$DEPLOY_DIR"
ssh "$DEPLOY_HOST" bash -s -- "$DEPLOY_DIR" "$SERVICE_NAME" "$REMOTE_ARCHIVE" <<'REMOTE'
set -euo pipefail
DEPLOY_DIR="$1"
SERVICE_NAME="$2"
ARCHIVE="$3"
UNIT_PATH="/etc/systemd/system/${SERVICE_NAME}.service"

step() { printf '\n==> %s\n' "$*"; }

step "Replacing source files; keeping .env, .venv, data"
mkdir -p "$DEPLOY_DIR"
find "$DEPLOY_DIR" -mindepth 1 -maxdepth 1 \
    ! -name .env ! -name .venv ! -name data -exec rm -rf {} +
tar -xf "$ARCHIVE" -C "$DEPLOY_DIR"
rm -f "$ARCHIVE"
cd "$DEPLOY_DIR"

step "Installing requirements into .venv"
# Debian and Ubuntu ship venv without ensurepip; install python3.X-venv when missing.
if ! python3 -c "import ensurepip" 2>/dev/null; then
    PY_VERSION="$(python3 -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')"
    echo "Installing python${PY_VERSION}-venv"
    apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "python${PY_VERSION}-venv"
fi
# A failed venv run leaves .venv without pip; recreate it.
if [ ! -x .venv/bin/pip ]; then
    rm -rf .venv
    python3 -m venv .venv
fi
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet -r requirements.txt

step "Installing systemd service $UNIT_PATH"
sed "s#/opt/scraper_manager#${DEPLOY_DIR}#g" deployment/scraper_manager.service > "$UNIT_PATH"
systemctl daemon-reload
systemctl enable "$SERVICE_NAME"

# Stops the old process and starts the new one; starts it when it is not running.
step "Restarting $SERVICE_NAME"
systemctl restart "$SERVICE_NAME"

step "Service status"
sleep 3
systemctl --no-pager --lines=20 status "$SERVICE_NAME"
REMOTE

step "Deployed to $DEPLOY_HOST"
