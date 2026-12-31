<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/brand/logo-dark.svg">
    <img src="./docs/brand/logo.svg" alt="Scraper Router" width="360">
  </picture>
</p>

<p align="center">
  <strong>1 API for all your scraper providers, on your own machines first.</strong>
</p>

<p align="center">
  <a href="https://github.com/lumirank/scraper-router/releases"><img src="https://img.shields.io/github/v/release/lumirank/scraper-router?filter=v*&amp;label=release" alt="Latest release"></a>
  <a href="https://github.com/lumirank/scraper-router/pkgs/container/scraper-manager"><img src="https://img.shields.io/github/v/tag/lumirank/scraper-router?filter=scraper-manager-v*&amp;label=scraper-manager&amp;logo=docker&amp;logoColor=white&amp;color=2496ED" alt="scraper-manager image version"></a>
  <a href="https://github.com/lumirank/scraper-router/pkgs/container/worker-shell"><img src="https://img.shields.io/github/v/tag/lumirank/scraper-router?filter=worker-shell-v*&amp;label=worker-shell&amp;logo=docker&amp;logoColor=white&amp;color=2496ED" alt="worker-shell image version"></a>
  <img src="https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&amp;logoColor=white" alt="Python 3.12+">
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT license"></a>
</p>

<p align="center">
  <a href="https://github.com/lumirank/scraper-router/actions/workflows/scraper-manager-tests.yml"><img src="https://img.shields.io/github/actions/workflow/status/lumirank/scraper-router/scraper-manager-tests.yml?label=manager%20tests" alt="manager tests"></a>
  <a href="https://github.com/lumirank/scraper-router/actions/workflows/worker-shell-tests.yml"><img src="https://img.shields.io/github/actions/workflow/status/lumirank/scraper-router/worker-shell-tests.yml?label=worker%20tests" alt="worker tests"></a>
  <a href="https://github.com/lumirank/scraper-router/actions/workflows/scraper-manager-image.yml"><img src="https://img.shields.io/github/actions/workflow/status/lumirank/scraper-router/scraper-manager-image.yml?label=manager%20image%20build" alt="manager image build"></a>
  <a href="https://github.com/lumirank/scraper-router/actions/workflows/worker-shell-image.yml"><img src="https://img.shields.io/github/actions/workflow/status/lumirank/scraper-router/worker-shell-image.yml?label=worker%20image%20build" alt="worker image build"></a>
  <a href="https://github.com/lumirank/scraper-router/actions/workflows/website.yml"><img src="https://img.shields.io/github/actions/workflow/status/lumirank/scraper-router/website.yml?label=docs%20site" alt="docs site"></a>
</p>

<p align="center">
  <a href="https://lumirank.github.io/scraper-router/">Docs site</a> ·
  <a href="./scraper_manager/docs/api-guide.md">API guide</a> ·
  <a href="./architecture.md">Architecture</a> ·
  <a href="#quick-start">Quick start</a>
</p>

## What It Is

Scraper Router is an open-source router for scraper providers.
Your apps call 1 API with 1 client key and get 1 reply shape.
The server picks a provider and a machine for each request.

