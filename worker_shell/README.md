# worker_shell

Worker that runs next to a self-hosted Firecrawl and takes scrape and map jobs from `scraper_manager` over websocket.

- Ships the `worker-shell` command to install, update, check, and configure the worker.
- The server controls the worker over the websocket: health status, Firecrawl containers, `.env` settings, restart.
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
  - Pulls Firecrawl images, starts them, and waits for the API.
  - Writes `/etc/systemd/system/worker-shell.service`, then enables and starts it.
  - Writes the `/usr/local/bin/worker-shell` command, a wrapper for `.venv/bin/worker-shell`.
  - Prints `worker-shell status`.
- Run it as root or as a normal user.
  - A normal user: it calls `sudo` for the service and the command.
  - The service runs as the user who ran `install.sh`.
- `--no-service` skips the service and the command.
- `worker-shell install` and `reinstall` run `install.sh`.
- On boot the service runs `docker compose up -d`, then `worker-shell run`.

## Run in Docker

- Needs only Docker with Compose v2; no uv, Python, or systemd on the host.
- Full guide: [`docs/docker-guide.md`](./docs/docker-guide.md).
  - Build from the repo: `make container-set ARGS="api_key=KEY"`, then `make container-up`.
  - Published image: `ghcr.io/lumirank/worker-shell`, with compose or `docker run`; no repo checkout.
    - Compose template: `docker-compose.example.yml`; settings in `environment:`.
  - Publish: push a `worker-shell-v*` tag; [`../.github/workflows/worker-shell-image.yml`](../.github/workflows/worker-shell-image.yml) builds and pushes.
- Inside the container, `worker-shell docker`, `config`, `status`, and `logs --firecrawl` work; `start`, `stop`, `restart`, `install` need systemd.
- The container uses the host network and the host hostname as the default `WORKER_ID`.
- The container mounts `/var/run/docker.sock`: it has root access to the host Docker.
- Use either the systemd service or the container on 1 machine, never both.

## Commands

| Task                           | Command                                     |
| ------------------------------ | ------------------------------------------- |
| Install, start on boot         | `worker-shell install [key=value ...]`      |
| Remove and install again       | `worker-shell reinstall [key=value ...]`    |
| Pull code and images, restart  | `worker-shell update`                       |
| Remove service, stop Firecrawl | `worker-shell uninstall`                    |
| Service, connection, Firecrawl | `worker-shell status`                       |
| Show settings                  | `worker-shell config`                       |
| Change settings, restart       | `worker-shell set key=value [key=value ...]` |
| Start, stop, restart service   | `worker-shell start` / `stop` / `restart`   |
| Worker logs                    | `worker-shell logs [-f]`                    |
| Firecrawl API logs             | `worker-shell logs --firecrawl [-f]`        |
| Firecrawl container state      | `worker-shell docker [--json]`              |
| Start Firecrawl containers     | `worker-shell docker up [--pull]`           |
| Stop Firecrawl containers      | `worker-shell docker down`                  |
| Restart Firecrawl containers   | `worker-shell docker restart`               |
| Run worker in foreground       | `worker-shell run`                          |

- `worker-shell key=value` is short for `worker-shell set key=value`.
- `key= value`, split by the shell, also works.
- `update` runs `git pull --ff-only`; skip it with `--no-pull`.
- `uninstall` keeps `.env`.
- `docker` shows each compose service: state, health, status.
  - A service without a container shows as `missing`.
  - Exit code: `0` when all containers run, `3` otherwise.
  - `--json` prints the state for scripts.
- `docker up` waits for the Firecrawl API; skip with `--no-wait`, change with `--timeout`.
- `docker down` leaves the worker service running; its jobs fail until `docker up`.
- Without systemd: `./install.sh --no-service`, then `make start`.

## Jobs

| Job     | Firecrawl endpoint | Reply                                  |
| ------- | ------------------ | -------------------------------------- |
| `fetch` | `/v2/scrape`       | `fetch_result` or `fetch_rejected`     |
| `map`   | `/v2/map`          | `map_result` or `map_rejected`         |

