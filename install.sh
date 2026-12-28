#!/usr/bin/env bash
# Installs, updates, or removes the scraper_manager server or a worker_shell worker, with Docker or systemd.
# Usage: ./install.sh [install|update|remove] [options]; ./install.sh --help lists the options.
# Env overrides: REPO_URL, REPO_REF, RAW_URL.
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/lumirank/scraper-router.git}"
REPO_REF="${REPO_REF:-main}"
# Set after the options, so --ref applies to it
RAW_URL="${RAW_URL:-}"

# Answers from options; empty means ask, or take the default with --yes.
ASSUME_YES=0
# install, update, or remove
ACTION=""
OPT_PART=""
OPT_MODE=""
OPT_DIR=""
OPT_VERSION=""
OPT_REF=""
OPT_ALL=0
OPT_NO_BACKUP=0
OPT_DELETE_DATA=0
OPT_HTTPS=""
OPT_PORT=""
OPT_HOST=""
OPT_ADMIN_USER=""
OPT_NO_ADMIN=0
OPT_SERVER=""
OPT_WORKER_NAME=""
OPT_PROVIDERS=""
# Secrets can come from env vars, which stay out of the process list.
OPT_DB_PASSWORD="${SCRAPER_DB_PASSWORD:-}"
OPT_ADMIN_PASSWORD="${SCRAPER_ADMIN_PASSWORD:-}"
OPT_API_KEY="${SCRAPER_WORKER_API_KEY:-}"

# Defaults the prompts offer
CLONE_DIR_DEFAULT="/opt/scraper-router"
MANAGER_DOCKER_DIR_DEFAULT="/opt/scraper-manager"
WORKER_DOCKER_DIR_DEFAULT="/opt/worker-shell"

MANAGER_IMAGE="ghcr.io/lumirank/scraper-manager"
WORKER_IMAGE="ghcr.io/lumirank/worker-shell"
MANAGER_SERVICE="scraper_manager"
WORKER_SERVICE="worker-shell"
# Providers of a new worker when the user names none.
WORKER_PROVIDERS_DEFAULT="firecrawl,crawl4ai"
WORKER_COMMAND="/usr/local/bin/worker-shell"
# Container names in the 2 docker-compose.example.yml files
MANAGER_CONTAINER="scraper_manager_server"
WORKER_CONTAINER="worker-shell"
# Compose project of the provider containers a worker starts
PROVIDERS_PROJECT="worker_shell"
SYSTEMD_DIR="${SYSTEMD_DIR:-/etc/systemd/system}"
# Seconds to wait for the server health or each provider API
WAIT_SECONDS=180
UPDATE_COMMAND="curl -fsSL https://raw.githubusercontent.com/lumirank/scraper-router/main/install.sh | bash -s -- update"

# Folder of this script in a clone; empty under curl | bash, so files come from RAW_URL.
SCRIPT_DIR=""
if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then
  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fi
RUN_USER="$(id -un)"
RUN_GROUP="$(id -gn)"

# Output ---------------------------------------------------------------------

# A section title, a detail line, a dim hint, a passed check, a warning, an error.
step() { printf '\n%s%s%s\n' "$BOLD" "$*" "$RESET"; }
info() { printf '  %s\n' "$*"; }
hint() { printf '  %s%s%s\n' "$DIM" "$*" "$RESET" >&2; }
# Help for the next question; --yes asks nothing, so it prints nothing.
tip() { [ "$ASSUME_YES" -eq 1 ] || hint "$@"; }
success() { printf '  %sOK%s %s\n' "$GREEN" "$RESET" "$*"; }
warn() { printf '  %sWarning:%s %s\n' "$YELLOW" "$RESET" "$*" >&2; }
fail() { printf '\n%sError:%s %s\n' "$RED" "$RESET" "$*" >&2; exit 1; }

# Options --------------------------------------------------------------------

usage() {
  cat <<'EOF'
Scraper Router Installer

Usage:
  ./install.sh [install | update | remove] [options]
  curl -fsSL https://raw.githubusercontent.com/lumirank/scraper-router/main/install.sh | bash -s -- [options]

With no options, the installer asks every question.
Each option answers its question. --yes answers the rest with defaults and never prompts.

Actions:
  install                  Install a manager or a worker; the default with --manager, --worker, or --yes
  update                   Update what is installed on this machine; keeps settings and data
  remove                   Remove what is installed on this machine; keeps settings and data

What and how; for update and remove, these pick 1 of several installations:
  --manager                The manager server
  --worker                 A worker
  --docker                 Run the prebuilt image with Docker Compose
  --native                 Install directly on this machine as a background service
  -y, --yes                Do not prompt; use defaults for options not given

Common:
  --dir PATH               Install folder
  --version TAG            Image version for Docker installs, such as latest or 0.1.0
  --ref REF                Git branch or tag for native installs (default: main)

Update and remove:
  --all                    Take every installation found
  --no-backup              Update: skip the database backup
  --delete-data            Remove: also delete the database and .env

Manager:
  --https, --no-https      Serve the dashboard over HTTPS (default: no)
  --port PORT              Server port (default: 8060)
  --host ADDRESS           Listen address for native installs (default: 127.0.0.1)
  --db-password VALUE      Database password for Docker installs (default: generated)
  --admin-user NAME        Dashboard admin username (default: admin)
  --admin-password VALUE   Dashboard admin password; creates the account without a prompt
  --no-admin               Skip the admin account

Worker:
  --server URL             Manager address, such as https://scraper.example.com
  --api-key KEY            Worker API key from the manager dashboard
  --worker-name NAME       Name shown on the manager dashboard (default: hostname)
  --providers LIST         Providers to run: firecrawl, crawl4ai, or both (default: both)

  -h, --help               Show this help

Options are visible to other users in the process list. Pass secrets as env vars instead:
  SCRAPER_DB_PASSWORD, SCRAPER_ADMIN_PASSWORD, SCRAPER_WORKER_API_KEY

Examples:
  ./install.sh update
  ./install.sh remove --worker
  ./install.sh --manager --docker --yes --port 8060
  SCRAPER_ADMIN_PASSWORD='a-strong-password' ./install.sh --manager --native --yes --https
  curl -fsSL https://raw.githubusercontent.com/lumirank/scraper-router/main/install.sh \
    | SCRAPER_WORKER_API_KEY=sf_xxx bash -s -- --worker --docker --yes --server https://scraper.example.com
EOF
}

# Reads the options into the OPT_ variables; checks their values.
parse_args() {
  local args=("$@") i=0 arg value inline
  while [ "$i" -lt "${#args[@]}" ]; do
    arg="${args[$i]}"
    value=""
    inline=0
    if [[ "$arg" == --*=* ]]; then
      value="${arg#*=}"
      arg="${arg%%=*}"
      inline=1
    fi
    case "$arg" in
      install | update | remove)
        [ -z "$ACTION" ] || fail "Choose 1 action: install, update, or remove."
        ACTION="$arg"
        ;;
      uninstall) ACTION=remove ;;
      --all) OPT_ALL=1 ;;
      --no-backup) OPT_NO_BACKUP=1 ;;
      --delete-data) OPT_DELETE_DATA=1 ;;
      --manager) OPT_PART=1 ;;
      --worker) OPT_PART=2 ;;
      --docker) OPT_MODE=1 ;;
      --native) OPT_MODE=2 ;;
      -y | --yes) ASSUME_YES=1 ;;
      --https) OPT_HTTPS=y ;;
      --no-https) OPT_HTTPS=n ;;
      --no-admin) OPT_NO_ADMIN=1 ;;
      -h | --help)
        usage
        exit 0
        ;;
      --dir | --version | --ref | --port | --host | --db-password | --admin-user | \
        --admin-password | --server | --api-key | --worker-name | --providers)
        if [ "$inline" -eq 0 ]; then
          i=$((i + 1))
          [ "$i" -lt "${#args[@]}" ] || fail "Option $arg needs a value. Run with --help to see every option."
          value="${args[$i]}"
        fi
        [ -n "$value" ] || fail "Option $arg needs a value. Run with --help to see every option."
        case "$arg" in
          --dir) OPT_DIR="$value" ;;
          --version) OPT_VERSION="$value" ;;
          --ref) REPO_REF="$value" OPT_REF="$value" ;;
          --port) OPT_PORT="$value" ;;
          --host) OPT_HOST="$value" ;;
          --db-password) OPT_DB_PASSWORD="$value" ;;
          --admin-user) OPT_ADMIN_USER="$value" ;;
          --admin-password) OPT_ADMIN_PASSWORD="$value" ;;
          --server) OPT_SERVER="$value" ;;
          --api-key) OPT_API_KEY="$value" ;;
          --worker-name) OPT_WORKER_NAME="$value" ;;
          --providers) OPT_PROVIDERS="$value" ;;
        esac
        ;;
      *) fail "Unknown option: $arg. Run with --help to see every option." ;;
    esac
    i=$((i + 1))
  done

  if [ -n "$OPT_PORT" ] && ! valid_port "$OPT_PORT"; then
    fail "--port must be a number from 1 to 65535."
  fi
  if [ -n "$OPT_SERVER" ] && ! to_ws_url "$OPT_SERVER" >/dev/null; then
    fail "--server is not a valid address. Use https://host, https://host:port, or a wss:// URL."
  fi
  if [ -n "$OPT_ADMIN_PASSWORD" ]; then
    [ "${#OPT_ADMIN_PASSWORD}" -ge 8 ] || fail "The admin password must have at least 8 characters."
    [ "$(printf '%s' "$OPT_ADMIN_PASSWORD" | wc -c)" -le 72 ] || fail "The admin password must be at most 72 bytes."
  fi
  RAW_URL="${RAW_URL:-https://raw.githubusercontent.com/lumirank/scraper-router/${REPO_REF}}"
}

