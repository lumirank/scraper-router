# Architecture

System view across all parts, plus the internals of each part.

- Scraper Router routes each client request to a scraper provider.
- Providers:
  - `firecrawl`: self-hosted Firecrawl; Firecrawl workers, then the self-hosted Firecrawl server.
  - `crawl4ai`: scrape and map; Crawl4AI workers, image `unclecode/crawl4ai`.
  - `firecrawl_cloud`: the Firecrawl API, with the server's key pool; spends credits.
  - `tavily_cloud`: the Tavily API, with a key pool; scrape, map, search; spends credits.
  - `exa_cloud`: the Exa API, with a key pool; scrape, search; spends dollars.
  - `tinyfish_cloud`: the TinyFish API, with a key pool; scrape, search; spends dollars past its free allowance.
- The request body's `providers` lists who may run it, comma separated, in order:
  - omitted: `DEFAULT_PROVIDERS`, `firecrawl,crawl4ai,firecrawl_cloud` by default
  - only listed providers run it; a failure moves it to the next listed one
  - `provider_fallback: true` tries every other provider after them

## Deployment

```
 Client apps                     Server host                         Self-hosted machines
+----------------------+        +---------------------------+       +---------------------+
| Any HTTP client      |  HTTP  | scraper_manager           |  WS   | VM: Firecrawl       |
| (your app, scripts)  |------->|  - job API                |<------| + worker_shell      |
+----------------------+        |  - FC API key pool        |       +---------------------+
                                |    (Fc1, Fc2, ...)        |  WS   +---------------------+
                                |  - worker websocket       |<------| PC: Firecrawl       |
                                |  - dashboard              |       | + Crawl4AI          |
                                |  - Postgres (Docker)      |       | + worker_shell      |
                                +---------------------------+       +---------------------+
```

- Clients are any apps that call the HTTP API with a client key. They are not scraping workers.
- Scraping workers are the machines on the right; each runs Firecrawl, Crawl4AI, or both.
- `scraper_manager/deployment/deploy.sh` deploys the server to `DEPLOY_HOST` as a systemd service.
- `scraper_manager` also ships as an image, `ghcr.io/lumirank/scraper-manager`, run next to a Postgres container.

## Components

- **Clients**
  - Send scrape jobs to `scraper_manager` over HTTP.
  - Authenticate with an API key.
- **scraper_manager**
  - Accepts jobs, stores them, and returns results.
  - Runs each request on the first listed provider that supports it and can take it now; a failure moves it to the next.
  - Knows availability from worker hellos and heartbeats, the self-hosted URL, and the pool keys.
  - Caches successful scrape, map, and search replies in Postgres; workers and providers keep no cache for it.
  - Holds a pool of API keys per cloud provider, each key with an optional credit limit.
  - Accepts websocket connections from workers and sends each job to a worker that runs its provider.
  - Holds a list of outbound proxies, such as residential ones; an admin assigns 1 to a worker.
    - The server sends it with `config_set`, then `docker_up`.
  - A scrape or map can bring its own proxy, or name a saved one; `crawl4ai` jobs carry it, `firecrawl` skips the request.
  - Serves a dashboard behind username and password login.
  - Runs as a systemd service, or in a Docker container: `scraper_manager/docs/docker-guide.md`.
- **worker_shell**
  - Runs the providers in its `PROVIDERS` setting on its machine: Firecrawl, Crawl4AI, or both.
  - Opens an outbound websocket to `scraper_manager`; its hello lists its providers.
  - Queues received jobs, runs each on the local provider it names, and sends back results.
  - Answers server control requests: health status, provider containers up, down, restart, logs, `.env` read and write, worker restart.
  - Ships the `worker-shell` command for install, reinstall, update, status, settings, and provider containers.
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
- Stores calls with their provider, job status, output, errors, logs, worker stats, FC key stats, users, and API keys.
- Tables: `users`, `auth_sessions`, `api_keys`, `provider_keys`, `proxies`, `workers`, `calls`, `call_payloads`, `crawl_jobs`, `response_cache`, `settings`.
- 5 Alembic migrations: `d4a7e9b2c613` creates the schema, `ec491824b8d8` adds the response cache, `b7d2f4a91c36` adds the Tavily, Exa, and TinyFish providers and key limits, `c3e8a5d17f42` adds proxies, `f4b9d2c86a13` adds key deletes.

