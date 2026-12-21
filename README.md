<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/brand/logo-dark.svg">
    <img src="./docs/brand/logo.svg" alt="Scraper Router" width="360">
  </picture>
</p>

# Scraper Router

Open-source scraper router. Your apps call 1 API; the server routes each request to the scraper provider the body names.

- Providers:
  - [Firecrawl](https://github.com/firecrawl/firecrawl): scrape, map, search, crawl; self-hosted workers first, the Firecrawl API key pool as fallback.
  - [Crawl4AI](https://github.com/unclecode/crawl4ai): scrape; runs on self-hosted workers only.
- 1 API with its own client keys; `provider` in the body picks the scraper, `firecrawl` by default.
- The reply has the same shape whichever provider ran the request.
- Web dashboard: users, keys, Firecrawl key pool, workers, call log.
- 1-line installer for the server or a worker, with Docker or systemd.
- Design and internals: [`architecture.md`](./architecture.md).
- Docs site with the full API reference: [`website/`](./website).

![Scraper Router architecture: client apps call scraper_manager; workers run Firecrawl, Crawl4AI, or both; Firecrawl falls back to a self-hosted Firecrawl, then the Firecrawl API key pool](./docs/architecture.svg)

- 1: Connected workers run each job on the provider it names: Firecrawl, Crawl4AI, or both per machine.
- 2: A self-hosted Firecrawl runs a Firecrawl request when no worker took it.
- 3: The Firecrawl API key pool runs a Firecrawl request on any failure, or for features self-hosted lacks.

## Contents

- [Requirements](#requirements)
- [Download and Install](#download-and-install)
- [First Steps](#first-steps)
- [Use the API](#use-the-api)
- [Add a Worker](#add-a-worker)
- [Server Settings](#server-settings)
- [Update and Uninstall](#update-and-uninstall)
- [Development](#development)
- [License](#license)

## Requirements

| Install        | Needs                                                              |
| -------------- | ------------------------------------------------------------------ |
| Server, Docker | Linux, Docker with Compose v2                                      |
| Server, Native | Linux, systemd, Docker with Compose v2, Python 3.12 or later       |
| Worker, Docker | Linux, Docker with Compose v2                                      |
| Worker, Native | Linux, systemd, Docker with Compose v2; uv is installed if missing |

- Firecrawl needs at least 1 of: a Firecrawl API key, a self-hosted Firecrawl, a worker.
- Crawl4AI needs a worker that runs it.
- A worker machine runs the providers in its `PROVIDERS` setting; the worker starts their containers.

## Download and Install

### Installer

```bash
curl -fsSL https://raw.githubusercontent.com/lumirank/scraper-router/main/install.sh | bash
```

- Or clone, then run it:

```bash
git clone https://github.com/lumirank/scraper-router.git
cd scraper-router
./install.sh
```

- The installer asks 2 questions first:
  - What to install: `manager` (server, dashboard, Postgres) or `worker` (worker_shell with Firecrawl, Crawl4AI, or both).
  - How to run it: `Docker` (published image) or `Native` (systemd service from a repo clone).
- Menus: up and down arrows move, Enter selects; a digit picks that option.
- Yes or no: left and right arrows toggle, `y` or `n` answers, Enter accepts.
- Text prompts show their default in `( )`; Enter takes it.
- `NO_COLOR=1` or `TERM=dumb` gives plain numbered prompts.
- It uses `sudo` for folders under `/opt` and for service files only.
- A re-run keeps the current `.env` values as defaults.

| Install        | Folder                 | Asks for                                                                      |
| -------------- | ---------------------- | ----------------------------------------------------------------------------- |
| manager Docker | `/opt/scraper-manager` | image tag, `POSTGRES_PASSWORD`, `FIRECRAWL_API_KEYS`, HTTPS, port, admin user |
| manager Native | `/opt/scraper-router`  | `FIRECRAWL_API_KEYS`, HTTPS, port, `SERVER_HOST`, admin user                  |
| worker Docker  | `/opt/worker-shell`    | image tag, server address, worker API key, worker name, providers             |
| worker Native  | `/opt/scraper-router`  | server address, worker API key, worker name, providers                        |

- Docker: writes `docker-compose.yml` and `.env` (mode `600`), then runs `docker compose pull` and `up -d`.
- Native: git sparse checkout of the part, then a systemd service that starts on boot and restarts after a crash.
- Manager: an empty `POSTGRES_PASSWORD` answer generates one.
- Worker: `https://host:port` becomes `wss://host:port/ws/worker`; the installer waits for each provider API.
- Worker with `crawl4ai`: the installer generates `CRAWL4AI_API_TOKEN`.

### Installer Options

```bash
./install.sh --manager --docker --yes --firecrawl-keys fc-key-1,fc-key-2
SCRAPER_ADMIN_PASSWORD='a-strong-password' ./install.sh --manager --native --yes --https
curl -fsSL https://raw.githubusercontent.com/lumirank/scraper-router/main/install.sh \
  | SCRAPER_WORKER_API_KEY=sf_xxx bash -s -- --worker --docker --yes --server https://scraper.example.com
```

| Option                   | Answers                                                     |
| ------------------------ | ----------------------------------------------------------- |
| `--manager`, `--worker`  | what to install                                             |
| `--docker`, `--native`   | how to run it                                               |
| `-y`, `--yes`            | no prompts; options not given take their defaults           |
| `--dir PATH`             | install folder                                              |
| `--version TAG`          | image version, Docker only; `latest` by default             |
| `--ref REF`              | git branch or tag, `main` by default                        |
| `--firecrawl-keys KEYS`  | manager: Firecrawl API keys, comma separated                |
| `--https`, `--no-https`  | manager: `AUTH_COOKIE_SECURE`                               |
| `--port PORT`            | manager: `SERVER_PORT`                                      |
| `--host ADDRESS`         | manager, native only: `SERVER_HOST`                         |
| `--db-password VALUE`    | manager, Docker only: `POSTGRES_PASSWORD`                   |
| `--admin-user NAME`      | manager: admin username, `admin` by default                 |
| `--admin-password VALUE` | manager: admin password; creates the account with no prompt |
| `--no-admin`             | manager: skip the admin account                             |
| `--server URL`           | worker: manager address                                     |
| `--api-key KEY`          | worker: `WORKER_API_KEY`                                    |
| `--worker-name NAME`     | worker: `WORKER_ID`, hostname by default                    |
| `--providers LIST`       | worker: `PROVIDERS`, `firecrawl` by default                 |

- Each option answers its question; the installer asks only the rest.
- `--yes` needs `--manager` or `--worker`, and `--docker` or `--native`.
  - A worker needs `--server` and a worker API key.
  - It skips the admin account unless an admin password is given.
- Options show in the process list; pass secrets as env vars instead:
  - `SCRAPER_DB_PASSWORD`, `SCRAPER_ADMIN_PASSWORD`, `SCRAPER_WORKER_API_KEY`
- The output masks secrets.
- A re-run keeps the saved database password; `--db-password` then has no effect.
- `./install.sh --help` lists every option.

| Env var    | Sets                                                                |
| ---------- | ------------------------------------------------------------------- |
| `REPO_URL` | repo to clone, `https://github.com/lumirank/scraper-router.git`     |
| `REPO_REF` | branch or tag, `main` by default; `--ref` sets it too               |
| `RAW_URL`  | where Docker installs download the compose and `.env.example` files |

### Docker Without the Installer

Server:

```bash
mkdir scraper-manager && cd scraper-manager
curl -fsSLo docker-compose.yml https://raw.githubusercontent.com/lumirank/scraper-router/main/scraper_manager/docker-compose.example.yml
curl -fsSLo .env https://raw.githubusercontent.com/lumirank/scraper-router/main/scraper_manager/.env.example
# Edit .env: APP_DEBUG=false, FIRECRAWL_API_KEYS, POSTGRES_PASSWORD, AUTH_COOKIE_SECURE=true behind HTTPS
docker compose up -d --wait
docker compose exec server python main.py --create-user admin
```

- The server listens on `127.0.0.1:8060`; put a reverse proxy with TLS in front.
- Full guide: [`scraper_manager/docs/docker-guide.md`](./scraper_manager/docs/docker-guide.md).

Worker:

```bash
mkdir worker-shell && cd worker-shell
curl -fsSLo docker-compose.yml https://raw.githubusercontent.com/lumirank/scraper-router/main/worker_shell/docker-compose.example.yml
printf 'WORKER_API_KEY=sf_xxx\nSERVER_WS_URL=wss://scraper.example.com/ws/worker\nPROVIDERS=firecrawl,crawl4ai\nCRAWL4AI_API_TOKEN=%s\n' "$(openssl rand -hex 32)" > .env
chmod 600 .env
docker compose up -d
```

- Full guide: [`worker_shell/docs/docker-guide.md`](./worker_shell/docs/docker-guide.md).

### Images

| Image                              | Tags                                    |
| ---------------------------------- | --------------------------------------- |
| `ghcr.io/lumirank/scraper-manager` | `latest`, `0.1.0`, `0.1`, `sha-<short>` |
| `ghcr.io/lumirank/worker-shell`    | `latest`, `0.1.0`, `0.1`, `sha-<short>` |

- Pin a full version, such as `0.1.0`, in production.

## First Steps

1. Open the dashboard at the server URL, `http://127.0.0.1:8060` by default, and sign in.
2. Firecrawl keys tab: check the pool keys and their credits.
3. Access keys tab: create a key of kind `client` for each app.
4. Send a request with that key; the Calls tab shows it.
5. Optional: create a key of kind `worker`, then [add a worker](#add-a-worker).

- Add a dashboard user later:
  - Docker: `docker compose exec server python main.py --create-user NAME`
  - Native: `make create-user USERNAME=NAME` in `scraper_manager/`

## Use the API

```bash
BASE=http://127.0.0.1:8060
KEY=sc_xxx

curl -s -X POST $BASE/scrape -H "Authorization: Bearer $KEY" \
  -H 'content-type: application/json' \
  -d '{"url": "https://example.com", "formats": ["markdown"]}'

curl -s -X POST $BASE/scrape -H "Authorization: Bearer $KEY" \
  -H 'content-type: application/json' \
  -d '{"url": "https://example.com", "provider": "crawl4ai", "formats": ["markdown", "links"]}'

curl -s -X POST $BASE/map -H "Authorization: Bearer $KEY" \
  -H 'content-type: application/json' -d '{"url": "https://example.com", "limit": 100}'

curl -s -X POST $BASE/search -H "Authorization: Bearer $KEY" \
  -H 'content-type: application/json' -d '{"query": "web scraping", "limit": 5}'

curl -s -X POST $BASE/crawl -H "Authorization: Bearer $KEY" \
  -H 'content-type: application/json' -d '{"url": "https://example.com", "limit": 10}'
```

| Route                    | What it does                              | Providers             |
| ------------------------ | ----------------------------------------- | --------------------- |
| `POST /scrape`           | Scrape 1 page                             | `firecrawl`, `crawl4ai` |
| `POST /map`              | List the URLs of a site                   | `firecrawl`           |
| `POST /search`           | Search the web; optionally scrape results | `firecrawl`           |
| `POST /crawl`            | Start a crawl; returns a `job_id`         | `firecrawl`           |
| `GET /crawl/{job_id}`    | Crawl progress and pages                  | `firecrawl`           |
| `DELETE /crawl/{job_id}` | Cancel a crawl                            | `firecrawl`           |
| `GET /client/me`         | Check a client key                        |                       |
| `GET /health`            | 200 when the database answers             |                       |

- Auth: `Authorization: Bearer <client key>` or `X-API-Key: <client key>`.
- Request and reply fields are snake_case; an unknown field gets `422`.
- `provider`: `firecrawl` (default) or `crawl4ai`; the reply names it too.
- `crawl4ai` takes every scrape field except `headers` and format `json`; else `400 provider_unsupported`.
- `crawl4ai` with no worker that runs it: `503 no_provider_worker`.
- The reply has the same shape whichever provider ran the request.
- Guide with every field: [`scraper_manager/docs/api-guide.md`](./scraper_manager/docs/api-guide.md).
- Full reference: [`scraper_manager/docs/api-reference.md`](./scraper_manager/docs/api-reference.md).
- A running server serves Swagger at `/docs` and the schema at `/openapi.json`.
- Postman collection: [`scraper_manager/docs/postman/`](./scraper_manager/docs/postman).

## Add a Worker

- Run the installer on a machine with Docker and pick `worker`; it needs the server address and a worker key.
- Pick the providers it runs: `firecrawl`, `crawl4ai`, or both.
- The worker connects out to the server; it needs no open inbound port.
- A native install adds the `worker-shell` command:

| Task                           | Command                                       |
| ------------------------------ | --------------------------------------------- |
| Service, connection, providers | `worker-shell status`                         |
| Show settings                  | `worker-shell config`                         |
| Change settings, restart       | `worker-shell set key=value [key=value ...]`  |
| Start, stop, restart service   | `worker-shell start` / `stop` / `restart`     |
| Worker logs                    | `worker-shell logs [-f]`                      |
| Provider API logs              | `worker-shell logs --provider NAME [-f]`      |
| Provider container state       | `worker-shell docker [--json]`                |
| Start, stop, restart providers | `worker-shell docker up` / `down` / `restart` |
| Pull code and images, restart  | `worker-shell update`                         |
| Remove service, stop providers | `worker-shell uninstall`                      |

| Setting                    | `.env` key          | Note                                        |
| -------------------------- | ------------------- | ------------------------------------------- |
| `api_key`                  | `WORKER_API_KEY`    | Worker key from the dashboard               |
| `server_address`, `server` | `SERVER_WS_URL`     | `https://h:p` becomes `wss://h:p/ws/worker` |
| `worker_id`, `name`        | `WORKER_ID`         | Empty uses the hostname                     |
| `providers`                | `PROVIDERS`         | `firecrawl`, `crawl4ai`, or both            |
| `concurrency`              | `QUEUE_CONCURRENCY` | Jobs run at once, over every provider       |
| `queue_capacity`           | `QUEUE_CAPACITY`    | Max queued jobs, default `4`                |
| `firecrawl_port`           | `FIRECRAWL_PORT`    | Also sets `FIRECRAWL_URL`                   |
| `firecrawl_tag`            | `FIRECRAWL_TAG`     | Firecrawl API image tag                     |
| `crawl4ai_token`           | `CRAWL4AI_API_TOKEN`| Required with `crawl4ai`                    |
| `crawl4ai_port`            | `CRAWL4AI_PORT`     | Also sets `CRAWL4AI_URL`                    |
| `crawl4ai_tag`             | `CRAWL4AI_TAG`      | `unclecode/crawl4ai` image tag              |
| `log_level`                | `LOG_LEVEL`         | `DEBUG`, `INFO`, `WARNING`, `ERROR`         |

- Example: `worker-shell set concurrency=4 name=home-pc providers=firecrawl,crawl4ai`.
- In Docker, set the same keys in `.env` beside the compose file, then run `docker compose up -d`.
- Every command and key: [`worker_shell/README.md`](./worker_shell/README.md).

## Server Settings

- The server reads `.env` in its folder; [`scraper_manager/.env.example`](./scraper_manager/.env.example) lists every key with a comment.
- Restart the server after a change.

| Key                                 | Default                        | What it sets                                        |
| ----------------------------------- | ------------------------------ | --------------------------------------------------- |
| `PUBLIC_URL`                        | `http://127.0.0.1:8060`        | URL clients and Swagger use                         |
| `SERVER_HOST`, `SERVER_PORT`        | `127.0.0.1`, `8060`            | Address the API listens on                          |
| `APP_DEBUG`                         | `true`                         | Debug mode; `false` in production                   |
| `DB_URL`                            | local Postgres container       | Postgres connection URL                             |
| `AUTH_SESSION_TTL_HOURS`            | `168`                          | Hours a dashboard login lasts                       |
| `AUTH_COOKIE_SECURE`                | `false`                        | `true` behind HTTPS                                 |
| `FIRECRAWL_API_KEYS`                | empty                          | Pool keys, comma separated                          |
| `FIRECRAWL_BASE_URL`                | `https://api.firecrawl.dev/v2` | Firecrawl API root                                  |
| `SELF_HOSTED_FIRECRAWL_URL`         | empty                          | Self-hosted Firecrawl tried first                   |
| `SELF_HOSTED_FIRECRAWL_API_KEY`     | empty                          | Its bearer key, when its auth is on                 |
| `SELF_HOSTED_UNSUPPORTED`           | `json,screenshot,search`       | Firecrawl operations and formats sent to the pool   |
| `WORKER_MAX_FAILURES`               | `3`                            | Failed jobs in a row before a worker cools down     |
| `WORKER_COOLDOWN_SECONDS`           | `60`                           | Cooldown length                                     |
| `WORKER_HEARTBEAT_SECONDS`          | `15`                           | Seconds between worker health checks; `0` turns off |
| `RESPONSE_RETENTION_DAYS`           | `0`                            | Days call payloads stay; `0` keeps them             |
| `FIRECRAWL_CREDITS_CHECK_SECONDS`   | `900`                          | Seconds between pool credit checks; `0` turns off   |
| `PROXY_KEY_WAIT_SECONDS`            | `30`                           | Wait for a rate limited key before `429`            |
| `FIRECRAWL_DEFAULT_TIMEOUT_SECONDS` | `315`                          | Request timeout when the body sets no `timeout_ms`  |

- Docker installs set `DB_URL`, `SERVER_HOST`, and `SERVER_PORT` in the compose file; `POSTGRES_PASSWORD` goes in `.env`.

## Update and Uninstall

| Install        | Update                                                      | Remove                                         |
| -------------- | ----------------------------------------------------------- | ---------------------------------------------- |
| Server, Docker | `docker compose pull server && docker compose up -d --wait` | `docker compose down`                          |
| Server, Native | re-run `./install.sh --manager --native`; it offers `git pull` | `sudo systemctl disable --now scraper_manager` |
| Worker, Docker | `docker compose pull && docker compose up -d`               | `docker compose down`                          |
| Worker, Native | `worker-shell update`                                       | `worker-shell uninstall`                       |

- Server data lives in `data/postgres` in the server folder; `docker compose down` keeps it.
- `worker-shell uninstall` keeps `.env`.

## Development

- Each part is a standalone project: [`scraper_manager/`](./scraper_manager) (server) and [`worker_shell/`](./worker_shell) (worker).
- Run `make`, `uv`, and `docker compose` from the part's folder; `make help` lists every target.
- Setup and commands: [`scraper_manager/README.md`](./scraper_manager/README.md), [`worker_shell/README.md`](./worker_shell/README.md).
- Websocket messages between them: [`docs/websocket_protocol.md`](./docs/websocket_protocol.md).
- Landing page and docs site: [`website/`](./website); preview and publish steps in [`website/README.md`](./website/README.md).
- A `scraper-manager-v*` or `worker-shell-v*` tag builds and pushes the image to GHCR.
- Issues and pull requests are welcome; run the part's `make lint` and `make test` before you open one.

## License

[MIT](./LICENSE)