valid_port() {
  [[ "$1" =~ ^[0-9]+$ ]] && [ "$1" -ge 1 ] && [ "$1" -le 65535 ]
}

# Prompts read from the terminal, so they work under curl | bash ------------

# Colors and arrow-key menus need a terminal with ANSI escapes; NO_COLOR or TERM=dumb turns them off.
if [ -t 2 ] && [ "${TERM:-dumb}" != dumb ] && [ -z "${NO_COLOR:-}" ]; then
  ARROWS=1
  BOLD=$'\033[1m' DIM=$'\033[2m' CYAN=$'\033[36m' GREEN=$'\033[32m'
  YELLOW=$'\033[33m' RED=$'\033[31m' RESET=$'\033[0m'
else
  ARROWS=0
  BOLD="" DIM="" CYAN="" GREEN="" YELLOW="" RED="" RESET=""
fi

open_tty() {
  if ! { exec 3</dev/tty; } 2>/dev/null; then
    fail "No terminal found. Run the installer from a terminal, or pass --yes with options. Run with --help for details."
  fi
}

show_cursor() { [ "$ARROWS" -eq 1 ] && printf '\033[?25h' >&2; return 0; }
hide_cursor() { [ "$ARROWS" -eq 1 ] && printf '\033[?25l' >&2; return 0; }

# Prints "? question" in the prompt style, with no newline.
question_line() {
  printf '%s?%s %s%s%s' "$GREEN" "$RESET" "$BOLD" "$1" "$RESET" >&2
}

# Reads 1 key into VAR: up, down, left, right, enter, tab, esc, or the character.
read_key() {
  local pressed rest=""
  IFS= read -rsn1 -u 3 pressed || fail "Input closed. Installation cancelled."
  if [ "$pressed" = $'\033' ]; then
    IFS= read -rsn2 -t 0.05 -u 3 rest || true
    case "$rest" in
      '[A' | OA) pressed=up ;;
      '[B' | OB) pressed=down ;;
      '[C' | OC) pressed=right ;;
      '[D' | OD) pressed=left ;;
      *) pressed=esc ;;
    esac
  elif [ -z "$pressed" ]; then
    pressed=enter
  elif [ "$pressed" = $'\t' ]; then
    pressed=tab
  fi
  printf -v "$1" '%s' "$pressed"
}

# Prints "? question answer" for an answer that came from an option or --yes.
answered() {
  question_line "$1"
  printf ' %s%s%s\n' "$CYAN" "$2" "$RESET" >&2
}

# ask VAR "question" [default] [preset] [--option] [mask]: Enter takes the default.
# A preset or --yes skips the prompt; with mask, the printed answer hides its value.
ask() {
  local var="$1" question="$2" default="${3:-}" preset="${4:-}" mask="${6:-}" answer hint="" shown
  if [ -n "$preset" ] || [ "$ASSUME_YES" -eq 1 ]; then
    answer="${preset:-$default}"
    shown="$answer"
    [ -n "$mask" ] && [ -n "$answer" ] && shown="********"
    [ -z "$answer" ] && shown="(none)"
    answered "$question" "$shown"
    printf -v "$var" '%s' "$answer"
    return 0
  fi
  [ -n "$default" ] && hint=" ${DIM}($default)${RESET}"
  question_line "$question"
  if [ -n "$mask" ]; then
    [ -n "$default" ] && hint=" ${DIM}(Enter keeps the current value)${RESET}"
    read -r -s -u 3 -p "$hint " answer || fail "Input closed. Installation cancelled."
    shown="(none)"
    [ -n "${answer:-$default}" ] && shown="********"
    printf '%s%s%s\n' "$CYAN" "$shown" "$RESET" >&2
  else
    read -r -u 3 -p "$hint ${CYAN}" answer || fail "Input closed. Installation cancelled."
    printf '%s' "$RESET" >&2
  fi
  printf -v "$var" '%s' "${answer:-$default}"
}

# ask_required VAR "question" [default] [preset] [--option]: repeats until the answer is not empty.
ask_required() {
  local var="$1" option="${5:-}"
  while true; do
    ask "$@"
    [ -n "${!var}" ] && return 0
    [ "$ASSUME_YES" -eq 1 ] && fail "$2 is required. Pass it with $option."
    hint "This field is required."
  done
}

# ask_secret VAR "question" [current] [preset] [--option]: hidden input; Enter keeps the current value.
ask_secret() {
  local var="$1" question="$2" current="${3:-}" preset="${4:-}" option="${5:-}" answer hint=""
  if [ -n "$preset" ] || [ "$ASSUME_YES" -eq 1 ]; then
    answer="${preset:-$current}"
    [ -n "$answer" ] || fail "$question is required. Pass it with $option."
    answered "$question" "********"
    printf -v "$var" '%s' "$answer"
    return 0
  fi
  [ -n "$current" ] && hint=" ${DIM}(Enter keeps the current one)${RESET}"
  while true; do
    question_line "$question"
    read -r -s -u 3 -p "$hint " answer || fail "Input closed. Installation cancelled."
    answer="${answer:-$current}"
    if [ -n "$answer" ]; then
      printf '%s%s%s\n' "$CYAN" "********" "$RESET" >&2
      printf -v "$var" '%s' "$answer"
      return 0
    fi
    echo >&2
    hint "This field is required."
  done
}

# confirm "question" y|n [preset y|n]: returns 0 for yes; left and right arrows toggle, Enter accepts.
confirm() {
  local question="$1" default="$2" preset="${3:-}" yes=0 key answer
  if [ -n "$preset" ] || [ "$ASSUME_YES" -eq 1 ]; then
    answer=No
    [ "${preset:-$default}" = y ] && answer=Yes
    answered "$question" "$answer"
    [ "$answer" = Yes ]
    return
  fi
  [ "$default" = y ] && yes=1
  if [ "$ARROWS" -eq 0 ]; then
    local hint="y/N"
    [ "$yes" -eq 1 ] && hint="Y/n"
    while true; do
      read -r -u 3 -p "$question [$hint]: " answer || fail "Input closed. Installation cancelled."
      case "${answer,,}" in
        "") [ "$yes" -eq 1 ]; return ;;
        y | yes) return 0 ;;
        n | no) return 1 ;;
      esac
    done
  fi
  hide_cursor
  while true; do
    printf '\r\033[2K' >&2
    question_line "$question"
    if [ "$yes" -eq 1 ]; then
      printf ' %s%sYes%s %s/ No%s' "$CYAN" "$BOLD" "$RESET" "$DIM" "$RESET" >&2
    else
      printf ' %sYes /%s %s%sNo%s' "$DIM" "$RESET" "$CYAN" "$BOLD" "$RESET" >&2
    fi
    read_key key
    case "$key" in
      left | right | up | down | tab | h | l) yes=$((1 - yes)) ;;
      y | Y) yes=1 && break ;;
      n | N) yes=0 && break ;;
      enter) break ;;
    esac
  done
  answer=No
  [ "$yes" -eq 1 ] && answer=Yes
  printf '\r\033[2K' >&2
  question_line "$question"
  printf ' %s%s%s\n' "$CYAN" "$answer" "$RESET" >&2
  show_cursor
  [ "$yes" -eq 1 ]
}

