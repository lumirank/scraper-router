# scraper_manager server

Takes scrape requests from clients on its own API and runs each on the providers it lists.

- `firecrawl`: self-hosted; Firecrawl workers, then the self-hosted Firecrawl.
- `crawl4ai`: Crawl4AI workers; scrape and map.
- `firecrawl_cloud`: the Firecrawl API with a pool of keys; spends credits.
- `tavily_cloud`: the Tavily API with a pool of keys; scrape, map, search; spends credits.
- `exa_cloud`: the Exa API with a pool of keys; scrape, search; spends dollars.
- `tinyfish_cloud`: the TinyFish API with a pool of keys; scrape, search; spends dollars past its free allowance.
- The body's `providers` lists who may run it, in order; a failure moves it to the next one.
- The reply has the same shape whichever provider ran it.

- See [`architecture.md`](./architecture.md) for the design.
- See [`CLAUDE.md`](./CLAUDE.md) for the working rules.

## Setup

Requires Python 3.12 or later and Docker.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
docker compose up -d
alembic upgrade head
python main.py --create-user admin
```

- `make setup` runs these steps but the last; then `make create-user USERNAME=admin`.
- `make help` lists every target; each one runs from `.venv`, so no activate step.
- `make docker-start`, `docker-stop`, `docker-restart`, `docker-logs`, and `docker-ps` manage the Postgres container.
  - `docker-start` waits for the Postgres healthcheck.
- Run every command from this folder; `.venv` lives here, and `ls -a` shows it.
- `alembic upgrade head` creates the tables.
- `--create-user` prompts for the password twice: 8 characters to 72 bytes.
  - No default user exists; sign in with one you create.
  - No password reset exists; create another user instead.

- The app connects through `DB_URL` in `.env`.
  - Format: `postgresql+psycopg://user:password@host:port/database`.
  - The default points at the container: user, password, and database are all `scraper_manager`.
  - Point it at any other Postgres to skip the container.
- The container listens on `127.0.0.1:5436`, set by `POSTGRES_PORT`.
- Postgres data lives in `./data/postgres` on the host, so it survives `docker compose down`.
- The container owns `./data/postgres`; delete it with `sudo` to reset the database.

## Run

```bash
python main.py --serve
```

- `make serve` runs the same.
- `make start` starts Postgres, waits for it, runs `alembic upgrade head`, then serves.
- The API listens on `SERVER_HOST:SERVER_PORT`, `127.0.0.1:8060` by default.
- `PUBLIC_URL` is the URL clients and browsers use: `http://127.0.0.1:8060` locally, `https://scraper.example.com` in production.
  - Swagger (`/docs`), `/openapi.json`, `docs/openapi.json`, `docs/api-reference.md`, and Postman's `BASE` take it.
  - Unset: `http://127.0.0.1:8060`.
- `GET /health` answers 200 when Postgres answers, else 503.
- API docs at `/docs`; the same schema as `docs/openapi.json`.
- Dashboard at `/dashboard/`; `/` redirects there.
  - Its files send `Cache-Control: no-cache`, so a browser picks up a deploy on the next load.
- The server does not reload: restart it after a code or `.env` change.
- In `/docs`, admin routes work after a dashboard sign in in the same browser; they share the cookie.

## Deploy

```bash
deployment/deploy.sh
```

- `make deploy` runs the same; it asks before it uploads.
- Every server prompt goes on only after you type `yes` and press Enter.
- Deploys this folder as it is on disk: committed, uncommitted, and new files.
  - Skips files `.gitignore` matches, so `.env`, `.venv`, and `data/` stay local.
- Target: `DEPLOY_HOST` (required, e.g. `root@scraper.example.com`), folder `/opt/scraper_manager`.
  - `DEPLOY_DIR` overrides the folder.
- The server needs Python 3.12 or later, and Docker with the compose plugin.
  - The deploy installs `python3.X-venv` through `apt-get` when `venv` lacks `ensurepip`.
