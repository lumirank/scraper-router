#!/usr/bin/env bash
# Runs Alembic on the server over ssh, with the deployed code and the server's .env.
# Usage: DEPLOY_HOST=root@host deployment/migrate.sh [upgrade|current|down]; DEPLOY_DIR overrides the folder.
# Every action asks before it connects.
#   upgrade (default): lists pending migrations, asks again, then runs alembic upgrade head.
#   current: prints the revision the server's database is at.
#   down: shows the revision, asks again, then runs alembic downgrade -1.
set -euo pipefail

DEPLOY_HOST="${DEPLOY_HOST:?set DEPLOY_HOST, e.g. root@scraper.example.com}"
DEPLOY_DIR="${DEPLOY_DIR:-/opt/scraper_manager}"
ACTION="${1:-upgrade}"

alembic_remote() {
    ssh "$DEPLOY_HOST" "cd '$DEPLOY_DIR' && .venv/bin/alembic $*"
}

# The revision line only; Alembic logs INFO lines to stderr.
revision() {
    if ! ssh "$DEPLOY_HOST" "cd '$DEPLOY_DIR' && .venv/bin/alembic current 2>/dev/null"; then
        echo "alembic current failed on $DEPLOY_HOST; run: $0 current" >&2
        exit 1
    fi
}

# Goes on only when the user types yes, then Enter.
confirm() {
    read -r -p "$1 Type yes to continue: " reply
    if [ "$reply" != yes ]; then
        echo "Stopped; nothing changed on $DEPLOY_HOST."
        exit 1
    fi
}

case "$ACTION" in
    current | upgrade | down) ;;
    *)
        echo "usage: $0 [upgrade|current|down]"
        exit 1
        ;;
esac

case "$ACTION" in
    current) confirm "Connect to $DEPLOY_HOST and read its migration revision?" ;;
    upgrade) confirm "Connect to $DEPLOY_HOST and list pending migrations? You approve again before any applies." ;;
    down) confirm "Connect to $DEPLOY_HOST to undo its latest migration? You approve again before it runs." ;;
esac

# Compose skips a running container.
ssh "$DEPLOY_HOST" "cd '$DEPLOY_DIR' && docker compose up -d --wait --wait-timeout 120 --quiet-pull"

case "$ACTION" in
    current)
        alembic_remote current
        ;;
    upgrade)
        current="$(revision)"
        echo "Database on $DEPLOY_HOST: ${current:-empty, no migration applied}"
        if [[ $current == *"(head)"* ]]; then
            echo "Up to date."
            exit 0
        fi
        echo
        echo "Pending migrations, newest first:"
        if [ -n "$current" ]; then
            # The range starts at the applied revision; drop its line
            alembic_remote history -r current:head | grep -v -- "-> ${current%% *}[ ,]" || true
        else
            alembic_remote history
        fi
        echo
        echo "A failed migration stops the service at its next start; back up $DEPLOY_DIR/data first."
        confirm "Apply them on $DEPLOY_HOST?"
        alembic_remote upgrade head
        echo "Database on $DEPLOY_HOST: $(revision)"
        ;;
    down)
        echo "Database on $DEPLOY_HOST: $(revision)"
        echo "The deployed code expects the newest schema; deploy older code after this."
        confirm "Undo the latest migration on $DEPLOY_HOST?"
        alembic_remote downgrade -1
        echo "Database on $DEPLOY_HOST: $(revision)"
        ;;
esac