# choose VAR "question" preset "--options" "name: description" ...: sets VAR to the chosen number.
# Up and down arrows move, Enter selects; a digit selects that option; a preset skips the menu.
choose() {
  local var="$1" question="$2" preset="$3" flags="$4" key i selected=0 name desc
  shift 4
  local options=("$@")
  local count="${#options[@]}"
  if [ -n "$preset" ]; then
    echo >&2
    answered "$question" "${options[$((preset - 1))]%%: *}"
    printf -v "$var" '%s' "$preset"
    return 0
  fi
  [ "$ASSUME_YES" -eq 1 ] && fail "With --yes, choose $flags."
  echo >&2
  if [ "$ARROWS" -eq 0 ]; then
    printf '%s\n' "$question" >&2
    for i in "${!options[@]}"; do printf '  %d) %s\n' "$((i + 1))" "${options[$i]}" >&2; done
    while true; do
      read -r -u 3 -p "Enter a number (1-$count): " key || fail "Input closed. Installation cancelled."
      if [[ "$key" =~ ^[0-9]+$ ]] && [ "$key" -ge 1 ] && [ "$key" -le "$count" ]; then
        printf -v "$var" '%s' "$key"
        return 0
      fi
    done
  fi
  question_line "$question"
  printf ' %s(use arrow keys, Enter to select)%s\n' "$DIM" "$RESET" >&2
  hide_cursor
  while true; do
    for i in "${!options[@]}"; do
      name="${options[$i]%%: *}"
      desc="${options[$i]#*: }"
      if [ "$i" -eq "$selected" ]; then
        printf '\033[2K  %s> %s%s%s  %s\n' "$CYAN" "$BOLD" "$name" "$RESET" "$desc" >&2
      else
        printf '\033[2K    %s  %s%s%s\n' "$name" "$DIM" "$desc" "$RESET" >&2
      fi
    done
    read_key key
    case "$key" in
      up | k | left) selected=$(((selected - 1 + count) % count)) ;;
      down | j | right | tab) selected=$(((selected + 1) % count)) ;;
      enter) break ;;
      [1-9])
        if [ "$key" -le "$count" ]; then
          selected=$((key - 1))
          break
        fi
        ;;
    esac
    printf '\033[%dA' "$count" >&2
  done
  # Collapses the list into the answer line.
  printf '\033[%dA\033[J' "$((count + 1))" >&2
  question_line "$question"
  printf ' %s%s%s\n' "$CYAN" "${options[$selected]%%: *}" "$RESET" >&2
  show_cursor
  printf -v "$var" '%s' "$((selected + 1))"
}

# Helpers --------------------------------------------------------------------

# Runs a command as root: directly for root, else through sudo.
as_root() {
  if [ "$EUID" -eq 0 ]; then
    "$@"
  else
    command -v sudo >/dev/null || fail "This step needs root access, and sudo is not installed. Run the installer as root."
    sudo "$@"
  fi
}

# Creates a folder owned by the caller; uses sudo for folders like /opt.
prepare_dir() {
  local dir="$1"
  if [ -d "$dir" ] && [ -w "$dir" ]; then return 0; fi
  if ! mkdir -p "$dir" 2>/dev/null; then
    as_root mkdir -p "$dir"
  fi
  if [ ! -w "$dir" ]; then
    as_root chown "$RUN_USER:$RUN_GROUP" "$dir"
  fi
}

# Prints KEY's value from an env file; empty when the file or key is missing.
env_get() {
  [ -f "$1" ] || return 0
  awk -v key="$2" 'index($0, key "=") == 1 { value = substr($0, length(key) + 2) } END { print value }' "$1"
}

# Sets KEY=value in an env file: replaces the key's line, or appends it.
env_set() {
  local file="$1" tmp
  tmp="$(mktemp)"
  KEY="$2" VALUE="$3" awk '
    BEGIN { key = ENVIRON["KEY"]; value = ENVIRON["VALUE"] }
    index($0, key "=") == 1 { if (!done) print key "=" value; done = 1; next }
    { print }
    END { if (!done) print key "=" value }
  ' "$file" >"$tmp"
  cat "$tmp" >"$file"
  rm -f "$tmp"
}

# Copies a repo file from this script's clone, or downloads it from RAW_URL.
fetch_file() {
  local path="$1" dest="$2"
  if [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/$path" ]; then
    cp "$SCRIPT_DIR/$path" "$dest"
  else
    curl -fsSL "$RAW_URL/$path" -o "$dest" || fail "Could not download $RAW_URL/$path. Check your internet connection and try again."
  fi
}

# Prints the image tag the compose file uses for IMAGE.
compose_tag() {
  sed -n "s#^ *image: $2:\(.*\)\$#\1#p" "$1" | head -n 1
}

# Points the compose file at IMAGE:TAG.
compose_set_tag() {
  sed -i "s#^\( *image: $2:\).*\$#\1$3#" "$1"
}

# Pulls the compose images; falls back to a local IMAGE when the pull fails.
compose_pull() {
  local image="$1"
  if ! docker compose pull </dev/null; then
    docker image inspect "$image" >/dev/null 2>&1 \
      || fail "Could not download $image. Check that the version exists and that this machine can reach ghcr.io."
    warn "Could not download $image. Using the copy already on this machine."
  fi
}

# Waits until URL answers; with 'ok' only a 2xx counts. Returns 1 after WAIT_SECONDS.
wait_http() {
  local url="$1" mode="${2:-any}" flags="-s"
  [ "$mode" = ok ] && flags="-sf"
  for _ in $(seq 1 "$WAIT_SECONDS"); do
    if curl $flags -o /dev/null --max-time 2 "$url"; then return 0; fi
    sleep 1
  done
  return 1
}

# https://host becomes wss://host/ws/worker; an explicit path stays.
to_ws_url() {
  local address="$1" rest hostport
  case "$address" in
    https://*) address="wss://${address#https://}" ;;
    http://*) address="ws://${address#http://}" ;;
    wss://* | ws://*) ;;
    *://*) return 1 ;;
    *) address="wss://$address" ;;
  esac
  rest="${address#*://}"
  hostport="${rest%%/*}"
  [ -n "$hostport" ] || return 1
  if [ "$rest" = "$hostport" ] || [ "$rest" = "$hostport/" ]; then
    address="${address%/}/ws/worker"
  fi
  printf '%s' "$address"
}

random_secret() {
  head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9'
}

# Checks ---------------------------------------------------------------------

check_linux() {
  [ "$(uname -s)" = Linux ] || fail "This installer supports Linux only."
}

check_curl() {
  command -v curl >/dev/null || fail "curl is not installed. Install it, then run the installer again."
}

check_docker() {
  command -v docker >/dev/null \
    || fail "Docker is not installed. Install it from https://docs.docker.com/engine/install/, then run the installer again."
  docker compose version >/dev/null 2>&1 \
    || fail "Docker Compose v2 is not installed. Install the docker-compose-plugin package, then run the installer again."
  docker info >/dev/null 2>&1 \
    || fail "User $RUN_USER cannot use Docker. Run 'sudo usermod -aG docker $RUN_USER', log out and back in, then run the installer again."
  success "Docker $(docker version --format '{{.Server.Version}}' 2>/dev/null) with Compose $(docker compose version --short 2>/dev/null)"
}

check_systemd() {
  [ -d /run/systemd/system ] || fail "This machine cannot run background services. Choose Docker instead."
  [ "$EUID" -eq 0 ] || command -v sudo >/dev/null \
    || fail "Installing a service needs root access, and sudo is not installed. Run the installer as root."
}

check_git() {
  command -v git >/dev/null || fail "git is not installed. Install it, then run the installer again."
}

# Clone ----------------------------------------------------------------------

