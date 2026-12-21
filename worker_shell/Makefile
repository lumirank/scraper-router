# Run from worker_shell/. Values in .env override the defaults below.
-include .env

PROVIDER_WAIT_SECONDS ?= 120
# Provider for `make logs`: firecrawl or crawl4ai
PROVIDER ?= firecrawl

.PHONY: help setup install up down restart logs ps client start status test lint format image container-up container-down container-logs container-set container-status

help:
	@echo "make setup           run install.sh; settings in ARGS=\"api_key=KEY server_address=URL\""
	@echo "make install         install Python deps (uv sync)"
	@echo "make up              start the providers in PROVIDERS and wait for their APIs"
	@echo "make down            stop every provider container"
	@echo "make restart         restart provider containers"
	@echo "make logs            follow 1 provider API log; PROVIDER=firecrawl or crawl4ai"
	@echo "make ps              list provider containers"
	@echo "make client          run worker_shell"
	@echo "make start           up, then run worker_shell"
	@echo "make status          worker-shell status"
	@echo "make test            run tests"
	@echo "make lint            run ruff check"
	@echo "make format          run ruff format"
	@echo "make image           build the worker image"
	@echo "make container-up    run the worker in a container; it starts the providers"
	@echo "make container-down  stop the worker container; providers keep running"
	@echo "make container-logs  follow worker container logs"
	@echo "make container-set   change settings; ARGS=\"api_key=KEY server_address=URL\""
	@echo "make container-status worker-shell status inside the container"

# Full install: settings, providers, systemd service, worker-shell command.
setup:
	./install.sh $(ARGS)

install:
	uv sync

# Provider containers go through worker-shell; it passes 1 compose profile per provider.
up:
	uv run worker-shell docker up --timeout $(PROVIDER_WAIT_SECONDS)

down:
	uv run worker-shell docker down

restart:
	uv run worker-shell docker restart

logs:
	uv run worker-shell logs -f --provider $(PROVIDER)

ps:
	uv run worker-shell docker status

client:
	uv run worker-shell run

start: install up client

status:
	uv run worker-shell status

test:
	uv run pytest

lint:
	uv run ruff check .

format:
	uv run ruff format .

# Worker in a container; see compose.worker.yml.
WORKER_COMPOSE = docker compose -f compose.worker.yml

image:
	$(WORKER_COMPOSE) build

container-up:
	@test -f .env || { cp .env.example .env && chmod 600 .env && echo "created .env; set it with: make container-set ARGS=\"api_key=KEY server_address=URL\""; }
	$(WORKER_COMPOSE) up -d --build

container-down:
	$(WORKER_COMPOSE) down

container-logs:
	$(WORKER_COMPOSE) logs -f worker

container-set:
	@test -f .env || { cp .env.example .env && chmod 600 .env; }
	$(WORKER_COMPOSE) run --rm --no-deps worker worker-shell set $(ARGS)

container-status:
	docker exec worker-shell worker-shell status
