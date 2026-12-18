# Architecture

System view across all parts, plus the internals of each part.

## Deployment

```
 Client apps                     Server host                         Self-hosted machines
+----------------------+        +---------------------------+       +---------------------+
| Any HTTP client      |  HTTP  | scraper_manager           |  WS   | VM: Firecrawl       |
| (your app, scripts)  |------->|  - job API                |<------| + worker_shell      |
+----------------------+        |  - FC API key pool        |       +---------------------+
                                |    (Fc1, Fc2, ...)        |  WS   +---------------------+
                                |  - worker websocket       |<------| PC: Firecrawl       |
                                |  - dashboard              |       | + worker_shell      |
                                |  - Postgres (Docker)      |       +---------------------+
                                +---------------------------+
```

- Clients are any apps that call the HTTP API with a client key. They are not scraping workers.
- Scraping workers are the self-hosted Firecrawl machines on the right.
- `scraper_manager/deployment/deploy.sh` deploys the server to `DEPLOY_HOST` as a systemd service.
- `scraper_manager` also ships as an image, `ghcr.io/lumirank/scraper-manager`, run next to a Postgres container.

## Components

- **Clients**
  - Send scrape jobs to `scraper_manager` over HTTP.
  - Authenticate with an API key.
- **scraper_manager**
  - Accepts jobs, stores them, and returns results.
  - Holds a pool of Firecrawl API keys.
  - Accepts websocket connections from workers and sends them jobs.
  - Falls back to the FC key pool when no worker gives a reliable response.
  - Serves a dashboard behind username and password login.
  - Runs as a systemd service, or in a Docker container: `scraper_manager/docs/docker-guide.md`.
- **worker_shell**
  - Runs next to a self-hosted Firecrawl instance.
  - Opens an outbound websocket to `scraper_manager`.
  - Queues received jobs, runs them on local Firecrawl, and sends back results.
  - Answers server control requests: health status, Firecrawl containers up, down, restart, logs, `.env` read and write, worker restart.
  - Ships the `worker-shell` command for install, reinstall, update, status, settings, and Firecrawl containers.
  - Starts on boot through a systemd service, or runs in a Docker container.

## Connection Direction

- Workers connect to the server, never the reverse.
- A worker behind NAT, a home PC for example, needs no open inbound port.

## Protocol

- Messages and protocol version: [`docs/websocket_protocol.md`](./docs/websocket_protocol.md).

## Authentication

- Dashboard: username and password per user.
- Clients and workers: API keys issued from the dashboard.

## Storage

- Postgres 16 in Docker.
- Data directory is a host bind mount, so data survives container removal.
- Stores jobs, job status, output for a few days, errors, logs, worker stats, FC key stats, users, and API keys.

## Phases

1. Server scrapes through the FC key pool. Users, API keys, Postgres.
2. Server accepts worker websocket connections and dispatches jobs, with the FC key pool as fallback.

## Repo Layout

- Repo root holds only shared docs, the installer, and the docs site: `CLAUDE.md`, `architecture.md`, `README.md`, `docs/`, `install.sh`, `website/`.
- `website/` holds the landing page and docs site: static HTML, CSS, and JS, no build step.
  - `.github/workflows/website.yml` publishes it to GitHub Pages.
  - It is not a uv project; it has only `README.md` beside its pages.
- `install.sh` installs the manager or a worker on 1 machine, with Docker or Native (systemd):
  - Docker: the part's `docker-compose.example.yml` with the published image; asks only the required `.env` keys
  - Native: git sparse checkout of the part into `/opt/scraper-router`, then a systemd service it writes itself
  - interactive by default; options answer prompts, and `--yes` asks nothing
  - it uses no `deployment/` script and no `worker_shell/install.sh`
- `.github/workflows/` holds CI; GitHub reads workflows only from the repo root.
- Each part is a standalone uv project in its own folder.
- Each part holds its own files:
  - `pyproject.toml`, `uv.lock`, `.venv`
  - `.env`, `.env.example`
  - `docker-compose.yml`, `Makefile`
  - `src/` for source, `tests/` for tests

## worker_shell Internals

### Flow

```
scraper_manager --fetch, map--> ServerConnection --enqueue--> QueueService
                                                                 |
                                                       N consumer tasks
                                                                 |
                                                          FirecrawlClient --HTTP--> Firecrawl (worker_shell/docker-compose.yml)
                                                                 |               scrape: /v2/scrape, map: /v2/map
scraper_manager <--fetch_result, map_result-- ServerConnection <-- Outbox

scraper_manager --docker_up, ...--> ServerConnection --> ControlHandler --> containers (docker compose)
scraper_manager <--docker_up_result-- ServerConnection <-- Outbox <-----------+
```

### Modules