# Sparse clone of 1 part folder; an existing clone adds the part and can pull.
clone_part() {
  local dir="$1" part="$2"
  if [ -d "$dir/.git" ]; then
    hint "Found an existing installation in $dir."
    if [ "$(git -C "$dir" config --get core.sparseCheckout || true)" = true ]; then
      git -C "$dir" sparse-checkout add "$part"
    fi
    if confirm "Update it to the latest version?" y; then
      git -C "$dir" pull --quiet --ff-only || fail "Could not update $dir. Check your internet connection and try again."
      success "Updated to the latest version"
    fi
  else
    if [ -d "$dir" ] && [ -n "$(ls -A "$dir")" ]; then
      fail "$dir already has files in it. Choose an empty folder."
    fi
    prepare_dir "$dir"
    git clone --quiet --filter=blob:none --sparse --branch "$REPO_REF" "$REPO_URL" "$dir" \
      || fail "Could not get the installation files. Check your internet connection and try again."
    git -C "$dir" sparse-checkout set "$part"
  fi
  [ -d "$dir/$part" ] || fail "Installation files are missing in $dir/$part. Check that version $REPO_REF exists."
}

# Writes a systemd unit from stdin; asks first when one with another folder exists.
install_unit() {
  local name="$1" workdir="$2" unit="$SYSTEMD_DIR/$1.service" content
  content="$(cat)"
  if [ -f "$unit" ] && ! grep -q "^WorkingDirectory=$workdir\$" "$unit"; then
    warn "A $name service already exists and runs from another folder."
    hint "$(grep '^WorkingDirectory=' "$unit" || true)"
    confirm "Replace it with this installation?" n || fail "Kept the existing $name service. Nothing was changed."
  fi
  printf '%s\n' "$content" | as_root tee "$unit" >/dev/null
  as_root systemctl daemon-reload
  as_root systemctl enable "$name"
  as_root systemctl restart "$name"
}

# Creates a dashboard admin; MODE is docker or systemd; RETRY is the command to suggest on failure.
# With --admin-password, the password goes in on stdin; getpass reads stdin when no terminal is attached.
create_dashboard_user() {
  local mode="$1" retry="$2" username created=0
  [ "$OPT_NO_ADMIN" -eq 1 ] && return 0
  echo
  if [ -z "$OPT_ADMIN_PASSWORD" ]; then
    if [ "$ASSUME_YES" -eq 1 ]; then
      hint "Skipped the admin account. Pass --admin-password to create it during install."
      hint "Create it later with: $retry NAME"
      return 0
    fi
    confirm "Create a dashboard admin account now?" y || return 0
  fi
  ask_required username "Admin username" "admin" "$OPT_ADMIN_USER" --admin-user
  if [ -n "$OPT_ADMIN_PASSWORD" ]; then
    if [ "$mode" = docker ]; then
      printf '%s\n%s\n' "$OPT_ADMIN_PASSWORD" "$OPT_ADMIN_PASSWORD" \
        | docker compose exec -T server python main.py --create-user "$username" 2>/dev/null \
        && created=1
    else
      printf '%s\n%s\n' "$OPT_ADMIN_PASSWORD" "$OPT_ADMIN_PASSWORD" \
        | setsid -w .venv/bin/python main.py --create-user "$username" 2>/dev/null \
        && created=1
    fi
  else
    hint "Choose a password of at least 8 characters."
    if [ "$mode" = docker ]; then
      docker compose exec server python main.py --create-user "$username" </dev/tty && created=1
    else
      .venv/bin/python main.py --create-user "$username" </dev/tty && created=1
    fi
  fi
  [ "$created" -eq 1 ] || warn "The account was not created. Try again later with: $retry $username"
}

# Manager settings both installs ask for.
ask_manager_settings() {
  local env_file="$1" cookie port
  cookie=n
  [ "$(env_get "$env_file" AUTH_COOKIE_SECURE)" = true ] && cookie=y
  echo
  tip "Yes sends the dashboard login cookie over HTTPS only. Choose No for plain HTTP."
  if confirm "Will you serve the dashboard over HTTPS?" "$cookie" "$OPT_HTTPS"; then
    env_set "$env_file" AUTH_COOKIE_SECURE true
  else
    env_set "$env_file" AUTH_COOKIE_SECURE false
  fi

  port="$(env_get "$env_file" SERVER_PORT)"
  echo
  tip "The port the server listens on."
  while true; do
    ask_required port "Server port" "${port:-8060}" "$OPT_PORT" --port
    valid_port "$port" && break
    [ "$ASSUME_YES" -eq 1 ] && fail "The port in .env is not valid. Pass one with --port."
    hint "Enter a number from 1 to 65535."
    port=""
  done
  env_set "$env_file" SERVER_PORT "$port"
  env_set "$env_file" APP_DEBUG false
}

# Worker settings both installs ask for; with 'rerun', .env values are the defaults.
ask_worker_settings() {
  local env_file="$1" rerun="${2:-}" server="" ws_url api_key worker_id
  [ "$rerun" = rerun ] && server="$(env_get "$env_file" SERVER_WS_URL)"
  echo
  tip "The address of your scraper_manager server, such as https://scraper.example.com"
  while true; do
    ask_required server "Manager address" "$server" "$OPT_SERVER" --server
    if ws_url="$(to_ws_url "$server")"; then break; fi
    hint "That address is not valid. Use https://host, https://host:port, or a wss:// URL."
    server=""
  done
  env_set "$env_file" SERVER_WS_URL "$ws_url"
  hint "The worker connects to $ws_url"

  echo
  tip "Create a worker key in the manager dashboard: Access keys > Worker keys."
  ask_secret api_key "Worker API key" "$(env_get "$env_file" WORKER_API_KEY)" "$OPT_API_KEY" --api-key
  env_set "$env_file" WORKER_API_KEY "$api_key"

  worker_id="$(env_get "$env_file" WORKER_ID)"
  echo
  tip "The manager dashboard shows the worker under this name."
  ask_required worker_id "Worker name" "${worker_id:-$(hostname)}" "$OPT_WORKER_NAME" --worker-name
  env_set "$env_file" WORKER_ID "$worker_id"

  local providers="" preset="$OPT_PROVIDERS"
  # A new .env copies PROVIDERS from .env.example; only a rerun holds the user's choice.
  [ "$rerun" = rerun ] && providers="$(env_get "$env_file" PROVIDERS)"
  echo
  tip "Scrapers this worker runs: firecrawl, crawl4ai, or both, separated by commas."
  while true; do
    ask_required providers "Providers" "${providers:-$WORKER_PROVIDERS_DEFAULT}" "$preset" --providers
    if providers="$(normalize_providers "$providers")"; then break; fi
    [ "$ASSUME_YES" -eq 1 ] && fail "Unknown provider in --providers. Use firecrawl, crawl4ai, or both."
    hint "Use firecrawl, crawl4ai, or both, such as firecrawl,crawl4ai."
    providers="" preset=""
  done
  env_set "$env_file" PROVIDERS "$providers"
  if [[ ",$providers," == *",crawl4ai,"* ]] && [ -z "$(env_get "$env_file" CRAWL4AI_API_TOKEN)" ]; then
    # Crawl4AI keeps its port closed without a token.
    env_set "$env_file" CRAWL4AI_API_TOKEN "$(od -An -tx1 -N32 /dev/urandom | tr -d ' \n')"
    hint "Generated CRAWL4AI_API_TOKEN for Crawl4AI."
  fi
}

# Prints a provider list as firecrawl,crawl4ai: known names, no repeats; fails on others.
normalize_providers() {
  local item out="" seen=","
  IFS=',' read -r -a items <<<"$1"
  for item in "${items[@]}"; do
    item="$(printf '%s' "$item" | tr -d '[:space:]' | tr '[:upper:]' '[:lower:]')"
    [ -z "$item" ] && continue
    case "$item" in firecrawl | crawl4ai) ;; *) return 1 ;; esac
    [[ "$seen" == *",$item,"* ]] && continue
    seen="$seen$item,"
    out="${out:+$out,}$item"
  done
  [ -n "$out" ] || return 1
  printf '%s' "$out"
}

# Fetches the published-image compose file; asks before it replaces one.
fetch_compose() {
  local path="$1"
  if [ -f docker-compose.yml ]; then
    confirm "Update docker-compose.yml to the latest version?" y || return 0
    cp docker-compose.yml docker-compose.yml.bak
    hint "Saved the previous file as docker-compose.yml.bak."
  fi
  fetch_file "$path" docker-compose.yml
}