- Each deploy replaces the source files and keeps `.env`, `.venv`, and `data/`.
  - The old service runs until the end; then the deploy restarts it.
- Before it asks or uploads, the deploy reads the server's `.env` over ssh.
  - No `.env`: it stops; create it from `.env.example` on the server, then deploy again.
  - `PUBLIC_URL` missing or empty: it cancels; every other key has a default.
  - `PUBLIC_URL` must start with `http://` or `https://`.
  - Set `APP_DEBUG=false`; set `AUTH_COOKIE_SECURE=true` behind HTTPS.
- It installs `deployment/scraper_manager.service` as a systemd service and restarts it.
  - The service starts Postgres, runs `alembic upgrade head`, then serves.
  - It starts on boot and restarts after a crash.
- Server targets run over ssh from this folder:
  - Each asks before it connects to the server.
  - `make server-migrate`: lists pending migrations, asks again, then runs `alembic upgrade head` on the server.
  - `make server-migrate-current`: asks, then shows the revision the server's database is at.
  - `make server-migrate-down`: shows the revision, asks again, then undoes the server's latest migration.
  - Each takes `DEPLOY_HOST=...` and `DEPLOY_DIR=...`, e.g. `make server-migrate-current DEPLOY_HOST=root@host`.
- A deploy migrates already: the service runs `alembic upgrade head` at each start.
  - `make server-migrate` covers a migration without a restart, or a retry after a failed start.
- Create the first dashboard user on the server: `cd /opt/scraper_manager && .venv/bin/python main.py --create-user admin`.

## Container

```bash
make server-up
make server-create-user USERNAME=admin
```

- `Dockerfile` builds the server image; Postgres runs in its own container.
- `server-up` builds `scraper-manager:local`, starts Postgres and the server, and waits for both.
  - It uses `docker-compose.yml` plus `compose.server.yml`.
  - The server mounts `.env` read-only; `DB_URL` points at the `postgres` service.
- The container runs `alembic upgrade head`, then serves on `127.0.0.1:8060`.
- `make server-logs` follows the logs; `make server-down` stops both.
- `docker-compose.example.yml` runs the published image with Postgres, on a host without the repo.
- Published image: `ghcr.io/lumirank/scraper-manager`, on a `scraper-manager-v*` tag.
- See [`docs/docker-guide.md`](./docs/docker-guide.md) for build, run, update, and publish.

## Dashboard

- Sign in with a user from `--create-user`.
- New request tab: send a scrape, map, search, or crawl request from the browser.
  - The form shows only the providers that run the operation and options.
  - Runs under the client key `admin <username>`, created on first use; disabling it blocks these requests.
  - A tab per operation; a form with the main fields, or a JSON tab to edit the whole body.
  - Providers: tick them in the order to try; none ticked: `DEFAULT_PROVIDERS`.
  - Ignore cache, under More options, sends `ignore_cache`.
  - The reply: HTTP status, time, provider, served by, instance, and the error code and message on a failure.
  - Data view: page facts and 1 tab per returned format; Raw JSON view: the reply as sent.
  - Show call log opens the call's tries, request, and reply, as on the Calls tab.
  - A crawl polls every 3s until it ends, with progress, pages, Load more pages, and Cancel crawl.
  - After a send, the page scrolls to the reply.
  - Copy as cURL gives the same request for a client app.
- Workers tab: live worker cards, running jobs, and the queue; refreshes every 2.5s.
  - Each card shows Succeeded and its proxy; Details shows its calls by status.
  - Set proxy, or Change proxy, picks the worker's proxy.
  - Calls by who served them: each worker, self-hosted, and the cloud APIs; click a row for its counts.
  - Each job shows its try number, start time, queue wait, and the workers that failed it.
