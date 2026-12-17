# Run from worker_shell/. Values in .env override the defaults below.
-include .env

FIRECRAWL_PORT ?= 3002
FIRECRAWL_WAIT_SECONDS ?= 120

.PHONY: help setup install up down restart logs ps wait-firecrawl client start status test lint format image container-up container-down container-logs container-set container-status

help:
	@echo "make setup           run install.sh; settings in ARGS=\"api_key=KEY server_address=URL\""
	@echo "make install         install Python deps (uv sync)"
	@echo "make up              start Firecrawl containers"
	@echo "make down            stop Firecrawl containers"
	@echo "make restart         restart Firecrawl containers"
	@echo "make logs            follow Firecrawl API logs"
	@echo "make ps              list containers"
	@echo "make client          run worker_shell"
	@echo "make start           up, wait for Firecrawl, then run worker_shell"
	@echo "make status          worker-shell status"
	@echo "make test            run tests"
	@echo "make lint            run ruff check"
	@echo "make format          run ruff format"
	@echo "make image           build the worker image"
	@echo "make container-up    run the worker in a container; it starts Firecrawl"
	@echo "make container-down  stop the worker container; Firecrawl keeps running"
	@echo "make container-logs  follow worker container logs"
	@echo "make container-set   change settings; ARGS=\"api_key=KEY server_address=URL\""
	@echo "make container-status worker-shell status inside the container"

# Full install: settings, Firecrawl, systemd service, worker-shell command.
setup:
	./install.sh $(ARGS)

install:
	uv sync

up:
	docker compose up -d

down:
	docker compose down

restart: down up

logs:
	docker compose logs -f api

ps:
	docker compose ps

# Polls the Firecrawl API until it answers or FIRECRAWL_WAIT_SECONDS pass.
wait-firecrawl:
	@echo "waiting for Firecrawl on 127.0.0.1:$(FIRECRAWL_PORT)"
	@for i in $$(seq 1 $(FIRECRAWL_WAIT_SECONDS)); do \
		curl -s -o /dev/null http://127.0.0.1:$(FIRECRAWL_PORT)/ && echo "Firecrawl is up" && exit 0; \
		sleep 1; \
	done; \
	echo "Firecrawl did not answer in $(FIRECRAWL_WAIT_SECONDS)s; check: make logs"; exit 1

client:
	uv run worker-shell run

start: install up wait-firecrawl client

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