# Finish screen ----------------------------------------------------------------

# finish "title" "Label|value" ...: a green title, then aligned rows.
finish() {
  local row
  printf '\n%s%s%s\n' "$GREEN$BOLD" "$1" "$RESET"
  shift
  for row in "$@"; do
    printf '  %s%-12s%s %s\n' "$DIM" "${row%%|*}" "$RESET" "${row#*|}"
  done
}

# commands "Label|command" ...: a "Useful commands" list.
commands() {
  local row
  printf '\n%sUseful commands%s\n' "$BOLD" "$RESET"
  for row in "$@"; do
    printf '  %s%s%s\n    %s%s%s\n' "$DIM" "${row%%|*}" "$RESET" "$CYAN" "${row#*|}" "$RESET"
  done
  echo
}

# Manager --------------------------------------------------------------------

install_manager_docker() {
  local dir tag password port
  step "Checking requirements"
  check_curl
  check_docker

  step "Configuration"
  ask_required dir "Install folder" "$MANAGER_DOCKER_DIR_DEFAULT" "$OPT_DIR" --dir
  prepare_dir "$dir"
  cd "$dir"
  fetch_compose scraper_manager/docker-compose.example.yml
  if [ ! -f .env ]; then
    fetch_file scraper_manager/.env.example .env
  fi
  chmod 600 .env

  echo
  tip "Use latest, or pin a release such as 0.1.0."
  ask_required tag "Image version" "$(compose_tag docker-compose.yml "$MANAGER_IMAGE")" "$OPT_VERSION" --version
  compose_set_tag docker-compose.yml "$MANAGER_IMAGE" "$tag"

  password="$(env_get .env POSTGRES_PASSWORD)"
  echo
  if [ -z "$password" ]; then
    tip "Press Enter to generate a strong password. It is set when the database is first created."
    ask password "Database password" "" "$OPT_DB_PASSWORD" "" mask
    if [ -z "$password" ]; then
      password="$(random_secret)"
      hint "Generated a password and saved it in .env."
    fi
    env_set .env POSTGRES_PASSWORD "$password"
  else
    hint "Using the database password saved in .env."
    if [ -n "$OPT_DB_PASSWORD" ] && [ "$OPT_DB_PASSWORD" != "$password" ]; then
      warn "Ignored the new database password. The database already uses the one saved in .env."
    fi
  fi
  ask_manager_settings .env

  step "Starting scraper_manager"
  hint "Downloading images and starting containers. The first run can take a few minutes."
  compose_pull "$MANAGER_IMAGE:$tag"
  docker compose up -d --wait --wait-timeout "$WAIT_SECONDS" </dev/null \
    || fail "The server did not start. See the logs with: cd $dir && docker compose logs server"
  success "Database and server are running"

  create_dashboard_user docker "cd $dir && docker compose exec server python main.py --create-user"

  port="$(env_get .env SERVER_PORT)"
  finish "scraper_manager is ready" \
    "Dashboard|http://127.0.0.1:${port}/dashboard/" \
    "Folder|$dir" \
    "Settings|$dir/.env"
  hint "Add cloud provider keys on the dashboard: Provider keys."
  hint "The server listens on 127.0.0.1. Put a reverse proxy such as Nginx or Caddy in front of it to serve a domain."
  commands \
    "View logs|cd $dir && docker compose logs -f server" \
    "Apply .env changes|cd $dir && docker compose up -d --force-recreate server" \
    "Update to a new version|$UPDATE_COMMAND" \
    "Create another admin|cd $dir && docker compose exec server python main.py --create-user NAME"
}

# Creates the venv when missing and installs the packages; runs in the scraper_manager folder.
install_manager_packages() {
  step "Installing dependencies"
  if ! python3 -c 'import ensurepip' 2>/dev/null; then
    local pyver
    pyver="$(python3 -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')"
    command -v apt-get >/dev/null \
      || fail "Python's venv module is missing. Install the venv package for Python $pyver, then run the installer again."
    confirm "Python's venv module is missing. Install python${pyver}-venv now?" y \
      || fail "Install python${pyver}-venv, then run the installer again."
    as_root apt-get update -qq
    as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "python${pyver}-venv"
  fi
  [ -x .venv/bin/pip ] || { rm -rf .venv; python3 -m venv .venv; }
  .venv/bin/pip install --quiet --upgrade pip
  .venv/bin/pip install --quiet -r requirements.txt
  success "Python packages installed"
}

# Starts Postgres, migrates, and writes and starts the service; runs in the scraper_manager folder.
start_manager_native() {
  local part="$1" host port
  host="$(env_get .env SERVER_HOST)"
  step "Starting scraper_manager"
  docker compose up -d --wait --wait-timeout "$WAIT_SECONDS" </dev/null \
    || fail "The database did not start. See the logs with: cd $part && docker compose logs postgres"
  success "Database is running"
  .venv/bin/alembic upgrade head
  success "Database is up to date"

  install_unit "$MANAGER_SERVICE" "$part" <<EOF
# scraper_manager server; written by install.sh.
[Unit]
Description=scraper_manager: scrape job API, provider key pools, worker websocket
After=network-online.target docker.service
Wants=network-online.target
Requires=docker.service

[Service]
Type=simple
User=${RUN_USER}
WorkingDirectory=${part}
Environment=PYTHONUNBUFFERED=1
# Starts Postgres and waits for its healthcheck, then migrates.
ExecStartPre=$(command -v docker) compose up -d --wait --wait-timeout 120
ExecStartPre=${part}/.venv/bin/alembic upgrade head
ExecStart=${part}/.venv/bin/python main.py --serve
Restart=always
RestartSec=5
TimeoutStartSec=300

[Install]
WantedBy=multi-user.target
EOF
  success "Service $MANAGER_SERVICE installed; it starts on boot"

  port="$(env_get .env SERVER_PORT)"
  [ "$host" = 0.0.0.0 ] && host=127.0.0.1
  SERVER_UP=0
  if wait_http "http://${host}:${port}/health" ok; then
    SERVER_UP=1
    success "Server is running"
  else
    warn "The server is not answering yet. Check its logs with: journalctl -u $MANAGER_SERVICE -f"
  fi
}

install_manager_systemd() {
  local clone part port host
  step "Checking requirements"
  check_systemd
  check_git
  check_docker
  command -v python3 >/dev/null || fail "Python 3 is not installed. Install Python 3.12 or later, then run the installer again."
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' \
    || fail "scraper_manager needs Python 3.12 or later. This machine has $(python3 --version 2>&1)."
  success "$(python3 --version 2>&1)"

  step "Configuration"
  ask_required clone "Install folder" "$CLONE_DIR_DEFAULT" "$OPT_DIR" --dir
  clone_part "$clone" scraper_manager
  part="$clone/scraper_manager"
  cd "$part"

  install_manager_packages

  step "Settings"
  [ -f .env ] || cp .env.example .env
  chmod 600 .env
  ask_manager_settings .env
  host="$(env_get .env SERVER_HOST)"
  echo
  tip "Use 127.0.0.1 when a reverse proxy on this machine serves the dashboard."
  tip "Use 0.0.0.0 to accept connections from other machines."
  ask_required host "Listen address" "${host:-127.0.0.1}" "$OPT_HOST" --host
  env_set .env SERVER_HOST "$host"

  start_manager_native "$part"

  port="$(env_get .env SERVER_PORT)"
  [ "$host" = 0.0.0.0 ] && host=127.0.0.1
  create_dashboard_user systemd "cd $part && .venv/bin/python main.py --create-user"

  finish "scraper_manager is ready" \
    "Dashboard|http://${host}:${port}/dashboard/" \
    "Service|$MANAGER_SERVICE (starts on boot)" \
    "Folder|$part" \
    "Settings|$part/.env"
  hint "Add cloud provider keys on the dashboard: Provider keys."
  commands \
    "View logs|journalctl -u $MANAGER_SERVICE -f" \
    "Apply .env changes|sudo systemctl restart $MANAGER_SERVICE" \
    "Check status|systemctl status $MANAGER_SERVICE" \
    "Update to a new version|$UPDATE_COMMAND" \
    "Create another admin|cd $part && .venv/bin/python main.py --create-user NAME"
}

