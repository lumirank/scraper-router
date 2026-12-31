# worker_shell

Worker that runs scraper providers on its machine and takes jobs from `scraper_manager` over websocket.

- Providers, picked with `PROVIDERS` in `.env`:
  - `firecrawl`: self-hosted Firecrawl; runs `fetch` (scrape) and `map` jobs.
  - `crawl4ai`: Crawl4AI server, official image `unclecode/crawl4ai`; runs `fetch` and `map` jobs.
- Each provider is a compose profile in `docker-compose.yml`; the worker starts only the enabled ones.
- Ships the `worker-shell` command to install, update, check, and configure the worker.
- The server controls the worker over the websocket: health status, provider containers, `.env` settings, restart.
- Starts on boot through a systemd service, or runs in a Docker container.

## Requirements

- Linux with systemd
- Docker with Compose v2; the login user must be in the `docker` group
- [uv](https://docs.astral.sh/uv/); `install.sh` installs it when missing
- root, or `sudo` rights for the systemd service

## Install

Run from `worker_shell/`:

```sh
./install.sh api_key=KEY
```

- Or with make: `make setup ARGS="api_key=KEY"`
- The server address defaults to `ws://127.0.0.1:8060/ws/worker`.
  - Another server: add `server_address=https://host:port`.
- `install.sh` runs these steps:
  - Checks Linux, Docker, Compose v2, Docker access, and systemd.
  - Installs uv when missing, then runs `uv sync`.
  - Creates `.env` from `.env.example` and writes the given settings.
  - Prompts for the API key when `.env` lacks it.
  - Prompts for the server address when `.env` has it empty.
  - Prompts for providers on a terminal, unless `providers=` is given.
  - With `crawl4ai` and no `CRAWL4AI_API_TOKEN`: generates one.
  - Pulls the provider images, starts them, and waits for each API.
  - Writes `/etc/systemd/system/worker-shell.service`, then enables and starts it.
  - Writes the `/usr/local/bin/worker-shell` command, a wrapper for `.venv/bin/worker-shell`.
  - Prints `worker-shell status`.
- Run it as root or as a normal user.
  - A normal user: it calls `sudo` for the service and the command.
  - The service runs as the user who ran `install.sh`.
- `--no-service` skips the service and the command.
- `worker-shell install` and `reinstall` run `install.sh`.
- On boot the service runs `worker-shell docker up --no-wait`, then `worker-shell run`.
- Example with both providers: `./install.sh api_key=KEY providers=firecrawl,crawl4ai`.

## Run in Docker

- Needs only Docker with Compose v2; no uv, Python, or systemd on the host.
- Full guide: [`docs/docker-guide.md`](./docs/docker-guide.md).
  - Build from the repo: `make container-set ARGS="api_key=KEY"`, then `make container-up`.
  - Published image: `ghcr.io/lumirank/worker-shell`, with compose or `docker run`; no repo checkout.
    - Compose template: `docker-compose.example.yml`; settings in `environment:`.
  - Publish: push a `worker-shell-v*` tag; [`../.github/workflows/worker-shell-image.yml`](../.github/workflows/worker-shell-image.yml) builds and pushes.
- Inside the container, `worker-shell docker`, `config`, `status`, and `logs --provider NAME` work; `start`, `stop`, `restart`, `install` need systemd.
- The container uses the host network and the host hostname as the default `WORKER_ID`.
- The container mounts `/var/run/docker.sock`: it has root access to the host Docker.
- Use either the systemd service or the container on 1 machine, never both.

## Commands

| Task                           | Command                                     |
| ------------------------------ | ------------------------------------------- |
| Install, start on boot         | `worker-shell install [key=value ...]`      |
| Remove and install again       | `worker-shell reinstall [key=value ...]`    |
| Pull code and images, restart  | `worker-shell update`                       |
| Remove service, stop providers | `worker-shell uninstall`                    |
| Service, connection, providers | `worker-shell status`                       |
| Show settings                  | `worker-shell config`                       |
| Change settings, restart       | `worker-shell set key=value [key=value ...]` |
| Start, stop, restart service   | `worker-shell start` / `stop` / `restart`   |
| Worker logs                    | `worker-shell logs [-f]`                    |
| Provider API logs              | `worker-shell logs --provider NAME [-f]`    |
| Provider container state       | `worker-shell docker [--json]`              |
| Start provider containers      | `worker-shell docker up [--pull]`           |
| Stop provider containers       | `worker-shell docker down`                  |
| Restart provider containers    | `worker-shell docker restart`               |
| Run worker in foreground       | `worker-shell run`                          |

- `worker-shell key=value` is short for `worker-shell set key=value`.
- `key= value`, split by the shell, also works.
- `update` runs `git pull --ff-only`; skip it with `--no-pull`.
- `uninstall` keeps `.env`.
- `docker` shows each compose service of the enabled providers: state, health, status.
  - A service without a container shows as `missing`.
  - Exit code: `0` when all containers run, `3` otherwise.
  - `--json` prints the state for scripts.
- Every `docker` action passes 1 `--profile` per provider in `PROVIDERS`.
  - Plain `docker compose up -d` starts nothing; every service sits in a profile.
- `docker up` waits for each provider API; skip with `--no-wait`, change with `--timeout`.
- `docker down` stops every provider, enabled or not; the worker service keeps running, its jobs fail until `docker up`.
- Without systemd: `./install.sh --no-service`, then `make start`.

## Jobs

| Job     | Provider    | Endpoint          | Reply                              |
| ------- | ----------- | ----------------- | ---------------------------------- |
| `fetch` | `firecrawl` | `POST /v2/scrape` | `fetch_result` or `fetch_rejected` |
| `map`   | `firecrawl` | `POST /v2/map`    | `map_result` or `map_rejected`     |
| `fetch` | `crawl4ai`  | `POST /crawl`     | `fetch_result` or `fetch_rejected` |
| `map`   | `crawl4ai`  | `DomainMapper`    | `map_result` or `map_rejected`     |

- Each job names its `provider`; `options` pass through as that provider's request body.
- A job for a provider not in `PROVIDERS` gets `<type>_rejected` with reason `invalid`.
- `crawl4ai`: the worker sets `urls` to the job URL and sends `CRAWL4AI_API_TOKEN` as Bearer.
  - Result `data`: the first entry of the `/crawl` reply `results`, with only the fields the server reads.
  - A result with `success: false` fails the job with its `error_message`.
- `crawl4ai` map: the worker runs `src/providers/crawl4ai_map_script.py` in the Crawl4AI container with `docker compose exec`.
  - The image holds the `crawl4ai` package; `CRAWL4AI_TAG` is 0.8.7 or later.
  - The container runs on the worker's machine; the worker user reaches Docker.
  - The scan connects to public addresses only.
  - No URLs found fails the job.
- A `crawl4ai` job with `screenshot_quality` gets its PNG screenshot turned into a JPEG.
- The `crawl4ai` service mounts an empty `update_image_dimensions.js` from a compose `configs` entry, so images keep the size the page gives them.
- A job result over the server's message limit goes out as a failed result with the size in `error`.
- Every job type shares 1 queue, `QUEUE_CAPACITY`, and `QUEUE_CONCURRENCY`.
- `FIRECRAWL_SCRAPE_PATH` and `FIRECRAWL_MAP_PATH` set the Firecrawl endpoints.
- Job counts in `status` and `worker_status` cover every type.

## Server Control

- The server sends control requests over the websocket; the worker replies with `<type>_result`.

| Request          | Action                                        |
| ---------------- | --------------------------------------------- |
| `worker_status`  | All health checks and the full worker state   |
| `docker_status`  | State of each provider container              |
| `docker_up`      | `docker compose up -d`, then wait for the APIs |
| `docker_down`    | `docker compose down`, every provider         |
| `docker_restart` | Down, then up, then wait for the APIs         |
| `docker_logs`    | Last log lines of 1 compose service           |
| `config_get`     | Read `.env` with env vars on top, secrets masked |
| `config_set`     | Write `.env`; optional restart after reply    |
| `worker_restart` | Exit after reply; systemd or Docker restarts  |

- Fields and replies: [`../docs/websocket_protocol.md`](../docs/websocket_protocol.md), section "Control Requests".
- `worker-shell docker` runs the same container actions from the shell.
- `worker_restart` and `config_set` restart need the systemd service or the worker container.
- `worker_status` checks: config, config applied, Docker, containers, 1 `<provider>_api` per provider, disk, memory, queue, optional test scrape on every provider.
- `worker-shell status` prints the same checks, except config applied and queue.

## Settings

| Name                       | `.env` key          | Note                                          |
| -------------------------- | ------------------- | --------------------------------------------- |
| `api_key`                  | `WORKER_API_KEY`    | Issued from the dashboard                     |
| `server_address`, `server` | `SERVER_WS_URL`     | `https://h:p` becomes `wss://h:p/ws/worker`; default `ws://127.0.0.1:8060/ws/worker` |
| `worker_id`, `name`        | `WORKER_ID`         | Empty uses the hostname                       |
| `providers`                | `PROVIDERS`         | `firecrawl`, `crawl4ai`, or both; default `firecrawl` |
| `concurrency`              | `QUEUE_CONCURRENCY` | Jobs run at once, over every provider         |
| `queue_capacity`           | `QUEUE_CAPACITY`    | Max queued jobs, default `4`                  |
| `firecrawl_port`           | `FIRECRAWL_PORT`    | Also sets `FIRECRAWL_URL`                     |
| `firecrawl_tag`            | `FIRECRAWL_TAG`     | Firecrawl API image tag, default `2.11.895`   |
| `crawl4ai_token`           | `CRAWL4AI_API_TOKEN`| Bearer token; required with `crawl4ai`        |
| `crawl4ai_port`            | `CRAWL4AI_PORT`     | Also sets `CRAWL4AI_URL`; default `11235`     |
| `crawl4ai_tag`             | `CRAWL4AI_TAG`      | `unclecode/crawl4ai` image tag, default `0.9.6` |
| `proxy`                    | `PROXY_URL`         | `http://user:pass@host:port`; also sets `PROXY_SERVER`, `PROXY_USERNAME`, `PROXY_PASSWORD`; empty uses none |
| `log_level`                | `LOG_LEVEL`         | `DEBUG`, `INFO`, `WARNING`, `ERROR`           |

- Any key in `.env.example` also works, e.g. `worker-shell set reconnect_max_seconds=30`.
- An env var beats the `.env` value for the same key.
  - `config`, `status`, and `config_get` show the env var value.
  - `set` and `config_set` still write `.env`; `set` prints a warning for such keys.
- `FIRECRAWL_PLAYWRIGHT_IMAGE` and `FIRECRAWL_POSTGRES_IMAGE` pin the other 2 Firecrawl images by digest.
- Upgrade Firecrawl: set all 3 image settings together, then `worker-shell docker up --pull`.
- Crawl4AI without a token binds to loopback inside its container; its port stays closed.
- Upgrade Crawl4AI: set `CRAWL4AI_TAG`, then `worker-shell docker up --pull`.
- `worker-shell set 'proxy=http://user:pass@host:port'` sends every scrape and map through 1 proxy, such as a residential one.
  - `worker-shell docker up` applies it; a systemd worker does this on the restart `set` triggers.
  - HTTP proxies only; they carry http and https pages.
  - Percent-encode special characters in the login; `'` and `\` are refused.
  - Crawl4AI asks the proxy for an IP address, not a hostname; check that your proxy accepts this.
  - A proxy assigned on the dashboard replaces this one.
- A `crawl4ai` job can bring its own proxy; it replaces the worker's proxy for that job.
  - Such a scrape starts its own browser in the Crawl4AI container, which adds a few seconds.
  - It needs the Crawl4AI container on this machine, as map does.
- `status` and `config` mask the API key, `CRAWL4AI_API_TOKEN`, `PROXY_URL`, and `PROXY_PASSWORD`.

## Development

| Task           | Command       |
| -------------- | ------------- |
| Full install   | `make setup`  |
| Start all      | `make start`  |
| Run worker     | `make client` |
| Status         | `make status` |
| Providers up   | `make up`     |
| Provider logs  | `make logs PROVIDER=crawl4ai` |
| Providers down | `make down`   |
| Tests          | `make test`   |
| Lint           | `make lint`   |
| Format         | `make format` |
| All targets    | `make help`   |

- Check Firecrawl by hand: `curl -s -X POST localhost:3002/v2/scrape -H 'Content-Type: application/json' -d '{"url":"https://example.com"}'`
- Check map by hand: `curl -s -X POST localhost:3002/v2/map -H 'Content-Type: application/json' -d '{"url":"https://example.com","limit":10}'`
- Check Crawl4AI by hand: `curl -s -X POST localhost:11235/crawl -H "Authorization: Bearer $CRAWL4AI_API_TOKEN" -H 'Content-Type: application/json' -d '{"urls":["https://example.com"]}'`

## Layout

- Source: `src/`, imported as `worker_shell`.
- Tests: `tests/`.
- Bootstrap: `install.sh`.
- Container: `Dockerfile`, `docker-entrypoint.sh`, `compose.worker.yml`.
- Published image compose template: `docker-compose.example.yml`.
- Docker guide: `docs/docker-guide.md`.
- Runtime status: `.state/status.json`, written by the worker.

## Docs

- Design: [`../architecture.md`](../architecture.md), section "worker_shell Internals"
- Protocol: [`../docs/websocket_protocol.md`](../docs/websocket_protocol.md)
- Docker: [`docs/docker-guide.md`](./docs/docker-guide.md)