- Metrics tab: running calls, then counts and charts for the last 10m, 1h (default), 24h, or 7d.
  - Calls by status: tables by client, who served them, and provider key, with Succeeded (completed out of total).
  - Running calls refresh every 2.5s, stats every 10s.
  - Passed, failed, by worker, by cloud API, retries, queue wait, duration.
  - Charts: passed and failed over time, calls and totals by who served them, worker tries.
  - Average queue and process time per call over time; the column height is the average total time.
  - The Enabled switch stops or resumes new jobs to a worker.
  - Send a queued job to a worker or the cloud, or cancel it.
  - Details: machine, health checks, containers, its last 20 calls, including ones it failed, with replies.
- Access keys tab: Client keys and Worker keys sub-tabs, each with its own keys.
  - Client keys show calls and Succeeded; click one for its calls by status.
  - Type a name and generate; the sub-tab sets the kind, the server picks a random unique key.
  - The eye button shows the full key, the crossed eye hides it; Copy copies it.
  - The switch enables or disables a key; the red trash button at the end of its row deletes it, after a confirm dialog.
  - The search box finds keys by name or any part of the key.
- Settings tab: the cache TTL; 0 turns the cache off; Use default goes back to `CACHE_TTL_SECONDS`.
- Cache tab: the response cache.
  - Entries: 50 per page, newest first; filter by URL or query text, type, provider, and state; click one for its data.
  - Stats: entries, size, and hits and misses of the last 24h, per operation too.
  - Invalidate: 1 entry, expired, 1 operation, every entry the filters match, or all; the last 3 ask first.
- Provider keys tab: pick a provider and add a key; filter by provider; see its state, credits left, and calls; click it for the reset date, failures, and last use.
- Proxies tab: add, edit, and delete outbound proxies; the red trash button asks first; Copy id gives the `proxy_id` for a request.
  - Credits refresh every 15 min (`FIRECRAWL_CREDITS_CHECK_SECONDS`); Check credits refreshes them now.
  - Credits left above the plan, from coupon or extra credits, show as "1,400 (plan 1,000)".
  - Click a key for its details: plan credits, used this period, calls by status, last error, and the credit check error.
  - Firecrawl counts credits per team, so keys of 1 team show the same numbers.
  - The eye button shows the full key; the red trash button at the end of its row deletes the key, after a confirm dialog.
  - The search box finds keys by name or any part of the key.
- Calls tab: client requests with start time, provider, client, who served them, status, retries, and duration.
  - Queue wait, failed workers, and keys tried show on the call's own page.
  - 50 per page, last updated first; First, Previous, Next, and Last move between pages.
  - Filters: status, type, provider, served by, client, worker, URL or query text, and a start time range.
  - Every filter starts on All: no filter; a pick runs at once, text on Enter or Apply; Clear resets them.
  - Below 1024px, a Filters button shows them.
  - Status: queued, running, completed (below 400), or failed; the HTTP code shows in the details.
  - Refreshes every 2.5s; last updated first, so running calls stay near the top, with where they run and elapsed time.
  - Click a row: the call opens in a new tab, at `#/calls/<id>`, with each worker try, request, and reply.
  - A running call's page reloads every 2.5s until it ends.