## Phases

1. Server scrapes through the FC key pool. Users, API keys, Postgres.
2. Server accepts worker websocket connections and dispatches jobs, with the FC key pool as fallback.
3. Providers: Crawl4AI joins Firecrawl; routes drop the `/firecrawl` prefix; `provider` in the body routes.
4. Provider lists: `firecrawl_cloud` splits from `firecrawl`; `providers` lists who may run a request; failover to the next.
5. More cloud providers: Tavily, Exa, TinyFish; credit units and limits per key.

## Repo Layout

- Repo root holds only shared docs, the installer, and the docs site: `CLAUDE.md`, `architecture.md`, `README.md`, `docs/`, `install.sh`, `website/`.
- `docs/architecture.svg`: the architecture diagram `README.md` shows.
  - Standalone: its own styles and a white background, so it reads on light and dark GitHub themes.
  - `website/index.html` holds the same diagram inline, styled by `website/assets/css/site.css`; change both together.
- `docs/brand/`: the logo, as SVG and transparent PNG.
  - `logo-mark`: the square mark alone; PNG 1024 x 1024.
  - `logo`, `logo-dark`: mark and wordmark, for light and dark backgrounds; PNG 1232 x 256.
  - The mark: 4 quarter-circle tiles that meet at 1 point: many providers behind 1 router.
  - `website/assets/logo.svg` is a copy of `logo-mark.svg`; the site uses it as favicon and header mark.
  - `scraper_manager/dashboard/favicon.svg` is a copy too; `icon-192.png` and `apple-touch-icon.png` come from it.
- `website/` holds the landing page and docs site: static HTML, CSS, and JS, no build step.
  - `.github/workflows/website.yml` publishes it to GitHub Pages.
  - It is not a uv project; it has only `README.md` beside its pages.
- `install.sh` installs, updates, or removes the manager or a worker on 1 machine, with Docker or Native (systemd):
  - Docker: the part's `docker-compose.example.yml` with the published image; asks only the required `.env` keys
  - Native: git sparse checkout of the part into `/opt/scraper-router`, then a systemd service it writes itself
  - interactive by default; options answer prompts, and `--yes` asks nothing
  - it uses no `deployment/` script and no `worker_shell/install.sh`
  - `update` and `remove` detect installs: Docker by the container's compose folder, Native by the systemd unit's `WorkingDirectory`
    - Docker with no container: `--dir`, then the default folder, when its `docker-compose.yml` uses the published image
  - `update` dumps the manager database to `backups/` first; a Native worker updates through `worker-shell update`
  - `remove` keeps `.env` and data unless told to delete them; it renames `docker-compose.yml` to `.bak`, so detection skips the folder
- `.github/workflows/` holds CI; GitHub reads workflows only from the repo root.
- `.github/workflows/scraper-manager-tests.yml` and `worker-shell-tests.yml` lint and test a part, on a push to `main` or a pull request that touches it.
- `.github/workflows/release.yml` creates the project's GitHub Release on a `v*` tag:
  - `.github/scripts/release_notes.sh` checks the version, `X.Y.Z` or `X.Y.Z-rc.N`, and prints its section of the root `CHANGELOG.md`
  - an `-rc.N` tag creates a pre-release
  - the image workflows run on their own tags, `scraper-manager-v*` and `worker-shell-v*`, with their own versions