# Worker ---------------------------------------------------------------------

# Waits for each provider API in PROVIDERS from ENV_FILE; LOGS is the command to suggest.
wait_providers() {
  local providers port logs="$2" name url
  providers="$(env_get "$1" PROVIDERS)"
  hint "Waiting for ${providers:-firecrawl} to start. The first run downloads large images and can take a few minutes."
  IFS=',' read -r -a names <<<"${providers:-firecrawl}"
  for name in "${names[@]}"; do
    if [ "$name" = crawl4ai ]; then
      port="$(env_get "$1" CRAWL4AI_PORT)"
      url="http://localhost:${port:-11235}/health"
    else
      port="$(env_get "$1" FIRECRAWL_PORT)"
      url="http://localhost:${port:-3002}"
    fi
    if wait_http "$url"; then
      success "$name is running"
    else
      warn "$name is still starting. Check its progress with: $logs"
    fi
  done
}

install_worker_docker() {
  local dir tag
  step "Checking requirements"
  check_curl
  check_docker

  step "Configuration"
  ask_required dir "Install folder" "$WORKER_DOCKER_DIR_DEFAULT" "$OPT_DIR" --dir
  prepare_dir "$dir"
  cd "$dir"
  fetch_compose worker_shell/docker-compose.example.yml
  local rerun=""
  if [ -f .env ]; then rerun=rerun; else : >.env; fi
  chmod 600 .env

  echo
  tip "Use latest, or pin a release such as 0.1.0."
  ask_required tag "Image version" "$(compose_tag docker-compose.yml "$WORKER_IMAGE")" "$OPT_VERSION" --version
  compose_set_tag docker-compose.yml "$WORKER_IMAGE" "$tag"
  ask_worker_settings .env "$rerun"

  step "Starting the worker"
  hint "Downloading the worker image. The worker then starts the providers."
  compose_pull "$WORKER_IMAGE:$tag"
  docker compose up -d </dev/null \
    || fail "The worker did not start. See the logs with: cd $dir && docker compose logs worker"
  success "Worker is running"
  wait_providers .env "cd $dir && docker compose logs -f worker"

  finish "Worker is installed" \
    "Manager|$(env_get .env SERVER_WS_URL)" \
    "Worker name|$(env_get .env WORKER_ID)" \
    "Providers|$(env_get .env PROVIDERS)" \
    "Folder|$dir" \
    "Settings|$dir/.env"
  hint "The worker shows up on the manager dashboard under Servers once it connects."
  commands \
    "View logs|cd $dir && docker compose logs -f worker" \
    "Apply .env changes|cd $dir && docker compose up -d --force-recreate worker" \
    "Update to a new version|$UPDATE_COMMAND"
}

install_worker_systemd() {
  local clone part
  step "Checking requirements"
  check_systemd
  check_git
  check_curl
  check_docker

  step "Configuration"
  ask_required clone "Install folder" "$CLONE_DIR_DEFAULT" "$OPT_DIR" --dir
  clone_part "$clone" worker_shell
  part="$clone/worker_shell"
  cd "$part"

  step "Installing dependencies"
  if ! command -v uv >/dev/null; then
    hint "Installing uv, the Python package manager."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
  fi
  uv sync --quiet
  [ -x .venv/bin/worker-shell ] || fail "Dependency install did not finish. Run 'uv sync' in $part to see the error."
  success "Python packages installed"

  step "Settings"
  local rerun=""
  if [ -f .env ]; then rerun=rerun; else cp .env.example .env; fi
  chmod 600 .env
  ask_worker_settings .env "$rerun"

  step "Starting the worker"
  hint "Downloading the provider images: $(env_get .env PROVIDERS)."
  # worker-shell passes 1 compose profile per provider in PROVIDERS
  .venv/bin/worker-shell docker up --pull --no-wait </dev/null \
    || fail "The providers did not start. See the logs with: cd $part && .venv/bin/worker-shell docker"
  wait_providers .env "worker-shell logs --provider NAME -f"

  install_unit "$WORKER_SERVICE" "$part" <<EOF
# worker_shell worker; written by install.sh.
[Unit]
Description=worker_shell: self-hosted scraper worker for scraper_manager
After=network-online.target docker.service
Wants=network-online.target
Requires=docker.service

[Service]
Type=simple
User=${RUN_USER}
WorkingDirectory=${part}
Environment=PYTHONUNBUFFERED=1
# Starts the providers in PROVIDERS, then the worker.
ExecStartPre=${part}/.venv/bin/worker-shell docker up --no-wait
ExecStart=${part}/.venv/bin/worker-shell run
Restart=always
RestartSec=5
TimeoutStartSec=900

[Install]
WantedBy=multi-user.target
EOF
  success "Service $WORKER_SERVICE installed; it starts on boot"

  as_root tee "$WORKER_COMMAND" >/dev/null <<EOF
#!/usr/bin/env bash
# Written by install.sh; runs the worker_shell CLI from ${part}.
exec "${part}/.venv/bin/worker-shell" "\$@"
EOF
  as_root chmod 755 "$WORKER_COMMAND"
  success "Command worker-shell installed"

  finish "Worker is installed" \
    "Manager|$(env_get .env SERVER_WS_URL)" \
    "Worker name|$(env_get .env WORKER_ID)" \
    "Providers|$(env_get .env PROVIDERS)" \
    "Service|$WORKER_SERVICE (starts on boot)" \
    "Folder|$part" \
    "Settings|$part/.env"
  hint "The worker shows up on the manager dashboard under Servers once it connects."
  commands \
    "Check status|worker-shell status" \
    "View logs|worker-shell logs -f" \
    "Change a setting|worker-shell set key=value" \
    "Update to a new version|$UPDATE_COMMAND" \
    "See every command|worker-shell --help"
}

# Installed parts --------------------------------------------------------------

# What detect finds, 1 entry per installation: part (1 manager, 2 worker), mode (1 docker,
# 2 native), and folder. Native folders are the part's folder in the clone.
FOUND=0
FOUND_PART=()
FOUND_MODE=()
FOUND_DIR=()

add_found() {
  FOUND_PART[FOUND]="$1"
  FOUND_MODE[FOUND]="$2"
  FOUND_DIR[FOUND]="$3"
  FOUND=$((FOUND + 1))
}

# Finds a Docker install: the folder its container came from, else --dir or the default folder.
detect_docker() {
  local part="$1" container="$2" image="$3" default_dir="$4" dir=""
  if command -v docker >/dev/null; then
    dir="$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' "$container" 2>/dev/null || true)"
  fi
  for dir in "$dir" "$OPT_DIR" "$default_dir"; do
    [ -n "$dir" ] || continue
    if grep -qs "^ *image: $image:" "$dir/docker-compose.yml"; then
      add_found "$part" 1 "$dir"
      return 0
    fi
  done
}

# Finds a native install: the folder in its systemd unit.
detect_native() {
  local part="$1" unit="$SYSTEMD_DIR/$2.service" dir
  [ -f "$unit" ] || return 0
  dir="$(sed -n 's/^WorkingDirectory=//p' "$unit" | head -n 1)"
  if [ -n "$dir" ] && [ -d "$dir" ]; then add_found "$part" 2 "$dir"; fi
}

# Managers come first, so an update of everything starts with the manager.
detect() {
  FOUND=0
  detect_docker 1 "$MANAGER_CONTAINER" "$MANAGER_IMAGE" "$MANAGER_DOCKER_DIR_DEFAULT"
  detect_native 1 "$MANAGER_SERVICE"
  detect_docker 2 "$WORKER_CONTAINER" "$WORKER_IMAGE" "$WORKER_DOCKER_DIR_DEFAULT"
  detect_native 2 "$WORKER_SERVICE"
}

# Prints "Manager (Docker)" for a part and mode.
part_label() {
  local part=Manager mode=Docker
  [ "$1" = 2 ] && part=Worker
  [ "$2" = 2 ] && mode=Native
  printf '%s (%s)' "$part" "$mode"
}

