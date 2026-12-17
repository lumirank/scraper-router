# scraper_manager server: run every task from this folder.
# Commands run from .venv, so no activate step is needed.

VENV            ?= .venv
BIN             := $(VENV)/bin
# Seconds docker-start waits for the Postgres healthcheck
DB_WAIT_SECONDS ?= 60
# Server targets: ssh target (required for deploy) and folder; deployment/*.sh default the folder
DEPLOY_HOST     ?=
DEPLOY_DIR      ?=
export DEPLOY_HOST DEPLOY_DIR
# Postgres and the server image together
SERVER_COMPOSE  := docker compose -f docker-compose.yml -f compose.server.yml

.DEFAULT_GOAL := help

.PHONY: help setup install env create-user start serve api-docs \
        docker-start docker-stop docker-restart docker-logs docker-ps \
        image-build server-up server-down server-logs server-create-user \
        migrate migrate-new migrate-down migrate-current migrate-check \
        check test lint format test-db-reset \
        deploy server-migrate server-migrate-current server-migrate-down \
        require-user-name require-migration-name

help:
	@echo "scraper_manager targets"
	@echo ""
	@echo "Setup"
	@echo "  setup                         install, .env, Postgres, migrations"
	@echo "  install                       create .venv and install requirements.txt"
	@echo "  env                           copy .env.example to .env when .env is missing"
	@echo "  create-user USERNAME=admin    start Postgres, create a dashboard user; prompts for the password"
	@echo ""
	@echo "Run"
	@echo "  start                         start Postgres, migrate, then serve"
	@echo "  serve                         run the server only"
	@echo "  api-docs                      regenerate docs/ from the code"
	@echo ""
	@echo "Docker"
	@echo "  docker-start                  start Postgres and wait for its healthcheck"
	@echo "  docker-stop                   stop Postgres"
	@echo "  docker-restart                recreate the Postgres container"
	@echo "  docker-logs                   follow Postgres logs"
	@echo "  docker-ps                     list containers"
	@echo ""
	@echo "Container: server image and Postgres"
	@echo "  image-build                   build the server image, scraper-manager:local"
	@echo "  server-up                     build, then start Postgres and the server; migrates on start"
	@echo "  server-down                   stop the server and Postgres"
	@echo "  server-logs                   follow the server logs"
	@echo "  server-create-user USERNAME=admin  create a dashboard user in the server container"
	@echo ""
	@echo "Verify"
	@echo "  check                         lint and test, use this before a commit"
	@echo "  test                          start Postgres, then pytest"
	@echo "  lint                          ruff check, and ruff format --check"
	@echo "  format                        ruff format"
	@echo "  test-db-reset                 drop the test database; the next test run recreates it"
	@echo ""
	@echo "Migrations"
	@echo "  migrate                       alembic upgrade head"
	@echo "  migrate-new NAME=add_x        alembic revision --autogenerate -m NAME"
	@echo "  migrate-down                  alembic downgrade -1: undo the latest migration"
	@echo "  migrate-current               alembic current: the revision the database is at"
	@echo "  migrate-check                 alembic check: models and migrations match"
	@echo "  Each one starts Postgres first."
	@echo ""
	@echo "Server, over ssh; each asks before it connects; DEPLOY_HOST and DEPLOY_DIR override the defaults"
	@echo "  deploy                        ship this folder as it is on disk, then restart the service; asks first"
	@echo "  server-migrate                asks, lists pending migrations on the server, asks again, then upgrade head"
	@echo "  server-migrate-current        alembic current on the server; asks first"
	@echo "  server-migrate-down           asks, shows the revision, asks again, then undoes the latest migration"

# Setup ----------------------------------------------------------------------

setup: install env migrate

install:
	test -d $(VENV) || python3 -m venv $(VENV)
	$(BIN)/pip install --quiet -r requirements.txt

env:
	test -f .env || cp .env.example .env

create-user: require-user-name docker-start
	$(BIN)/python main.py --create-user "$(USERNAME)"

# Run ------------------------------------------------------------------------

# serve runs from the recipe, so it never begins before the migrations finish.
start: migrate
	@$(MAKE) serve

serve:
	$(BIN)/python main.py --serve

api-docs:
	$(BIN)/python main.py --api-docs

# Docker ---------------------------------------------------------------------

# --wait blocks until the compose healthcheck passes; compose skips a running container.
docker-start:
	docker compose up -d --wait --wait-timeout $(DB_WAIT_SECONDS)

docker-stop:
	docker compose down

docker-restart: docker-stop
	@$(MAKE) docker-start

docker-logs:
	docker compose logs -f postgres

docker-ps:
	docker compose ps

# Container ------------------------------------------------------------------

image-build:
	$(SERVER_COMPOSE) build server

server-up: env
	$(SERVER_COMPOSE) up -d --build --wait --wait-timeout $(DB_WAIT_SECONDS)

server-down:
	$(SERVER_COMPOSE) down

server-logs:
	$(SERVER_COMPOSE) logs -f server

server-create-user: require-user-name
	$(SERVER_COMPOSE) exec server python main.py --create-user "$(USERNAME)"

# Verify ---------------------------------------------------------------------

check: lint test

test: docker-start
	$(BIN)/pytest

lint:
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .

format:
	$(BIN)/ruff format .

test-db-reset: docker-start
	docker compose exec -T postgres psql -U scraper_manager -c "DROP DATABASE IF EXISTS scraper_manager_test"

# Migrations -----------------------------------------------------------------

migrate: docker-start
	$(BIN)/alembic upgrade head

migrate-new: require-migration-name docker-start
	$(BIN)/alembic revision --autogenerate -m "$(NAME)"

migrate-down: docker-start
	$(BIN)/alembic downgrade -1

migrate-current: docker-start
	$(BIN)/alembic current

migrate-check: docker-start
	$(BIN)/alembic check

# Server ---------------------------------------------------------------------

# The service starts Postgres and runs alembic upgrade head at every start.
deploy:
	deployment/deploy.sh

server-migrate:
	deployment/migrate.sh upgrade

server-migrate-current:
	deployment/migrate.sh current

server-migrate-down:
	deployment/migrate.sh down

# Input checks ---------------------------------------------------------------

# Listed before docker-start, so bad input stops make before Docker starts.
# Only a value typed on the command line counts; some shells export USERNAME and NAME.
require-user-name:
	@test "$(origin USERNAME)" = "command line" -a -n "$(USERNAME)" || (echo "usage: make create-user USERNAME=<username>"; exit 1)

require-migration-name:
	@test "$(origin NAME)" = "command line" -a -n "$(NAME)" || (echo "usage: make migrate-new NAME=<slug, e.g. add_workers_table>"; exit 1)