- Each part is a standalone uv project in its own folder.
- `scraper_manager/` keeps its own `CLAUDE.md` and `architecture.md` for its internals; worker_shell internals live in this file.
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
                                                    job.provider picks the client
                                                       |                     |
                                                FirecrawlClient        Crawl4aiClient
                                                       |                     |
                                          Firecrawl (profile firecrawl)  Crawl4AI (profile crawl4ai)
                                          scrape: /v2/scrape             scrape: POST /crawl
                                          map: /v2/map                   map: DomainMapper, docker compose exec
scraper_manager <--fetch_result, map_result-- ServerConnection <-- Outbox

scraper_manager --docker_up, ...--> ServerConnection --> ControlHandler --> containers (docker compose --profile ...)
scraper_manager <--docker_up_result-- ServerConnection <-- Outbox <-----------+
```

### Modules

All under `worker_shell/src/`; they install as package `worker_shell`.

- `config.py`
  - `Settings` reads env vars and `worker_shell/.env`.
  - `SERVER_WS_URL` defaults to `ws://127.0.0.1:8060/ws/worker` when empty or unset.
- `protocol.py`
  - Protocol v7 message names, builders, and the job and control request parsers.
  - `Job`: `job_id`, `url`, `options`, `type` (`fetch` or `map`), `provider`, `screenshot_quality`, `proxy`.
  - `hello` carries `providers`.
  - `job_result` and `job_rejected` build `<type>_result` and `<type>_rejected`.
  - `fit_job_result` swaps a job result over the server's message limit for a failed one.
  - `ControlRequest`: `type`, `request_id`, and request fields with defaults.
- `screenshots.py`
  - `to_jpeg`: turns a base64 PNG into a JPEG with Pillow, for a job with `screenshot_quality`.
  - The job handler runs it in a thread, 1 at a time.
- `proxies.py`
  - `JobProxy`: the proxy of 1 job; `hide` removes its login from error texts.
  - `dial_url`: checks that a public-only proxy has public addresses, and returns the checked one.
- `queue_service.py`
  - `QueueService`: in-memory `asyncio.Queue` with `QUEUE_CAPACITY` slots.
  - `QUEUE_CONCURRENCY` consumer tasks call the job handler.
  - `enqueue` returns `accepted`, `queue_full`, or `duplicate`.
  - Holds `fetch` and `map` jobs together.
  - Tracks queued and running `job_id`s to block duplicates, across both job types.
  - Logs a handler exception and keeps the consumer alive.
- `providers/`
  - `__init__.py`: `PROVIDERS` registry: compose service, URL key, tag key, job types, required keys per provider.
    - `parse_providers` checks `PROVIDERS`; `enabled` reads it leniently; `health_url` per provider.
  - `base.py`: `ScrapeOutcome`, the result every client returns.
  - `firecrawl.py`: `FirecrawlClient`
    - `scrape` POSTs `{**options, "url": url}` to `FIRECRAWL_URL` + `FIRECRAWL_SCRAPE_PATH`; result data is the response `data`.
    - `map` POSTs the same body to `FIRECRAWL_URL` + `FIRECRAWL_MAP_PATH`; result data is `{"links": [...]}`.
  - `crawl4ai.py`: `Crawl4aiClient`
    - `scrape` POSTs `{**options, "urls": [url]}` to `CRAWL4AI_URL/crawl`, with `CRAWL4AI_API_TOKEN` as Bearer.
    - Result data is `results[0]`, trimmed by `trim_result` to the fields the server reads.
    - A result with `success: false` fails with its `error_message`; a 4xx with `detail`.
    - `run_with_proxy` runs a job with its own proxy, through a script in the container; the login goes on stdin.
    - Health: `GET /health`, no token.
    - `map` runs `crawl4ai_map_script.py` in the Crawl4AI container through `docker compose exec`, script on stdin.
      - The Crawl4AI HTTP API has no map route; the image holds the `crawl4ai` package.
      - `timeout` ends the scan inside the container; no URLs found is a failure.
      - It needs the container on the worker's machine; `CRAWL4AI_URL` does not affect it.
      - The scan's cache goes to a temporary folder in the container, removed after the scan.
  - `crawl4ai_map_script.py`: `DomainMapper` scan of 1 domain; prints `{"links": [...]}` or `{"error": ...}`.
    - `PublicOnlyLoop` refuses connections to private addresses, on every host and redirect.
    - `use_proxy` sends the scan through `CRAWL4AI_UPSTREAM_PROXY`; its address may be private.
    - `build_links` keeps URLs on the site, drops repeats, and applies `limit`.
    - `add_page_info` reads title and meta description of those links; 10 pages at once, for at most 60 seconds or 80% of the timeout; the rest stay `null`.
  - `crawl4ai_scrape_script.py`: 1 scrape with its own proxy and browser.
    - It calls the Crawl4AI server's own `/crawl` handler behind a new `PinningProxy`, which refuses private addresses.
    - It needs the container on the worker's machine, as map does.
  - Every client has `run(job_type, url, options)`, `base_url`, `health_url`; never raises on HTTP or transport errors.