# Returns 0 when --manager, --worker, --docker, --native, and --dir allow entry I.
found_matches() {
  local i="$1" dir="${OPT_DIR%/}"
  [ -z "$OPT_PART" ] || [ "$OPT_PART" = "${FOUND_PART[$i]}" ] || return 1
  [ -z "$OPT_MODE" ] || [ "$OPT_MODE" = "${FOUND_MODE[$i]}" ] || return 1
  [ -z "$dir" ] || [ "$dir" = "${FOUND_DIR[$i]}" ] || [ "$dir" = "$(dirname "${FOUND_DIR[$i]}")" ]
}

# Prints entry I's number for "docker" or "native" of PART; empty when not installed.
find_installed() {
  local i
  for ((i = 0; i < FOUND; i++)); do
    if [ "${FOUND_PART[$i]}" = "$1" ] && [ "${FOUND_MODE[$i]}" = "$2" ]; then
      printf '%s' "$i"
      return 0
    fi
  done
}

# Sets PICKED to the entries to update or remove; asks only when several match.
PICKED=()
pick_installed() {
  local verb="$1" i pick matches=() options=()
  for ((i = 0; i < FOUND; i++)); do
    if found_matches "$i"; then
      matches+=("$i")
      options+=("$(part_label "${FOUND_PART[$i]}" "${FOUND_MODE[$i]}"): ${FOUND_DIR[$i]}")
    fi
  done
  if [ "${#matches[@]}" -eq 0 ]; then
    return 1
  elif [ "${#matches[@]}" -eq 1 ] || [ "$OPT_ALL" -eq 1 ]; then
    PICKED=("${matches[@]}")
    for i in "${options[@]}"; do info "Found ${i%%: *} in ${i#*: }"; done
    return 0
  fi
  choose pick "What would you like to $verb?" "" "1 installation with --manager or --worker, and --docker or --native, or pass --all" \
    "${options[@]}" "All of them: Every installation above"
  if [ "$pick" -gt "${#matches[@]}" ]; then
    PICKED=("${matches[@]}")
  else
    PICKED=("${matches[$((pick - 1))]}")
  fi
}

# Update -----------------------------------------------------------------------

# Dumps the database to backups/ in the current folder; a failed backup stops the update.
backup_database() {
  local file
  if [ "$OPT_NO_BACKUP" -eq 1 ]; then
    hint "Skipped the database backup."
    return 0
  fi
  docker compose up -d --wait --wait-timeout "$WAIT_SECONDS" postgres </dev/null \
    || fail "The database did not start, so it was not backed up. Nothing was updated."
  mkdir -p backups
  chmod 700 backups
  file="$PWD/backups/scraper_manager-$(date +%Y%m%d-%H%M%S).sql.gz"
  if ! docker compose exec -T postgres pg_dump -U scraper_manager scraper_manager </dev/null | gzip >"$file"; then
    rm -f "$file"
    fail "The database backup failed. Nothing was updated. Pass --no-backup to update without one."
  fi
  chmod 600 "$file"
  success "Database backed up to $file ($(du -h "$file" | cut -f1))"
}

# Offers the latest compose file when it differs from the current one; keeps the image tag.
refresh_compose() {
  local path="$1" image="$2" tag="$3" latest preset=""
  latest="$(mktemp)"
  fetch_file "$path" "$latest"
  compose_set_tag "$latest" "$image" "$tag"
  if ! cmp -s "$latest" docker-compose.yml; then
    # --yes keeps the file, which may hold the user's own changes
    [ "$ASSUME_YES" -eq 1 ] && preset=n
    tip "docker-compose.yml differs from the latest one. Your own changes in it, if any, move to docker-compose.yml.bak."
    if confirm "Replace docker-compose.yml with the latest version?" y "$preset"; then
      cp docker-compose.yml docker-compose.yml.bak
      cat "$latest" >docker-compose.yml
    fi
  fi
  rm -f "$latest"
}

# Updates the compose file and pulls the image; a failed pull puts the old file back.
pull_new_image() {
  local path="$1" image="$2" current tag previous
  current="$(compose_tag docker-compose.yml "$image")"
  tag="${OPT_VERSION:-$current}"
  if [ -z "$OPT_VERSION" ] && [ "$current" != latest ]; then
    tip "This installation is pinned to version $current. Enter a newer version, or latest."
    ask_required tag "Image version" "$current" "" --version
  fi
  previous="$(mktemp)"
  cat docker-compose.yml >"$previous"
  refresh_compose "$path" "$image" "$tag"
  compose_set_tag docker-compose.yml "$image" "$tag"
  if ! docker compose pull </dev/null; then
    cat "$previous" >docker-compose.yml
    rm -f "$previous"
    fail "Could not download $image:$tag. The current version still runs. Check the version and your internet connection."
  fi
  rm -f "$previous"
}

# Moves the clone that holds PART to the latest commit, or to --ref.
update_clone() {
  local part="$1" user
  check_git
  user="$(sed -n 's/^User=//p' "$2" | head -n 1)"
  if [ -n "$user" ] && [ "$user" != "$RUN_USER" ]; then
    fail "User $user installed this. Run the update as $user."
  fi
  git -C "$part" rev-parse --show-toplevel >/dev/null 2>&1 \
    || fail "$part is not a git clone, so this installer cannot update it."
  if [ -n "$OPT_REF" ]; then
    git -C "$part" fetch --quiet --tags origin && git -C "$part" checkout --quiet "$OPT_REF" \
      || fail "Could not switch to $OPT_REF. Check that the version exists."
  fi
  if git -C "$part" symbolic-ref -q HEAD >/dev/null; then
    git -C "$part" pull --quiet --ff-only \
      || fail "Could not update $part. Check your internet connection, and that no file in it was changed."
  elif [ -z "$OPT_REF" ]; then
    fail "This installation is pinned to $(git -C "$part" describe --tags --always). Pass --ref with a newer version, or --ref main."
  fi
  success "Code is at $(git -C "$part" log -1 --format='%h, %cs')"
}

update_manager_docker() {
  local dir="$1"
  cd "$dir"
  backup_database
  pull_new_image scraper_manager/docker-compose.example.yml "$MANAGER_IMAGE"
  # The container migrates the database when it starts
  docker compose up -d --wait --wait-timeout "$WAIT_SECONDS" </dev/null \
    || fail "The server did not start. See the logs with: cd $dir && docker compose logs server"
}

update_manager_native() {
  local part="$1"
  cd "$part"
  backup_database
  update_clone "$part" "$SYSTEMD_DIR/$MANAGER_SERVICE.service"
  install_manager_packages
  start_manager_native "$part"
  [ "$SERVER_UP" -eq 1 ] || fail "The new version does not answer. The database backup is in $part/backups."
}

update_worker_docker() {
  local dir="$1"
  cd "$dir"
  pull_new_image worker_shell/docker-compose.example.yml "$WORKER_IMAGE"
  docker compose up -d </dev/null \
    || fail "The worker did not start. See the logs with: cd $dir && docker compose logs worker"
  wait_providers .env "cd $dir && docker compose logs -f worker"
}

update_worker_native() {
  local part="$1"
  cd "$part"
  update_clone "$part" "$SYSTEMD_DIR/$WORKER_SERVICE.service"
  export PATH="$HOME/.local/bin:$PATH"
  command -v uv >/dev/null || fail "uv is not installed. Install it from https://docs.astral.sh/uv/, then run the update again."
  # New code can need new packages before its CLI starts
  uv sync --quiet || fail "Dependency install did not finish. Run 'uv sync' in $part to see the error."
  .venv/bin/worker-shell update --no-pull </dev/null \
    || fail "The worker update did not finish. Check it with: worker-shell status"
  wait_providers .env "worker-shell logs --provider NAME -f"
}

run_update() {
  local i part mode manager=0
  for i in "${PICKED[@]}"; do
    part="${FOUND_PART[$i]}" mode="${FOUND_MODE[$i]}"
    step "Updating $(part_label "$part" "$mode")"
    case "$part:$mode" in
      1:1) update_manager_docker "${FOUND_DIR[$i]}" ;;
      1:2) update_manager_native "${FOUND_DIR[$i]}" ;;
      2:1) update_worker_docker "${FOUND_DIR[$i]}" ;;
      2:2) update_worker_native "${FOUND_DIR[$i]}" ;;
    esac
    [ "$part" = 1 ] && manager=1
    success "$(part_label "$part" "$mode") is updated"
  done
  if [ "$manager" -eq 1 ]; then
    echo
    warn "Update the workers on your other machines too. A new manager can refuse older workers."
  fi
}