All under `worker_shell/src/`; they install as package `worker_shell`.

- `config.py`
  - `Settings` reads env vars and `worker_shell/.env`.
  - `SERVER_WS_URL` defaults to `ws://127.0.0.1:8060/ws/worker` when empty or unset.
- `protocol.py`
  - Protocol v3 message names, builders, and the job and control request parsers.
  - `Job`: `job_id`, `url`, `options`, `type` (`fetch` or `map`).
  - `job_result` and `job_rejected` build `<type>_result` and `<type>_rejected`.
  - `ControlRequest`: `type`, `request_id`, and request fields with defaults.
- `queue_service.py`
  - `QueueService`: in-memory `asyncio.Queue` with `QUEUE_CAPACITY` slots.
  - `QUEUE_CONCURRENCY` consumer tasks call the job handler.
  - `enqueue` returns `accepted`, `queue_full`, or `duplicate`.
  - Holds `fetch` and `map` jobs together.
  - Tracks queued and running `job_id`s to block duplicates, across both job types.
  - Logs a handler exception and keeps the consumer alive.
- `firecrawl.py`
  - `FirecrawlClient.scrape` POSTs `{**options, "url": url}` to `FIRECRAWL_URL` + `FIRECRAWL_SCRAPE_PATH`; result data is the response `data`.
  - `FirecrawlClient.map` POSTs the same body to `FIRECRAWL_URL` + `FIRECRAWL_MAP_PATH`; result data is `{"links": [...]}`.
  - Returns `ScrapeOutcome`; never raises on HTTP or transport errors.
- `connection.py`
  - `ServerConnection.run_forever`: connect, send `hello`, read frames, reconnect on loss.
  - Backoff doubles from `RECONNECT_MIN_SECONDS` to `RECONNECT_MAX_SECONDS`, with jitter.
  - Each `fetch` and `map` goes to `QueueService.enqueue`; a refusal sends `<type>_rejected`.
  - Each control request goes to `ControlHandler.dispatch`.
  - An unknown `type` gets an `unsupported` reply.
  - `Outbox`: FIFO of outgoing messages; a message leaves only after a successful send.
- `control.py`
  - `ControlHandler`: runs each control request in its own task and puts `<type>_result` on the outbox.
  - Docker calls run in a thread; the websocket and jobs keep running.
  - `docker_up`, `docker_down`, `docker_restart` hold 1 lock; a second one gets `busy`.
  - `docker_up` and `docker_restart` poll the Firecrawl API until `timeout_seconds`.
  - `worker_status` gathers every `health` check, queue and job counts, and connection state.
  - `config_get` and `config_set` read and write `.env` through `envfile`; secrets go out masked.
  - Settings, checks, and `pending_restart` use `envfile.read_effective`: `.env` with env vars on top.
  - `config_set` logs a warning for keys an env var overrides.
  - `config_set` with `restart` and `worker_restart` call the restarter after the reply.
- `health.py`
  - Host, Docker, and settings facts: `system_info`, `docker_info`, `service_info`, `config_info`.
  - `build_checks`: named pass or fail checks; `worker_status` and `worker-shell status` share them.
- `app.py`
  - Builds the parts and runs them.
  - Job handler: scrape or map by job type, then put `<type>_result` on the outbox.
  - With `service.restarts_on_exit`, a restart request sends the outbox for up to 10 seconds, then exits.
  - systemd `Restart=always` or the container `restart: unless-stopped` starts it again.
  - Writes connection state and job counts to `.state/status.json`.
- `status.py`
  - `StatusFile`: atomic JSON writes of worker state.
  - `read_status`: returns the file only while its process lives.
- `manage.py`
  - `worker-shell` CLI: `install`, `reinstall`, `update`, `uninstall`, `status`, `config`, `set`, `start`, `stop`, `restart`, `docker`, `logs`, `run`.
  - `docker [status|up|down|restart]` manages the Firecrawl containers.
  - `config`, `status`, `docker` show `.env` with env vars on top; `set` warns for keys an env var overrides.
  - `run` starts the worker; systemd calls it.
- `envfile.py`
  - Reads and edits `.env` in place, keeping comments.
  - `read_effective`: `.env` and `.env.example` keys, each env var value over the file value, as `Settings` loads them.
  - `env_overrides`: keys set as env vars; their `.env` value has no effect.
  - Maps short names like `api_key` and `server_address` to `.env` keys.
  - `to_ws_url`: `https://h:p` becomes `wss://h:p/ws/worker`.
- `service.py`
  - Reads the service state; runs `systemctl` start, stop, restart, and uninstall through `sudo`.
  - `restarts_on_exit`: `INVOCATION_ID` from systemd, or `WORKER_RESTART_ON_EXIT=true` from the image.