- `connection.py`
  - `ServerConnection.run_forever`: connect, send `hello`, read frames, reconnect on loss.
  - Backoff doubles from `RECONNECT_MIN_SECONDS` to `RECONNECT_MAX_SECONDS`, with jitter.
  - Each `fetch` and `map` goes to `QueueService.enqueue`; a refusal sends `<type>_rejected`.
  - A job whose provider is not enabled, or does not run its type, gets `<type>_rejected` with `invalid`.
  - Each control request goes to `ControlHandler.dispatch`.
  - An unknown `type` gets an `unsupported` reply.
  - `Outbox`: FIFO of outgoing messages; a message leaves only after a successful send.
  - The message limit comes from `X-Max-Message-Bytes` in the handshake reply; 16 MiB without it.
- `control.py`
  - `ControlHandler`: runs each control request in its own task and puts `<type>_result` on the outbox.
  - Docker calls run in a thread; the websocket and jobs keep running.
  - `docker_up`, `docker_down`, `docker_restart` hold 1 lock; a second one gets `busy`.
  - `docker_up` and `docker_restart` poll every enabled provider API until `timeout_seconds`.
  - `docker_up` and `docker_restart` apply a changed proxy; it leaves `pending_restart`.
  - `worker_status` gathers every `health` check, queue and job counts, connection state, and `providers` state.
  - `config_get` and `config_set` read and write `.env` through `envfile`; secrets go out masked.
  - Settings, checks, and `pending_restart` use `envfile.read_effective`: `.env` with env vars on top.
  - `config_set` logs a warning for keys an env var overrides.
  - `config_set` with `restart` and `worker_restart` call the restarter after the reply.
- `health.py`
  - Host, Docker, and settings facts: `system_info`, `docker_info`, `service_info`, `config_info`.
  - `build_checks`: named pass or fail checks, 1 `<provider>_api` per provider; `worker_status` and `worker-shell status` share them.
  - `config_info`: `CRAWL4AI_API_TOKEN` counts as required with `crawl4ai` enabled.
- `app.py`
  - Builds the parts and runs them.
  - `build_clients`: 1 client per provider in `PROVIDERS`.
  - Job handler: the job's provider client runs it, then puts `<type>_result` on the outbox.
  - With `service.restarts_on_exit`, a restart request sends the outbox for up to 10 seconds, then exits.
  - systemd `Restart=always` or the container `restart: unless-stopped` starts it again.
  - Writes connection state and job counts to `.state/status.json`.
- `status.py`
  - `StatusFile`: atomic JSON writes of worker state.
  - `read_status`: returns the file only while its process lives.