# Remove -----------------------------------------------------------------------

# Asks whether to delete data too; a yes must be typed as "delete".
ask_delete_data() {
  local what="$1" typed=""
  if [ "$ASSUME_YES" -eq 1 ]; then
    [ "$OPT_DELETE_DATA" -eq 1 ]
    return
  fi
  if [ "$OPT_DELETE_DATA" -eq 0 ]; then
    confirm "Also delete $what?" n || return 1
  fi
  ask typed "This cannot be undone. Type delete to confirm" ""
  [ "$typed" = delete ] && return 0
  hint "Kept $what."
  return 1
}

# Deletes the named files and folders in the current folder.
delete_here() {
  local name
  for name in "$@"; do
    if [ -e "$name" ]; then as_root rm -rf -- "$PWD/$name"; fi
  done
}

# Stops and deletes a systemd service.
remove_unit() {
  as_root systemctl disable --now "$1" || true
  as_root rm -f "$SYSTEMD_DIR/$1.service"
  as_root systemctl daemon-reload
}

# Removes the provider containers a Docker worker started; they are not in its compose file.
remove_providers() {
  local ids networks
  ids="$(docker ps -aq --filter "label=com.docker.compose.project=$PROVIDERS_PROJECT")"
  networks="$(docker network ls -q --filter "label=com.docker.compose.project=$PROVIDERS_PROJECT")"
  # shellcheck disable=SC2086
  [ -z "$ids" ] || docker rm -f -v $ids >/dev/null
  # shellcheck disable=SC2086
  [ -z "$networks" ] || docker network rm $networks >/dev/null
}

# Removes a Docker install; keeps .env and data unless DELETE is 1.
remove_docker() {
  local part="$1" dir="$2" delete="$3"
  cd "$dir"
  docker compose down </dev/null || fail "Docker could not stop the containers. Nothing was deleted."
  if [ "$part" = 2 ] && [ -z "$(find_installed 2 2)" ]; then
    remove_providers
  fi
  # Without this file, the folder no longer counts as installed
  mv -f docker-compose.yml docker-compose.yml.bak
  if [ "$delete" -eq 1 ]; then
    delete_here data .env docker-compose.yml.bak
    cd /
    if [ -z "$(ls -A "$dir")" ]; then as_root rmdir "$dir"; fi
  fi
}

# Removes a native install; keeps .env, data, and the clone unless DELETE is 1.
remove_native() {
  local part="$1" dir="$2" delete="$3" clone other=1
  cd "$dir"
  if [ "$part" = 1 ]; then
    remove_unit "$MANAGER_SERVICE"
    docker compose down </dev/null || fail "Docker could not stop the database. No data was deleted."
  elif ! .venv/bin/worker-shell uninstall </dev/null; then
    remove_unit "$WORKER_SERVICE"
    as_root rm -f "$WORKER_COMMAND"
    remove_providers
  fi
  if [ "$part" = 2 ] && [ -n "$(find_installed 2 1)" ]; then
    warn "The Docker worker shares the provider containers. Start them again with: docker restart $WORKER_CONTAINER"
  fi
  [ "$delete" -eq 1 ] || return 0
  delete_here data .env .venv .state
  clone="$(git -C "$dir" rev-parse --show-toplevel 2>/dev/null || true)"
  [ "$part" = 1 ] && other=2
  # Only the sparse clone this installer makes, once no other service runs from it
  if [ -n "$clone" ] && [ -z "$(find_installed "$other" 2)" ] && [ ! -d "$dir/backups" ] \
    && [ "$(git -C "$clone" config --get core.sparseCheckout || true)" = true ]; then
    cd /
    as_root rm -rf -- "$clone"
  fi
}

run_remove() {
  local i part mode dir label what delete question preset
  for i in "${PICKED[@]}"; do
    part="${FOUND_PART[$i]}" mode="${FOUND_MODE[$i]}" dir="${FOUND_DIR[$i]}"
    label="$(part_label "$part" "$mode")"
    what="its settings in $dir/.env"
    [ "$part" = 1 ] && what="the database, with every user, key, and call, and $dir/.env"
    step "Removing $label"
    tip "This stops and removes it from this machine. Settings and data stay unless you choose to delete them."
    question="Remove $label in $dir?" preset=""
    [ "$ASSUME_YES" -eq 1 ] && preset=y
    if ! confirm "$question" n "$preset"; then
      hint "Kept $label."
      continue
    fi
    delete=0
    if ask_delete_data "$what"; then delete=1; fi
    if [ "$mode" = 1 ]; then
      remove_docker "$part" "$dir" "$delete"
    else
      remove_native "$part" "$dir" "$delete"
    fi
    # A later entry of this run no longer sees it as installed
    FOUND_PART[i]=0
    success "$label is removed"
    if [ "$delete" -eq 0 ]; then
      hint "Kept settings and data in $dir. Install again with the same folder to use them."
    elif [ -d "$dir/backups" ]; then
      hint "Kept the database backups in $dir/backups. Delete that folder if you do not need them."
    fi
  done
}

# Main -----------------------------------------------------------------------

run_install() {
  local part mode same other
  choose part "What would you like to install?" "$OPT_PART" "--manager or --worker" \
    "Manager: The central server. Job API, dashboard, and database." \
    "Worker: Runs scrape jobs on Firecrawl, Crawl4AI, or both, and connects to a manager."
  choose mode "How would you like to run it?" "$OPT_MODE" "--docker or --native" \
    "Docker: Recommended. Runs the prebuilt image and updates with 1 command." \
    "Native: Installs directly on this machine and runs as a background service."

  detect
  same="$(find_installed "$part" "$mode")"
  other="$(find_installed "$part" "$((3 - mode))")"
  if [ -n "$same" ] && [ "$ASSUME_YES" -eq 0 ]; then
    echo
    info "$(part_label "$part" "$mode") is already installed in ${FOUND_DIR[$same]}."
    tip "No runs the installer again, to change its settings."
    if confirm "Update it instead?" y; then
      PICKED=("$same")
      step "Checking requirements"
      check_docker
      run_update
      return 0
    fi
  elif [ -n "$other" ]; then
    echo
    warn "$(part_label "$part" "$((3 - mode))") already runs from ${FOUND_DIR[$other]}. Both use the same ports and containers."
    confirm "Install a second one anyway?" n || fail "Nothing was installed. Remove the other one first: ./install.sh remove"
  fi

  case "$part:$mode" in
    1:1) install_manager_docker ;;
    1:2) install_manager_systemd ;;
    2:1) install_worker_docker ;;
    2:2) install_worker_systemd ;;
  esac
}

main() {
  local action
  parse_args "$@"
  check_linux
  if [ "$ASSUME_YES" -eq 0 ]; then
    open_tty
    trap show_cursor EXIT
  fi

  printf '\n%sScraper Router Installer%s\n' "$BOLD" "$RESET"
  hint "Install, update, or remove a scraper_manager server or a scraping worker on this machine."
  [ "$ASSUME_YES" -eq 1 ] || hint "Press Ctrl+C at any time to cancel."

  # Options that name what to install mean install, as scripts before the actions use them
  if [ -z "$ACTION" ] && { [ -n "$OPT_PART$OPT_MODE" ] || [ "$ASSUME_YES" -eq 1 ]; }; then
    ACTION=install
  fi
  if [ -z "$ACTION" ]; then
    choose action "What would you like to do?" "" "install, update, or remove" \
      "Install: Set up a manager or a worker." \
      "Update: Get the latest version. Keeps settings and data." \
      "Remove: Take it off this machine. Asks before it deletes data."
    case "$action" in 1) ACTION=install ;; 2) ACTION=update ;; 3) ACTION=remove ;; esac
  fi
  if [ "$ACTION" = install ]; then
    run_install
    return 0
  fi

  step "Checking this machine"
  check_docker
  detect
  if ! pick_installed "$ACTION"; then
    [ "$FOUND" -eq 0 ] || fail "No installation matches these options. Run ./install.sh $ACTION with no options to see what is installed."
    fail "Found no manager or worker on this machine. If it is in a custom folder, pass --dir PATH."
  fi
  if [ "$ACTION" = update ]; then run_update; else run_remove; fi
  echo
}

# Runs only after the whole file is read, so a cut download runs nothing.
main "$@"