- Docs tab: links to the [docs site](https://lumirank.github.io/scraper-router/), Swagger UI, ReDoc, the API guide, the API reference, and the Postman collection.
- URLs and queries that start with http or https open in a new tab, from rows and details.
- Below 1024px wide, the burger at the top left opens the menu.
- Keyboard: Tab to a row, then Enter or Space opens it; Escape closes a dialog.
- On touch screens, tap a chart column or bar for its numbers.
- Each page has its own link, such as `/dashboard/#/calls`.
- Plain HTML, CSS, and Alpine.js from `dashboard/alpine.min.js`; no build step.
- Layout and design rules: `dashboard/design_guideline.md`.

## Dashboard Login

- `POST /auth/login` with `{"username": "...", "password": "..."}` sets the `scraper_manager_session` cookie.
- The cookie lasts `AUTH_SESSION_TTL_HOURS`, 168 by default.
- A cleanup at server start, then every 7 days, deletes expired sessions from the database.
- Set `AUTH_COOKIE_SECURE=true` behind HTTPS.
- `POST /auth/logout` ends the session.
- `/admin` routes answer 401 without a valid session.
- `GET /admin/me` returns the signed in username.

## API Keys

- Sign in first; `/admin` routes need the session cookie.
- `POST /admin/api-keys` with `{"name": "...", "kind": "client"}` returns the full key.
  - `kind` is `client` for scrape senders, `worker` for self-hosted workers.
  - Keys look like `sc_` (client) or `sf_` (worker) plus 43 random url-safe characters.
- `GET /admin/api-keys/{id}/key` returns the full key at any time.
  - Keys made before full keys were stored show only their prefix.
- `GET /admin/api-keys?q=` keeps keys whose name, full key, or prefix holds the text, any case.
- Clients send the key as `Authorization: Bearer <key>` or `X-API-Key: <key>`.
- `GET /client/me` checks a client key.
- `PATCH /admin/api-keys/{id}` with `{"enabled": false}` disables a key.
- `DELETE /admin/api-keys/{id}` deletes a key for good; calls keep its name.
  - A worker key disconnects its workers, and they leave the Workers tab.
- In `/docs`, the Authorize button sets `X-API-Key` for client routes.
- A signed in admin calls client routes with no key; calls log under the key `admin <username>`.

## Provider Keys

- Admins add keys on the dashboard, Provider keys tab; Postgres stores them.
- Each cloud provider has its own pool: `firecrawl_cloud`, `tavily_cloud`, `exa_cloud`, `tinyfish_cloud`.
- Keys rotate round robin: each call takes the enabled key used longest ago.
  - Out of credits (402; 432 and 433 on Tavily): the key rests 900s, the call moves to the next key.
    - TinyFish's daily free allowance used: the key rests until 00:00 UTC.
  - Rate limited (429): the key sleeps for `Retry-After`, the call moves to the next key.
- `POST /admin/provider-keys` with `{"provider": "firecrawl_cloud", "name": "...", "api_key": "fc-..."}` adds a key.
  - `credit_limit`: the most the key may spend, in its provider's unit; omitted or null: no limit.
  - `limit_period`: `monthly` (starts again on the first, 00:00 UTC) or `total`.
  - A key its provider already has gets 409 with the name it has there.
- `GET /admin/provider-keys` lists keys with calls, failures, last error, and sleep or spent times.
  - `?q=` keeps keys whose name or full key holds the text, any case; `?provider=` keeps 1 provider's keys.
- `GET /admin/provider-keys/{id}/key` returns the full key.
- `PATCH /admin/provider-keys/{id}` with `{"enabled": false}` takes a key out of the pool.
  - It also takes `credit_limit` and `limit_period`; a null `credit_limit` removes the limit.
- `DELETE /admin/provider-keys/{id}` deletes a key for good; a call that runs on it finishes.
  - Polls and cancels of a crawl it started get 502 `job_key_gone`.
- Units: credits on Firecrawl and Tavily, US dollars on Exa and TinyFish.
- `credits_used` counts a key's spending in the current period:
  - Tavily and Exa: the cost in each reply; it leaves out usage outside this server.
  - Firecrawl and TinyFish: the balance drop between credit checks; it includes other use of the account.
- The pool skips a key that reached its limit; calls that already run can pass it.
- Exa gives a key no balance: the server tracks only its own calls.
  - The dashboard shows what is left of the key's limit, or the amount used without a limit.
  - Usage of the key outside this server is not counted, in `credits_used` or the limit.
- `POST /admin/provider-keys/check-credits` asks each key's provider for its credits now.
- `FIRECRAWL_BASE_URL` points at the Firecrawl API, `https://api.firecrawl.dev/v2` by default.

## Workers

- Self-hosted workers run `worker_shell` and connect to `WS /ws/worker`.
- Each worker needs a `worker` access key, sent as `Authorization: Bearer <sf_ key>`.
- `GET /admin/workers` lists workers: status (`ready`, `busy`, `cooldown`, `unhealthy`, `disabled`, `offline`), providers, pending jobs, concurrency, job counts, last error.
- `PATCH /admin/workers/{id}` with `{"enabled": false}` stops new jobs to a worker.
- `POST /admin/proxies` with `{"name": "...", "server": "user:pass@host:port"}` adds a proxy, such as a residential one.
  - `server` also takes `http://host:port`, with the login in `username` and `password`; no port means 80.
- `PATCH /admin/workers/{id}` with `{"proxy_id": "..."}` sends every scrape and map of a worker through it; null removes it.
  - Running jobs finish first; then the provider containers restart. An offline worker gets it when it connects.
  - `proxy.state` in `GET /admin/workers` shows `pending`, `applying`, `applied`, or `failed`.
  - After `failed` the worker still takes jobs, with the proxy it had before or none.
  - The worker needs a version with the `proxy` setting.
  - `status_report` holds the worker's latest `worker_status` reply: checks, queue, Docker, providers, system.
- `GET /admin/worker-jobs` lists jobs running on workers and jobs waiting in the queue.
  - `POST /admin/worker-jobs/{id}/cancel` cancels a queued job; the client gets 503 `job_cancelled`.
  - `POST /admin/worker-jobs/{id}/send-to-cloud` sends a queued job to the key pool now.
  - `POST /admin/worker-jobs/{id}/send-to-worker` runs a queued job on a chosen worker next.
- Each call's row is in Postgres from the moment it comes in; it changes as the call runs.
  - `GET /admin/calls?active=true` lists queued and running calls.
  - A running call's row gets a write at least every `CALL_UPDATE_SECONDS`, 5 by default.
  - A restart marks calls it cut off as `failed`.
- `GET /admin/stats?minutes=60` counts calls over 1 to 10080 minutes, 60 by default: passed, failed, by server, per worker, per time bucket.
  - `counts`: queued, running, completed, failed, total per client, server, and provider key.
- `GET /admin/call-counts` gives the same counts over all time.
  - Each bucket also has average queue time and process time.
- Each worker lists its providers in hello: `firecrawl`, `crawl4ai`, or both.
- A job goes only to a worker that runs its provider, with that provider's API up at the last heartbeat.
- Workers run scrape and map, on `firecrawl` and `crawl4ai`, round robin; search and crawl skip workers.
  - A worker takes up to `concurrency` jobs at once; extra jobs wait in a queue.
  - A failed, timed out, refused, or lost job moves to the next worker.
  - Every worker failed it: `firecrawl` goes on to the self-hosted Firecrawl when set; then the next listed provider runs it.
  - `WORKER_MAX_FAILURES` failed jobs in a row put a worker in cooldown for `WORKER_COOLDOWN_SECONDS`.
  - A job result over `WORKER_MAX_MESSAGE_MB` fails the job; full-page Crawl4AI screenshots are the largest.
- The server sends each worker a `worker_status` heartbeat on connect and every `WORKER_HEARTBEAT_SECONDS`.
  - No reply in `WORKER_HEARTBEAT_TIMEOUT_SECONDS`, the full interval by default, or every provider API down, marks it `unhealthy`; it takes no new jobs.
  - 1 provider API down: the worker takes no new jobs for it; `providers_down` names it.
  - With every connected worker unhealthy, the provider is not available; the next listed provider runs the job.
- The call log shows the worker that served each call, and each failed worker's error.

## Scraper API

| Route | What it does | Providers that support it |
|---|---|---|
| `POST /scrape` | Scrape 1 page. | every provider |
| `POST /map` | List a site's URLs. | `firecrawl`, `crawl4ai`, `firecrawl_cloud`, `tavily_cloud` |
| `POST /search` | Search the web; scrape the results with `formats`. | every `_cloud` provider; `firecrawl` once `search` leaves `SELF_HOSTED_UNSUPPORTED` |
| `POST /crawl` | Start a crawl; returns a `job_id` at once. | `firecrawl` (self-hosted server), `firecrawl_cloud` |
| `GET /crawl/{job_id}` | Crawl progress and pages; `?skip=` for more pages. | The provider that started it |
| `DELETE /crawl/{job_id}` | Cancel a crawl. | The provider that started it |

- Every route takes a client key as `Authorization: Bearer <key>` or `X-API-Key: <key>`.
- Bodies use our own snake_case fields; unknown fields get 422.
- `providers`: provider names, comma separated, in order, such as `"crawl4ai,firecrawl_cloud"`.
- `provider_fallback`: `true` tries every other provider after the listed ones; `false` by default; can spend credits.
  - Omitted or null: `DEFAULT_PROVIDERS`, `firecrawl,crawl4ai,firecrawl_cloud` by default.
  - Only listed providers run the request; each name at most once; an unknown name gets 422.
  - Listed providers that do not support the operation or fields are dropped; none left: `400 provider_unsupported`.
  - The first remaining provider that can take it now runs it; none: `503 no_provider_available`.
  - A failure moves it to the next one that can take it; `400 provider_rejected` and `503 job_cancelled` end it.
- `ignore_cache`: `true` skips the response cache and replaces its entry; on scrape, map, and search.
  - Successful replies stay cached for `CACHE_TTL_SECONDS`, 86400 (1 day) by default, or the TTL of the Settings tab.
  - Every client key shares the cache; a cached reply has `served_by` `cache` and `cached_at`.
  - See the Cache section of `docs/api-guide.md`.
- `proxy` or `proxy_id`: the proxy of 1 scrape or map; not both.
  - `proxy`: `"user:pass@host:port"`, or an object with `url`, `username`, `password`; its address must be public.
  - `proxy_id`: a saved proxy, private or public; any client key can use it.
  - `crawl4ai` workers use it; `firecrawl` skips the request; `_cloud` providers ignore it.
  - The call log shows its password as `***`.
- Does not support:
  - `firecrawl`: `proxy`, `proxy_id`, and what `SELF_HOSTED_UNSUPPORTED` lists, `json,screenshot,search` by default.
  - `crawl4ai`: search, crawl, `headers`, format `json`, a map URL with a port.
  - `firecrawl_cloud`: nothing.
- Every reply has the same envelope, whoever served it:
  - Success: `{"success": true, "call_id": 42, "provider": "firecrawl", "served_by": "worker", "served_by_instance_id": "home-pc", "data": {...}}`.
  - `provider`: `firecrawl`, `crawl4ai`, `firecrawl_cloud`, `tavily_cloud`, `exa_cloud`, or `tinyfish_cloud`.
  - `served_by`: `worker` or `self_hosted` with `firecrawl`; `worker` with `crawl4ai`; `cloud_api` with a cloud provider; `cache` for a cached reply.
  - `served_by_instance_id`: the worker's name, the self-hosted host name, or the pool key id.
  - Error: `{"success": false, "call_id": 42, "error": {"code": "...", "message": "..."}}`; branch on `code`.
- Only the `_cloud` providers spend credits or dollars.
- The self-hosted Firecrawl: a connect error, timeout, 4xx, 5xx, non-JSON reply, `"success": false`, no data, or a missing requested format fails it; the next listed provider runs it.
- A crawl's polls and cancel go to whichever Firecrawl started it, with the same pool key.
- `providers/crawl4ai/fields.py` maps the fields to a Crawl4AI `/crawl` body or a `DomainMapper` job, and a scrape result back to our page.
- Field lists per route: `docs/api-guide.md` and `/docs`.

| Status | `code` | Meaning |
|---|---|---|
| 400 | `provider_rejected` | The provider refused a value in the request; no other provider runs it. |
| 400 | `provider_unsupported` | No listed provider supports this operation or these fields. |
| 400 | `proxy_not_found` | No saved proxy has this `proxy_id`. |
| 401 | `invalid_key` | Missing, wrong, or disabled client key. |
| 402 | `pool_out_of_credits` | No pool key has credits left under its limit: at the last provider tried, or at every listed one. |
| 404 | `job_not_found` | No crawl with this id for this client key. |
| 422 | none | The body fails validation; FastAPI's `detail` list. |
| 429 | `pool_rate_limited` | Every pool key stayed rate limited past `PROXY_KEY_WAIT_SECONDS`, 30 by default; see `Retry-After`. |
| 502 | `provider_unreachable` | The server could not connect to the provider. |
| 502 | `provider_failed` | The provider replied with an error, or every worker failed the job. |
| 502 | `job_key_gone` | The pool key that started the crawl is gone. |
| 503 | `no_pool_key` | The last enabled pool key was disabled while the request ran. |
| 503 | `job_cancelled` | An admin cancelled the request while it waited for a worker. |
| 503 | `no_provider_available` | A listed provider supports the request, but none can take it now. |
| 504 | `provider_timeout` | The provider took too long: longer than `timeout_ms`, or than its own limit. |

- After a failover, the error is the last provider's.

- `GET /admin/calls` lists 1 page of calls: type, URL or query, served by, status, time, and the keys used.
  - `limit` and `offset` pick the page; `total` counts every match.
  - Filters: `status`, `operation`, `provider`, `served_by`, `client`, `worker`, `q` (URL text), `since`, `until`.
  - `client`, `client_key`: name and prefix of the client API key that sent it.
  - `provider_keys`: every pool key tried, in order, with its outcome.
  - Outcomes: `replied`, `out_of_credits`, `rate_limited`, `error`.
- `GET /admin/calls/{id}` adds the request body and the reply.
  - Payloads stay `RESPONSE_RETENTION_DAYS`; 0, the default, keeps them; the call rows stay after that.

```bash
curl -X POST http://127.0.0.1:8060/scrape \
  -H "Authorization: Bearer $KEY" -H 'content-type: application/json' \
  -d '{"url": "https://example.com", "formats": ["markdown"]}'
```

## API Docs

- [`docs/api-guide.md`](./docs/api-guide.md): client keys, scrape flow, errors, quickstart, Postman; hand-written.
- [`docs/api-reference.md`](./docs/api-reference.md): every endpoint, its body, replies, and errors.
- [`docs/openapi.json`](./docs/openapi.json): the OpenAPI schema.
- `docs/postman/scraper_manager.postman_collection.json`: 1 Postman request per endpoint.
  - Run Sign in first; admin requests use its cookie.
  - Set the `api_key` variable to a client key for the Scrape requests.
- All 3 files come from the code: route docstrings, `tags`, `responses`, and model field docstrings.
- Regenerate them after an API change:

```bash
python main.py --api-docs
```

- `make api-docs` runs the same.
- `tests/test_api_docs.py` fails while they are stale or a route or field lacks a docstring.

## Tests

```bash
pytest
```

- `make test` starts Postgres, then runs the same.
- `make check` runs `make lint`, then the tests.
- Needs the Postgres container running.
- Uses its own `scraper_manager_test` database; the app database stays untouched.
- After editing an existing migration, drop the test database with `make test-db-reset`; the next `pytest` recreates it:

```bash
docker compose exec postgres psql -U scraper_manager -c "DROP DATABASE scraper_manager_test"
```

## Migrations

```bash
alembic revision --autogenerate -m "<message>"
alembic upgrade head
alembic current
alembic check
alembic downgrade -1
```

- `make migrate-new NAME=add_workers_table`, `make migrate`, `make migrate-current`, `make migrate-check`, and `make migrate-down` run the same; each starts Postgres first.
- `alembic current`: the revision the database is at.
- `alembic check`: fails when `db/models.py` and the migrations differ.
- `alembic downgrade -1`: undoes the latest migration.
- Change `db/models.py` first.
- Read the generated file before committing it; autogenerate misses renames.
- Name every constraint; autogenerate leaves `None`, which breaks downgrade.
- ruff formats new revisions through the `alembic.ini` hooks.

## Lint

```bash
ruff check .
ruff format .
```

- `make lint` runs `ruff check .` and `ruff format --check .`; `make format` runs `ruff format .`.