- `containers.py`
  - Runs `docker compose` on `worker_shell/docker-compose.yml`.
  - `stack_state`: state, health, and status per compose service; `missing` when no container exists.
  - Overall state: `running`, `partial`, `stopped`, or `unknown`.
  - `up`, `down`, `restart`; `up` can pull images first.
  - `capture=True` keeps compose output off the terminal, for control requests.
  - `logs`: last lines of 1 compose service.

### Boot

- `install.sh` installs everything:
  - uv and `uv sync`
  - `.env` settings, through `worker-shell set`
  - Firecrawl containers
  - `/etc/systemd/system/worker-shell.service`, enabled and started
  - `/usr/local/bin/worker-shell`, a wrapper for `.venv/bin/worker-shell`
- `worker-shell install` and `reinstall` run `install.sh`.
- The unit starts after `docker.service` and `network-online.target`.
- `ExecStartPre` runs `docker compose up -d`; `ExecStart` runs `worker-shell run`.
- `Restart=always` restarts the worker after a crash.

### Container

- `worker_shell/Dockerfile` builds the worker image:
  - `python:3.12-slim`, with the Docker CLI and Compose plugin from `docker:27.5.1-cli`
  - dependencies through `uv sync --frozen --no-dev`; the package installs editable, so `PROJECT_DIR` is `/app`
  - `WORKER_RESTART_ON_EXIT=true`
- `worker_shell/compose.worker.yml` runs it, project `worker_shell_worker`:
  - `network_mode: host`, so `FIRECRAWL_URL=http://localhost:3002` works
  - mounts `/var/run/docker.sock`; the worker drives the host Docker
  - mounts `./.env` at `/app/.env`; `config_set` writes the host file
  - `restart: unless-stopped`
- `docker-entrypoint.sh` runs `docker compose up -d` on `/app/docker-compose.yml`, then `worker-shell run`.
  - No `/app/.env`: it copies `/app/.env.example` there first.
  - `/app/.env` as a folder, from a missing host file: it exits with an error.
- Without `.env` or env vars, the image still runs on defaults:
  - worker keys: `Settings` defaults in `config.py`; only `WORKER_API_KEY` has none
  - Firecrawl keys: `${KEY:-default}` in `docker-compose.yml`
  - `FIRECRAWL_AUTOSTART=false` skips the Firecrawl start.
- Firecrawl stays in `docker-compose.yml`, outside the worker project; `docker_down` leaves the worker running.
- `docker-compose.yml` sets `name: worker_shell`; the host and the container manage the same Firecrawl containers.
- Socket access gives the container root on the host Docker.
- `.github/workflows/worker-shell-image.yml` publishes the image to `ghcr.io/lumirank/worker-shell`:
  - runs on a `worker-shell-v*` tag, or by hand
  - builds `linux/amd64` and `linux/arm64`; logs in with `GITHUB_TOKEN`
- `worker_shell/docker-compose.example.yml` runs the published image on a host without the repo:
  - `environment:` holds `SERVER_WS_URL`, `WORKER_API_KEY`, `WORKER_ID`; `WORKER_API_KEY` comes from `.env` beside it
  - other keys use the image defaults: `Settings` and the Firecrawl compose `${KEY:-default}`
  - lists every `.env.example` key as `${KEY:-default}`, the same defaults as the image
  - its entrypoint copies `/app/.env.example` to `/app/.env` when missing, for image tags before that entrypoint change
- `worker_shell/docs/docker-guide.md` covers build, compose with the published image, and publish.

### State

- Settings live in `worker_shell/.env`, mode `600`.
- Queue and outbox live in memory only.
- A process restart drops queued jobs and unsent results.
- A disconnect keeps both; jobs keep running and results go out after reconnect.
- `config_set` writes `.env`; new values apply on the next worker start.

### Firecrawl

- `worker_shell/docker-compose.yml` runs prebuilt Firecrawl images:
  - `api`: `ghcr.io/firecrawl/firecrawl:${FIRECRAWL_TAG}`, default `2.11.895`
  - `playwright-service`: `ghcr.io/firecrawl/playwright-service`, pinned by digest in `FIRECRAWL_PLAYWRIGHT_IMAGE`
  - `nuq-postgres`: `ghcr.io/firecrawl/nuq-postgres`, pinned by digest in `FIRECRAWL_POSTGRES_IMAGE`
  - `redis`, `rabbitmq`
- Upstream tags `playwright-service` and `nuq-postgres` only as `latest`; the digests match API `2.11.895`.
- API binds to `127.0.0.1:${FIRECRAWL_PORT}`; no auth (`USE_DB_AUTHENTICATION=false`).
- `restart: unless-stopped` brings Firecrawl back on boot.
- `FIRECRAWL_TAG` pins the API image; change all 3 Firecrawl images together.
