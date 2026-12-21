#!/usr/bin/env bash
# Installs the scraper_manager server or a worker_shell worker on this machine, with Docker or systemd.
# Usage: ./install.sh [options]; ./install.sh --help lists the options for a non-interactive install.
# Env overrides: REPO_URL, REPO_REF, RAW_URL.
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/lumirank/scraper-router.git}"
REPO_REF="${REPO_REF:-main}"
# Set after the options, so --ref applies to it
RAW_URL="${RAW_URL:-}"

# Answers from options; empty means ask, or take the default with --yes.
ASSUME_YES=0
OPT_PART=""
OPT_MODE=""
OPT_DIR=""
OPT_VERSION=""
OPT_FIRECRAWL_KEYS=""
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
WORKER_COMMAND="/usr/local/bin/worker-shell"
# Seconds to wait for the server health or each provider API
WAIT_SECONDS=180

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
  ./install.sh [options]
  curl -fsSL https://raw.githubusercontent.com/lumirank/scraper-router/main/install.sh | bash -s -- [options]

With no options, the installer asks every question.
Each option answers its question. --yes answers the rest with defaults and never prompts.

What and how:
  --manager                Install the manager server
  --worker                 Install a worker
  --docker                 Run the prebuilt image with Docker Compose
  --native                 Install directly on this machine as a background service
  -y, --yes                Do not prompt; use defaults for options not given

Common:
  --dir PATH               Install folder
  --version TAG            Image version for Docker installs, such as latest or 0.1.0
  --ref REF                Git branch or tag to install from (default: main)

Manager:
  --firecrawl-keys KEYS    Firecrawl API keys, separated by commas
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
  --providers LIST         Providers to run: firecrawl, crawl4ai, or both (default: firecrawl)

  -h, --help               Show this help

Options are visible to other users in the process list. Pass secrets as env vars instead:
  SCRAPER_DB_PASSWORD, SCRAPER_ADMIN_PASSWORD, SCRAPER_WORKER_API_KEY

Examples:
  ./install.sh --manager --docker --yes --firecrawl-keys fc-key-1,fc-key-2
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
      --dir | --version | --ref | --firecrawl-keys | --port | --host | --db-password | --admin-user | \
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
          --ref) REPO_REF="$value" ;;
          --firecrawl-keys) OPT_FIRECRAWL_KEYS="$value" ;;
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
  local name="$1" workdir="$2" unit="/etc/systemd/system/$1.service" content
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
  local env_file="$1" keys cookie port
  keys="$(env_get "$env_file" FIRECRAWL_API_KEYS)"
  echo
  tip "Separate keys with commas. Leave empty to add them later in the dashboard."
  ask keys "Firecrawl API keys" "$keys" "$OPT_FIRECRAWL_KEYS" "" mask
  env_set "$env_file" FIRECRAWL_API_KEYS "$keys"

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

  local providers preset="$OPT_PROVIDERS"
  providers="$(env_get "$env_file" PROVIDERS)"
  echo
  tip "Scrapers this worker runs: firecrawl, crawl4ai, or both, separated by commas."
  while true; do
    ask_required providers "Providers" "${providers:-firecrawl}" "$preset" --providers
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
  hint "The server listens on 127.0.0.1. Put a reverse proxy such as Nginx or Caddy in front of it to serve a domain."
  commands \
    "View logs|cd $dir && docker compose logs -f server" \
    "Apply .env changes|cd $dir && docker compose up -d --force-recreate server" \
    "Update to a new version|cd $dir && docker compose pull && docker compose up -d" \
    "Create another admin|cd $dir && docker compose exec server python main.py --create-user NAME"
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

  step "Starting scraper_manager"
  docker compose up -d --wait --wait-timeout "$WAIT_SECONDS" </dev/null \
    || fail "The database did not start. See the logs with: cd $part && docker compose logs postgres"
  success "Database is running"
  .venv/bin/alembic upgrade head
  success "Database is up to date"

  install_unit "$MANAGER_SERVICE" "$part" <<EOF
# scraper_manager server; written by install.sh.
[Unit]
Description=scraper_manager: scrape job API, Firecrawl key pool, worker websocket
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
  if wait_http "http://${host}:${port}/health" ok; then
    success "Server is running"
  else
    warn "The server is not answering yet. Check its logs with: journalctl -u $MANAGER_SERVICE -f"
  fi

  create_dashboard_user systemd "cd $part && .venv/bin/python main.py --create-user"

  finish "scraper_manager is ready" \
    "Dashboard|http://${host}:${port}/dashboard/" \
    "Service|$MANAGER_SERVICE (starts on boot)" \
    "Folder|$part" \
    "Settings|$part/.env"
  commands \
    "View logs|journalctl -u $MANAGER_SERVICE -f" \
    "Apply .env changes|sudo systemctl restart $MANAGER_SERVICE" \
    "Check status|systemctl status $MANAGER_SERVICE" \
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
    "Update to a new version|cd $dir && docker compose pull && docker compose up -d"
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
    "See every command|worker-shell --help"
}

# Main -----------------------------------------------------------------------

main() {
  local part mode
  parse_args "$@"
  check_linux
  if [ "$ASSUME_YES" -eq 0 ]; then
    open_tty
    trap show_cursor EXIT
  fi

  printf '\n%sScraper Router Installer%s\n' "$BOLD" "$RESET"
  hint "Set up a scraper_manager server or a scraping worker on this machine."
  [ "$ASSUME_YES" -eq 1 ] || hint "Press Ctrl+C at any time to cancel."
  choose part "What would you like to install?" "$OPT_PART" "--manager or --worker" \
    "Manager: The central server. Job API, dashboard, and database." \
    "Worker: Runs scrape jobs on Firecrawl, Crawl4AI, or both, and connects to a manager."
  choose mode "How would you like to run it?" "$OPT_MODE" "--docker or --native" \
    "Docker: Recommended. Runs the prebuilt image and updates with 1 command." \
    "Native: Installs directly on this machine and runs as a background service."

  case "$part:$mode" in
    1:1) install_manager_docker ;;
    1:2) install_manager_systemd ;;
    2:1) install_worker_docker ;;
    2:2) install_worker_systemd ;;
  esac
}

# Runs only after the whole file is read, so a cut download runs nothing.
main "$@"