- `manage.py`
  - `worker-shell` CLI: `install`, `reinstall`, `update`, `uninstall`, `status`, `config`, `set`, `start`, `stop`, `restart`, `docker`, `logs`, `run`.
  - `docker [status|up|down|restart]` manages the provider containers; `logs --provider NAME` shows 1 provider API log.
  - `config`, `status`, `docker` show `.env` with env vars on top; `set` warns for keys an env var overrides.
  - `run` starts the worker; systemd calls it.
- `envfile.py`
  - Reads and edits `.env` in place, keeping comments.
  - `read_effective`: `.env` and `.env.example` keys, each env var value over the file value, as `Settings` loads them.
  - `env_overrides`: keys set as env vars; their `.env` value has no effect.
  - Maps short names like `api_key` and `server_address` to `.env` keys.
  - `proxy_settings`: 1 `proxy` value becomes `PROXY_URL`, `PROXY_SERVER`, `PROXY_USERNAME`, and `PROXY_PASSWORD`.
  - `to_ws_url`: `https://h:p` becomes `wss://h:p/ws/worker`.
- `service.py`
  - Reads the service state; runs `systemctl` start, stop, restart, and uninstall through `sudo`.
  - `restarts_on_exit`: `INVOCATION_ID` from systemd, or `WORKER_RESTART_ON_EXIT=true` from the image.
- `containers.py`
  - Runs `docker compose` on `worker_shell/docker-compose.yml`, with 1 `--profile` per provider in `PROVIDERS`.
  - `down` and `restart` pass every provider profile, so a disabled provider stops too.
  - `stack_state`: state, health, and status per compose service; `missing` when no container exists.
  - Overall state: `running`, `partial`, `stopped`, or `unknown`.
  - `up`, `down`, `restart`; `up` can pull images first.
  - `capture=True` keeps compose output off the terminal, for control requests.
  - `logs`: last lines of 1 compose service.

### Boot

- `install.sh` installs everything:
  - uv and `uv sync`
  - `.env` settings, through `worker-shell set`
  - provider containers, through `worker-shell docker up --pull`
  - `/etc/systemd/system/worker-shell.service`, enabled and started
  - `/usr/local/bin/worker-shell`, a wrapper for `.venv/bin/worker-shell`
- `worker-shell install` and `reinstall` run `install.sh`.
- The unit starts after `docker.service` and `network-online.target`.
- `ExecStartPre` runs `worker-shell docker up --no-wait`; `ExecStart` runs `worker-shell run`.
- `Restart=always` restarts the worker after a crash.

### Container

- `worker_shell/Dockerfile` builds the worker image:
  - `python:3.12-slim`, with the Docker CLI and Compose plugin from `docker:27.5.1-cli`
  - dependencies through `uv sync --frozen --no-dev`; the package installs editable, so `PROJECT_DIR` is `/app`
  - `WORKER_RESTART_ON_EXIT=true`
- `worker_shell/compose.worker.yml` runs it, project `worker_shell_worker`:
  - `network_mode: host`, so `localhost` reaches Firecrawl `3002` and Crawl4AI `11235`
  - mounts `/var/run/docker.sock`; the worker drives the host Docker
  - mounts `./.env` at `/app/.env`; `config_set` writes the host file
  - `restart: unless-stopped`
- `docker-entrypoint.sh` runs `worker-shell docker up --no-wait`, then `worker-shell run`.
  - No `/app/.env`: it copies `/app/.env.example` there first.
  - `/app/.env` as a folder, from a missing host file: it exits with an error.
- Without `.env` or env vars, the image still runs on defaults:
  - worker keys: `Settings` defaults in `config.py`; only `WORKER_API_KEY` has none
  - provider keys: `${KEY:-default}` in `docker-compose.yml`
  - `PROVIDER_AUTOSTART=false` skips the provider start.