- **Your machines first**: workers on a VM or a home PC run self-hosted providers.
- **Paid API last**: cloud providers run on a pool of API keys, with credit tracking and rate limit handling.
- **Providers today**: [Firecrawl](https://github.com/firecrawl/firecrawl), self-hosted and cloud, and [Crawl4AI](https://github.com/unclecode/crawl4ai).
- **Routing you control**: each request lists its providers in order; a failure moves it to the next one.
- **No inbound ports**: workers connect out to the server, so a machine behind NAT works.
- **Dashboard**: send test requests, manage client keys, worker keys, and the provider key pool, watch live workers, the call log, and metrics.
- **1-line install**: the server or a worker, with Docker or systemd.

## Contents

- [How It Works](#how-it-works)
- [Quick Start](#quick-start)
- [Use the API](#use-the-api)
- [Install](#install)
- [Workers](#workers)
- [Server Settings](#server-settings)
- [Update and Uninstall](#update-and-uninstall)
- [Project Layout](#project-layout)
- [Contributing](#contributing)
- [License](#license)

## How It Works

![Scraper Router architecture: client apps call scraper_manager; workers run Firecrawl, Crawl4AI, or both; a request fails over from firecrawl and crawl4ai to firecrawl_cloud, the Firecrawl API key pool](./docs/architecture.svg)

1. **Route**: the server takes the request's `providers` list, or `DEFAULT_PROVIDERS`, and keeps the providers that support it.
2. **Run**: the first of them that can take it now runs it.
3. **Fail over**: a failure moves the request to the next one.

| Provider | Operations | Runs on | Spends |
| -------- | ---------- | ------- | ------ |
| `firecrawl` | scrape, map, crawl | Firecrawl workers, then your self-hosted Firecrawl | nothing |
| `crawl4ai` | scrape, map | Crawl4AI workers | nothing |
| `firecrawl_cloud` | scrape, map, search, crawl | The Firecrawl API, with a pool key | Firecrawl credits |
| `tavily_cloud` | scrape, map, search | The Tavily API, with a pool key | Tavily credits |
| `exa_cloud` | scrape, search | The Exa API, with a pool key | US dollars |
| `tinyfish_cloud` | scrape, search | The TinyFish API, with a pool key | US dollars, past its free allowance |

- Every field and format each provider takes: [Providers](./scraper_manager/docs/api-guide.md#providers).

## Quick Start

**1. Install the server** on a Linux machine with Docker:

```bash
curl -fsSL https://raw.githubusercontent.com/lumirank/scraper-router/main/install.sh | bash
```

- Pick `manager`, then `Docker`; the installer asks for Firecrawl API keys and an admin user.

**2. Create a client key**: open the dashboard at `http://127.0.0.1:8060`, sign in, then Access keys, kind `client`.

**3. Send a request**:

```bash
curl -s -X POST http://127.0.0.1:8060/scrape \
  -H "Authorization: Bearer sc_your_client_key" \
  -H 'content-type: application/json' \
  -d '{"url": "https://example.com"}'
```

```json
{
  "success": true,
  "call_id": 1,
  "provider": "firecrawl_cloud",
  "served_by": "cloud_api",
  "served_by_instance_id": "0b6e5a52-6b3e-4f3a-9d0c-2f1e8c7a9b10",
  "cached_at": null,
  "data": {"markdown": "# Example Domain ...", "metadata": {"status_code": 200}}
}
```

**4. Optional**: create a key of kind `worker`, then [add a worker](#workers) to scrape on your own machines.

## Use the API

### Routes

| Route | What it does | Providers |
| ----- | ------------ | --------- |
| `POST /scrape` | Scrape 1 page | every provider |
| `POST /map` | List the URLs of a site | `firecrawl`, `crawl4ai`, `firecrawl_cloud`, `tavily_cloud` |
| `POST /search` | Search the web; optionally scrape results | `firecrawl_cloud`, `tavily_cloud`, `exa_cloud`, `tinyfish_cloud` |
| `POST /crawl` | Start a crawl; returns a `job_id` | `firecrawl`, `firecrawl_cloud` |
| `GET /crawl/{job_id}` | Crawl progress and pages | The provider that started it |
| `DELETE /crawl/{job_id}` | Cancel a crawl | The provider that started it |
| `GET /client/me` | Check a client key | |
| `GET /health` | 200 when the database answers | |

- Auth: `Authorization: Bearer <client key>` or `X-API-Key: <client key>`.
- Fields are snake_case; an unknown field or enum value gets `422`.
- Every reply has the same shape, whichever provider ran it.

### Providers List

`providers` in the request body lists who may run it, comma separated, in order:

| `providers` | Tried, in order |
| ----------- | --------------- |
| omitted | `DEFAULT_PROVIDERS`: `firecrawl,crawl4ai,firecrawl_cloud` by default |
| `"crawl4ai,firecrawl_cloud"` | `crawl4ai`, then `firecrawl_cloud` |
| `"crawl4ai"` | `crawl4ai` only |

- Only listed providers run the request, unless `"provider_fallback": true` is set.
  - It then tries every other provider after the listed ones; that can spend credits or dollars.
- A listed provider that does not support the request is skipped; none left: `400 provider_unsupported`.
- None can take it now: `503 no_provider_available`.
- A failure moves it to the next listed provider; `400 provider_rejected` ends it.
- The reply names who ran it: `provider`, `served_by`, and `served_by_instance_id` (worker name, self-hosted host, or pool key id).

### Proxy per Request

- `/scrape` and `/map` take 1 proxy for the request:
  - `"proxy": "user:pass@host:port"`
  - `"proxy": {"url": "host:port", "username": "user", "password": "pass"}`
  - `"proxy_id": "..."`: a proxy saved on the dashboard; Copy id on the Proxies tab
- Crawl4AI workers use it, in place of the worker's own proxy.
- `firecrawl` skips the request; `_cloud` providers ignore the proxy.
- An address in `proxy` must be public; a saved proxy can be private.

### Cache

- Successful scrape, map, and search replies stay in Postgres and serve the same request again until the TTL.
- A cached reply has `"served_by": "cache"` and `cached_at`; it spends no credits.
- `"ignore_cache": true` runs the request now and replaces the cached reply.
- TTL: `CACHE_TTL_SECONDS`, 1 hour by default; the dashboard Settings page changes it.
- The dashboard Cache page lists entries, shows stats, and invalidates them.

### Examples

```bash
BASE=http://127.0.0.1:8060
KEY=sc_your_client_key
H=(-H "Authorization: Bearer $KEY" -H 'content-type: application/json')

# Scrape: Crawl4AI first, then the Firecrawl API
curl -s -X POST $BASE/scrape "${H[@]}" \
  -d '{"url": "https://example.com", "providers": "crawl4ai,firecrawl_cloud", "formats": ["markdown", "links"]}'

# Scrape: Crawl4AI only
curl -s -X POST $BASE/scrape "${H[@]}" \
  -d '{"url": "https://example.com", "providers": "crawl4ai"}'

# Map, search, crawl
curl -s -X POST $BASE/map "${H[@]}" -d '{"url": "https://example.com", "limit": 100}'
curl -s -X POST $BASE/search "${H[@]}" -d '{"query": "web scraping", "limit": 5}'
curl -s -X POST $BASE/crawl "${H[@]}" -d '{"url": "https://example.com", "limit": 10}'
```

### API Docs

| Doc | What it holds |
| --- | ------------- |
| [API guide](./scraper_manager/docs/api-guide.md) | Routing, every field, enum value, and error code |
| [API reference](./scraper_manager/docs/api-reference.md) | Every route, generated from the code |
| [Docs site](https://lumirank.github.io/scraper-router/docs/api.html) | The same, with cURL, Python, and Node.js examples |
| [Postman collection](./scraper_manager/docs/postman) | 1 request per route |
| `/docs`, `/openapi.json` | Swagger and the schema, on a running server |

## Install

### Requirements

| Install | Needs |
| ------- | ----- |
| Server, Docker | Linux, Docker with Compose v2 |
| Server, Native | Linux, systemd, Docker with Compose v2, Python 3.12 or later |
| Worker, Docker | Linux, Docker with Compose v2 |
| Worker, Native | Linux, systemd, Docker with Compose v2; uv is installed if missing |

- Firecrawl needs at least 1 of: a Firecrawl API key, a self-hosted Firecrawl, a worker.
- Crawl4AI needs a worker that runs it.

### Installer

```bash
curl -fsSL https://raw.githubusercontent.com/lumirank/scraper-router/main/install.sh | bash
```

- Or clone first: `git clone https://github.com/lumirank/scraper-router.git && cd scraper-router && ./install.sh`.
- It asks what to do first: `Install`, `Update`, or `Remove`.
- `Install` then asks 2 questions:
  - What to install: `manager` (server, dashboard, Postgres) or `worker` (worker_shell with Firecrawl, Crawl4AI, or both).
  - How to run it: `Docker` (published image) or `Native` (systemd service from a repo clone).
- It uses `sudo` for folders under `/opt` and for service files only.
- `Install` over an existing install offers to update it; answer No to change its settings.
  - The current `.env` values are the defaults.
- Update and remove: [Update and Uninstall](#update-and-uninstall).

| Install | Folder | Asks for |
| ------- | ------ | -------- |
| manager Docker | `/opt/scraper-manager` | image tag, `POSTGRES_PASSWORD`, HTTPS, port, admin user |
| manager Native | `/opt/scraper-router` | HTTPS, port, `SERVER_HOST`, admin user |
| worker Docker | `/opt/worker-shell` | image tag, server address, worker API key, worker name, providers |
| worker Native | `/opt/scraper-router` | server address, worker API key, worker name, providers |

- Docker: writes `docker-compose.yml` and `.env` (mode `600`), then runs `docker compose pull` and `up -d`.
- Native: git sparse checkout of the part, then a systemd service that starts on boot and restarts after a crash.
- Manager: an empty `POSTGRES_PASSWORD` answer generates one.
- Worker: `https://host:port` becomes `wss://host:port/ws/worker`; the installer waits for each provider API.
- Worker with `crawl4ai`: the installer generates `CRAWL4AI_API_TOKEN`.

<details>
<summary><strong>Installer prompts and options</strong></summary>

- Menus: up and down arrows move, Enter selects; a digit picks that option.
- Yes or no: left and right arrows toggle, `y` or `n` answers, Enter accepts.
- Text prompts show their default in `( )`; Enter takes it.
- `NO_COLOR=1` or `TERM=dumb` gives plain numbered prompts.

```bash
./install.sh update
./install.sh remove --worker
./install.sh --manager --docker --yes
SCRAPER_ADMIN_PASSWORD='a-strong-password' ./install.sh --manager --native --yes --https
curl -fsSL https://raw.githubusercontent.com/lumirank/scraper-router/main/install.sh \
  | SCRAPER_WORKER_API_KEY=sf_xxx bash -s -- --worker --docker --yes --server https://scraper.example.com
```

| Option | Answers |
| ------ | ------- |
| `install`, `update`, `remove` | what to do; `install` with `--manager`, `--worker`, or `--yes` |
| `--manager`, `--worker` | what to install; for `update` and `remove`, which one |
| `--docker`, `--native` | how to run it; for `update` and `remove`, which one |
| `--all` | update, remove: every installation found |
| `--no-backup` | update: skip the database backup |
| `--delete-data` | remove: also delete the database and `.env` |
| `-y`, `--yes` | no prompts; options not given take their defaults |
| `--dir PATH` | install folder |
| `--version TAG` | image version, Docker only; `latest` by default |
| `--ref REF` | git branch or tag, `main` by default |
| `--https`, `--no-https` | manager: `AUTH_COOKIE_SECURE` |
| `--port PORT` | manager: `SERVER_PORT` |
| `--host ADDRESS` | manager, native only: `SERVER_HOST` |
| `--db-password VALUE` | manager, Docker only: `POSTGRES_PASSWORD` |
| `--admin-user NAME` | manager: admin username, `admin` by default |
| `--admin-password VALUE` | manager: admin password; creates the account with no prompt |
| `--no-admin` | manager: skip the admin account |
| `--server URL` | worker: manager address |
| `--api-key KEY` | worker: `WORKER_API_KEY` |
| `--worker-name NAME` | worker: `WORKER_ID`, hostname by default |
| `--providers LIST` | worker: `PROVIDERS`, `firecrawl,crawl4ai` by default |

- Each option answers its question; the installer asks only the rest.
- `--yes` with `install` needs `--manager` or `--worker`, and `--docker` or `--native`.
  - A worker needs `--server` and a worker API key.
  - It skips the admin account unless an admin password is given.
- Options show in the process list; pass secrets as env vars instead:
  - `SCRAPER_DB_PASSWORD`, `SCRAPER_ADMIN_PASSWORD`, `SCRAPER_WORKER_API_KEY`
- The output masks secrets.
- A re-run keeps the saved database password; `--db-password` then has no effect.
- `./install.sh --help` lists every option.

| Env var | Sets |
| ------- | ---- |
| `REPO_URL` | repo to clone, `https://github.com/lumirank/scraper-router.git` |
| `REPO_REF` | branch or tag, `main` by default; `--ref` sets it too |
| `RAW_URL` | where Docker installs download the compose and `.env.example` files |

</details>

<details>
<summary><strong>Docker without the installer</strong></summary>

Server:

```bash
mkdir scraper-manager && cd scraper-manager
curl -fsSLo docker-compose.yml https://raw.githubusercontent.com/lumirank/scraper-router/main/scraper_manager/docker-compose.example.yml
curl -fsSLo .env https://raw.githubusercontent.com/lumirank/scraper-router/main/scraper_manager/.env.example
# Edit .env: APP_DEBUG=false, POSTGRES_PASSWORD, AUTH_COOKIE_SECURE=true behind HTTPS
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

</details>

### Images

| Image | Tags |
| ----- | ---- |
| `ghcr.io/lumirank/scraper-manager` | `latest`, `0.1.0`, `0.1`, `sha-<short>` |
| `ghcr.io/lumirank/worker-shell` | `latest`, `0.1.0`, `0.1`, `sha-<short>` |

- Pin a full version, such as `0.1.0`, in production.

### After Install

1. Open the dashboard at the server URL, `http://127.0.0.1:8060` by default, and sign in.
2. Provider keys tab: add a key for each cloud provider, such as `firecrawl_cloud`, set a credit limit, and check its credits.
3. Access keys tab: create a key of kind `client` for each app.
4. Send a request with that key; the Calls tab shows it.
5. Optional: [set a proxy](#worker-proxy) for a worker, such as a residential one.

- Add a dashboard user later:
  - Docker: `docker compose exec server python main.py --create-user NAME`
  - Native: `make create-user USERNAME=NAME` in `scraper_manager/`

## Workers

- Run the installer on a machine with Docker and pick `worker`; it needs the server address and a worker key.
- Pick the providers it runs: `firecrawl`, `crawl4ai`, or both; the worker starts their containers.
- The worker connects out to the server; it needs no open inbound port.
- The server sends a job only to a worker with that provider's API up at its last heartbeat.

<details>
<summary><strong>The <code>worker-shell</code> command</strong> (native install)</summary>

| Task | Command |
| ---- | ------- |
| Service, connection, providers | `worker-shell status` |
| Show settings | `worker-shell config` |
| Change settings, restart | `worker-shell set key=value [key=value ...]` |
| Start, stop, restart service | `worker-shell start` / `stop` / `restart` |
| Worker logs | `worker-shell logs [-f]` |
| Provider API logs | `worker-shell logs --provider NAME [-f]` |
| Provider container state | `worker-shell docker [--json]` |
| Start, stop, restart providers | `worker-shell docker up` / `down` / `restart` |
| Pull code and images, restart | `worker-shell update` |
| Remove service, stop providers | `worker-shell uninstall` |

</details>

<details>
<summary><strong>Worker settings</strong></summary>

| Setting | `.env` key | Note |
| ------- | ---------- | ---- |
| `api_key` | `WORKER_API_KEY` | Worker key from the dashboard |
| `server_address`, `server` | `SERVER_WS_URL` | `https://h:p` becomes `wss://h:p/ws/worker` |
| `worker_id`, `name` | `WORKER_ID` | Empty uses the hostname |
| `providers` | `PROVIDERS` | `firecrawl`, `crawl4ai`, or both |
| `concurrency` | `QUEUE_CONCURRENCY` | Jobs run at once, over every provider |
| `queue_capacity` | `QUEUE_CAPACITY` | Max queued jobs, default `4` |
| `firecrawl_port` | `FIRECRAWL_PORT` | Also sets `FIRECRAWL_URL` |
| `firecrawl_tag` | `FIRECRAWL_TAG` | Firecrawl API image tag |
| `crawl4ai_token` | `CRAWL4AI_API_TOKEN` | Required with `crawl4ai` |
| `crawl4ai_port` | `CRAWL4AI_PORT` | Also sets `CRAWL4AI_URL` |
| `crawl4ai_tag` | `CRAWL4AI_TAG` | `unclecode/crawl4ai` image tag |
| `proxy` | `PROXY_URL` | `http://user:pass@host:port`; empty uses none |
| `log_level` | `LOG_LEVEL` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |

- Example: `worker-shell set concurrency=4 name=home-pc providers=firecrawl,crawl4ai`.
- In Docker, set the same keys in `.env` beside the compose file, then recreate the worker:
  - `cd /opt/worker-shell && docker compose up -d --force-recreate worker`
  - `docker compose restart` keeps the old values.
  - Set the proxy on the dashboard instead; it needs no key in `.env`.
  - Details: [`worker_shell/docs/docker-guide.md`](./worker_shell/docs/docker-guide.md#change-settings).

</details>

- Every command and key: [`worker_shell/README.md`](./worker_shell/README.md).

### Worker Proxy

1. Proxies tab: add a proxy with its name and address, `user:pass@host:port`.
2. Servers tab: click Details and output on a worker, pick the proxy, and click Apply.

- Every scrape and map of that worker goes through the proxy; each worker has 1 proxy at a time.
- Running jobs get up to 5 minutes to finish; then the provider containers restart. New jobs wait.
- An offline worker gets its proxy when it connects.
- HTTP proxies only; they carry http and https pages.
- Crawl4AI asks the proxy for an IP address, not a hostname; check that your proxy accepts this.
- Cached replies from before the change stay until they expire.
- Without the dashboard, on a native install: `worker-shell set 'proxy=http://user:pass@host:port'`.

## Server Settings

- The server reads `.env` in its folder; [`scraper_manager/.env.example`](./scraper_manager/.env.example) lists every key with a comment.
- Apply a `.env` change:
  - Docker: `cd /opt/scraper-manager && docker compose up -d --force-recreate server`
  - Native: `sudo systemctl restart scraper_manager`
  - Details: [`scraper_manager/docs/docker-guide.md`](./scraper_manager/docs/docker-guide.md#change-settings).
- Docker installs set `DB_URL`, `SERVER_HOST`, and `SERVER_PORT` in the compose file; `POSTGRES_PASSWORD` goes in `.env`.

<details>
<summary><strong>Main keys</strong></summary>

| Key | Default | What it sets |
| --- | ------- | ------------ |
| `PUBLIC_URL` | `http://127.0.0.1:8060` | URL clients and Swagger use |
| `SERVER_HOST`, `SERVER_PORT` | `127.0.0.1`, `8060` | Address the API listens on |
| `APP_DEBUG` | `true` | Debug mode; `false` in production |
| `DB_URL` | local Postgres container | Postgres connection URL |
| `AUTH_SESSION_TTL_HOURS` | `168` | Hours a dashboard login lasts |
| `AUTH_COOKIE_SECURE` | `false` | `true` behind HTTPS |
| `DEFAULT_PROVIDERS` | `firecrawl,crawl4ai,firecrawl_cloud` | Provider list of a request without `providers` |
| `FIRECRAWL_BASE_URL` | `https://api.firecrawl.dev/v2` | Firecrawl API root |
| `SELF_HOSTED_FIRECRAWL_URL` | empty | Self-hosted Firecrawl of provider `firecrawl`, after its workers |
| `SELF_HOSTED_FIRECRAWL_API_KEY` | empty | Its bearer key, when its auth is on |
| `SELF_HOSTED_UNSUPPORTED` | `json,screenshot,search` | Operations and formats provider `firecrawl` does not support |
| `WORKER_MAX_FAILURES` | `3` | Failed jobs in a row before a worker cools down |
| `WORKER_COOLDOWN_SECONDS` | `60` | Cooldown length |
| `WORKER_HEARTBEAT_SECONDS` | `15` | Seconds between worker health checks; `0` turns off |
| `WORKER_MAX_MESSAGE_MB` | `64` | Largest message a worker may send, in MB; a larger job result fails the job |
| `CACHE_TTL_SECONDS` | `3600` | Seconds a cached reply stays fresh, until the dashboard sets a TTL; `0` turns the cache off |
| `RESPONSE_RETENTION_DAYS` | `0` | Days call payloads stay; `0` keeps them |
| `FIRECRAWL_CREDITS_CHECK_SECONDS` | `900` | Seconds between pool credit checks; `0` turns off |
| `PROXY_KEY_WAIT_SECONDS` | `30` | Wait for a rate limited key before `429` |
| `FIRECRAWL_DEFAULT_TIMEOUT_SECONDS` | `315` | Request timeout when the body sets no `timeout_ms` |

</details>

## Update and Uninstall

```bash
curl -fsSL https://raw.githubusercontent.com/lumirank/scraper-router/main/install.sh | bash -s -- update
curl -fsSL https://raw.githubusercontent.com/lumirank/scraper-router/main/install.sh | bash -s -- remove
```

- From a clone: `./install.sh update`, `./install.sh remove`.
- The installer finds what runs on the machine: manager or worker, Docker or Native, in any folder.
  - 1 found: it takes that one.
  - Several found: it asks which one, or all of them.
  - Not found, such as a Docker install with deleted containers: pass `--dir PATH`.

**Update**

- Keeps settings and data.
- Manager: backs up the database to `backups/` in the install folder first, then migrates it.
- Docker: pulls the image; a pinned version asks for the new one, or takes `--version TAG`.
  - It asks before it replaces a changed `docker-compose.yml`; `--yes` keeps your file.
- Native: pulls the code and installs the packages; an install from a tag needs `--ref`, such as `--ref main`.
- Update the manager and the workers together; a manager can refuse workers with another protocol version.
- For scripts: `./install.sh update --all --yes`.

**Remove**

- Asks first; a worker also stops its provider containers.
- Keeps `.env` and the database by default; installing again in the same folder uses them.
- Asks separately before it deletes data; type `delete` to confirm.
- Never deletes `backups/`.
- For scripts: `./install.sh remove --all --yes`; add `--delete-data` to delete data too.

**Restore a backup**

- Run these in the install folder; they replace the current database.
- Native: use `sudo systemctl stop scraper_manager` and `sudo systemctl start scraper_manager` for the first and last lines.

```bash
docker compose stop server
docker compose exec -T postgres dropdb -U scraper_manager scraper_manager
docker compose exec -T postgres createdb -U scraper_manager scraper_manager
gunzip -c backups/FILE.sql.gz | docker compose exec -T postgres psql -q -U scraper_manager -d scraper_manager
docker compose start server
```

## Project Layout

| Path | What it is |
| ---- | ---------- |
| [`scraper_manager/`](./scraper_manager) | The server: job API, routing, provider key pools, worker websocket, Postgres, dashboard |
| [`worker_shell/`](./worker_shell) | The worker: websocket client, job queue, provider containers |
| [`docs/`](./docs) | Websocket protocol, architecture diagram, brand assets |
| [`website/`](./website) | Landing page and docs site, published to GitHub Pages |
| [`install.sh`](./install.sh) | Installs, updates, and removes the server or a worker |
| [`architecture.md`](./architecture.md) | System design and the internals of each part |

## Contributing

- Issues and pull requests are welcome.
- Each part is a standalone project; run `make`, `uv`, and `docker compose` from its folder; `make help` lists every target.
- Setup and commands: [`scraper_manager/README.md`](./scraper_manager/README.md), [`worker_shell/README.md`](./worker_shell/README.md).
- Websocket messages between them: [`docs/websocket_protocol.md`](./docs/websocket_protocol.md).
- Docs site preview and publish: [`website/README.md`](./website/README.md).
- A `scraper-manager-v*` or `worker-shell-v*` tag builds and pushes the image to GHCR.
- A `v*` tag creates the project's GitHub Release from [`CHANGELOG.md`](./CHANGELOG.md); its version is independent of the image versions.
- To release the project, such as 0.3.0:
  - In `CHANGELOG.md`, rename `## Unreleased` to `## 0.3.0 - DATE`, and add a new empty `## Unreleased` above it.
  - Merge to `main`, then push the tag `v0.3.0`.
  - A tag such as `v0.3.0-rc.1` creates a pre-release; it needs its own `## 0.3.0-rc.1` section.
- Run the part's `make lint` and `make test` before you open a pull request.

## License

[MIT](./LICENSE)