- Both job types share 1 queue, `QUEUE_CAPACITY`, and `QUEUE_CONCURRENCY`.
- `FIRECRAWL_SCRAPE_PATH` and `FIRECRAWL_MAP_PATH` set the endpoints.
- Job counts in `status` and `worker_status` cover both types.

## Server Control

- The server sends control requests over the websocket; the worker replies with `<type>_result`.

| Request          | Action                                        |
| ---------------- | --------------------------------------------- |
| `worker_status`  | All health checks and the full worker state   |
| `docker_status`  | State of each Firecrawl container             |
| `docker_up`      | `docker compose up -d`, then wait for the API |
| `docker_down`    | `docker compose down`                         |
| `docker_restart` | Down, then up, then wait for the API          |
| `docker_logs`    | Last log lines of 1 compose service           |
| `config_get`     | Read `.env` with env vars on top, secrets masked |
| `config_set`     | Write `.env`; optional restart after reply    |
| `worker_restart` | Exit after reply; systemd or Docker restarts  |

- Fields and replies: [`../docs/websocket_protocol.md`](../docs/websocket_protocol.md), section "Control Requests".
- `worker-shell docker` runs the same container actions from the shell.
- `worker_restart` and `config_set` restart need the systemd service or the worker container.
- `worker_status` checks: config, config applied, Docker, containers, Firecrawl API, disk, memory, queue, optional test scrape.
- `worker-shell status` prints the same checks, except config applied and queue.

## Settings

| Name                       | `.env` key          | Note                                          |
| -------------------------- | ------------------- | --------------------------------------------- |
| `api_key`                  | `WORKER_API_KEY`    | Issued from the dashboard                     |
| `server_address`, `server` | `SERVER_WS_URL`     | `https://h:p` becomes `wss://h:p/ws/worker`; default `ws://127.0.0.1:8060/ws/worker` |
| `worker_id`, `name`        | `WORKER_ID`         | Empty uses the hostname                       |
| `concurrency`              | `QUEUE_CONCURRENCY` | Jobs sent to Firecrawl at once                |
| `queue_capacity`           | `QUEUE_CAPACITY`    | Max queued jobs, default `4`                  |
| `firecrawl_port`           | `FIRECRAWL_PORT`    | Also sets `FIRECRAWL_URL`                     |
| `firecrawl_tag`            | `FIRECRAWL_TAG`     | Firecrawl API image tag, default `2.11.895`   |
| `log_level`                | `LOG_LEVEL`         | `DEBUG`, `INFO`, `WARNING`, `ERROR`           |

- Any key in `.env.example` also works, e.g. `worker-shell set reconnect_max_seconds=30`.
- An env var beats the `.env` value for the same key.
  - `config`, `status`, and `config_get` show the env var value.
  - `set` and `config_set` still write `.env`; `set` prints a warning for such keys.
- `FIRECRAWL_PLAYWRIGHT_IMAGE` and `FIRECRAWL_POSTGRES_IMAGE` pin the other 2 Firecrawl images by digest.
- Upgrade Firecrawl: set all 3 image settings together, then `worker-shell docker up --pull`.
- `status` and `config` mask the API key.

## Development

| Task           | Command       |
| -------------- | ------------- |
| Full install   | `make setup`  |
| Start all      | `make start`  |
| Run worker     | `make client` |
| Status         | `make status` |
| Firecrawl up   | `make up`     |
| Firecrawl logs | `make logs`   |
| Firecrawl down | `make down`   |
| Tests          | `make test`   |
| Lint           | `make lint`   |
| Format         | `make format` |
| All targets    | `make help`   |

- Check Firecrawl by hand: `curl -s -X POST localhost:3002/v2/scrape -H 'Content-Type: application/json' -d '{"url":"https://example.com"}'`
- Check map by hand: `curl -s -X POST localhost:3002/v2/map -H 'Content-Type: application/json' -d '{"url":"https://example.com","limit":10}'`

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