- The providers stay in `docker-compose.yml`, outside the worker project; `docker_down` leaves the worker running.
- `docker-compose.yml` sets `name: worker_shell`; the host and the container manage the same provider containers.
- Socket access gives the container root on the host Docker.
- `.github/workflows/worker-shell-image.yml` publishes the image to `ghcr.io/lumirank/worker-shell`:
  - runs on a `worker-shell-v*` tag, or by hand
  - an `-rc.N` tag pushes no `latest` or `X.Y`
  - builds `linux/amd64` and `linux/arm64`; logs in with `GITHUB_TOKEN`
- `worker_shell/docker-compose.example.yml` runs the published image on a host without the repo:
  - `environment:` holds `SERVER_WS_URL`, `WORKER_API_KEY`, `WORKER_ID`, `PROVIDERS`, `CRAWL4AI_API_TOKEN`; secrets come from `.env` beside it
  - other keys use the image defaults: `Settings` and the provider compose `${KEY:-default}`
  - lists every `.env.example` key as `${KEY:-default}`, the same defaults as the image
  - its entrypoint copies `/app/.env.example` to `/app/.env` when missing, for image tags before that entrypoint change
- `worker_shell/docs/docker-guide.md` covers build, compose with the published image, and publish.

### State

- Settings live in `worker_shell/.env`, mode `600`.
- Queue and outbox live in memory only.
- A process restart drops queued jobs and unsent results.
- A disconnect keeps both; jobs keep running and results go out after reconnect.
- `config_set` writes `.env`; new values apply on the next worker start.

### Providers

- `worker_shell/docker-compose.yml` holds every provider; each service sits in its provider's profile.
  - `PROVIDERS` in `.env` picks the profiles; `firecrawl` by default.
  - Plain `docker compose up -d` starts nothing; `worker-shell docker up` passes the profiles.
- 1 outbound proxy serves every provider and job of a worker, except a job with its own proxy; HTTP proxies only.
  - Firecrawl reads `PROXY_SERVER`, `PROXY_USERNAME`, `PROXY_PASSWORD`.
  - Crawl4AI reads `CRAWL4AI_UPSTREAM_PROXY`, set from `PROXY_URL`.
  - Crawl4AI asks the proxy for an IP address, not a hostname.

### Firecrawl

- Profile `firecrawl`; prebuilt Firecrawl images:
  - `api`: `ghcr.io/firecrawl/firecrawl:${FIRECRAWL_TAG}`, default `2.11.895`
  - `playwright-service`: `ghcr.io/firecrawl/playwright-service`, pinned by digest in `FIRECRAWL_PLAYWRIGHT_IMAGE`
  - `nuq-postgres`: `ghcr.io/firecrawl/nuq-postgres`, pinned by digest in `FIRECRAWL_POSTGRES_IMAGE`
  - `redis`, `rabbitmq`
- Upstream tags `playwright-service` and `nuq-postgres` only as `latest`; the digests match API `2.11.895`.
- API binds to `127.0.0.1:${FIRECRAWL_PORT}`; no auth (`USE_DB_AUTHENTICATION=false`).
- `restart: unless-stopped` brings Firecrawl back on boot.
- `FIRECRAWL_TAG` pins the API image; change all 3 Firecrawl images together.

### Crawl4AI

- Profile `crawl4ai`; service `crawl4ai` from the official image `unclecode/crawl4ai:${CRAWL4AI_TAG}`, default `0.9.6`.
- Binds to `127.0.0.1:${CRAWL4AI_PORT}`, default `11235`; `shm_size: 1g` for Chromium.
- `CRAWL4AI_API_TOKEN` is required:
  - without it the server binds to loopback inside the container, and the port stays closed
  - every route but `GET /health` needs it as Bearer
  - both installers generate one when `crawl4ai` is enabled
- The image ships its own healthcheck; `restart: unless-stopped` brings it back on boot.
- Runs `fetch` and `map` jobs; map uses the image's `crawl4ai` package, 0.8.7 or later.
