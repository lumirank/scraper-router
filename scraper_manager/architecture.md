# scraper_manager server: Architecture

Draft. Each section firms up as its code lands.

## Responsibilities

- Take scrape requests from clients over HTTP: scrape, map, search, and crawl, in our own snake_case shapes.
- Run each request on the providers its `providers` list names, in order; a failure moves it to the next one.
- Map each request to the provider body: `providers/firecrawl/fields.py`, `providers/crawl4ai/fields.py`, and `fields.py` of `tavily/`, `exa/`, `tinyfish/`.
- `firecrawl`: self-hosted; Firecrawl workers, then the self-hosted Firecrawl.
- `crawl4ai`: Crawl4AI workers; scrape and map.
- `firecrawl_cloud`, `tavily_cloud`, `exa_cloud`, `tinyfish_cloud`: cloud APIs, each with its own key pool.
- Map the provider reply back to our own reply shape; the server does no page parsing.
- Log each call and per key stats in Postgres.
- Authenticate dashboard users and API key holders.

## Code Layout

- `main.py`: CLI: `--serve` runs `app:app`, `--create-user`, `--api-docs`.
- `app.py`: FastAPI app: lifespan, `/dashboard` and `/api-docs` mounts, `routes.ROUTERS`.
- `routes/`: 1 `APIRouter` per area: route path, docs metadata, docstring, dependencies.
  - `responses.py`: documented error replies per route.
- `controllers/`: HTTP to service and back: response models, `HTTPException`, `JSONResponse`.
- `services/`: logic without FastAPI.
  - `routing.py`: parses `providers`, keeps the providers that support the request, checks availability.
  - `call_runner.py`: runs 1 scraper request on each provider in turn; writes the call row.
  - `operations.py`: per provider and operation: body builder, reply reader, worker message.
  - `pool_runner.py`: runs a request on any cloud provider's pool; reads its reply; counts its cost.
  - `firecrawl_runner.py`: polls and cancels crawls.
  - `worker_runner.py`, `crawl_jobs.py`, `call_log.py`.
  - `auth.py`, `credits.py`, `background.py`, `stats.py`, `worker_sessions.py`.
  - `worker_hub.py`: worker connections, the job queue, round robin dispatch, heartbeats.
  - `worker_proxies.py`: sends each worker its assigned proxy.
  - `request_proxy.py`: the proxy of 1 request, from `proxy` or `proxy_id`; hides its password in the call log.
    - `fields["proxy"]` holds it; `worker_runner.py` puts it on the job; cloud bodies leave it out.
    - `allow_private` is true for a saved proxy only.
- `repos/`: SQL, 1 module per table group; `repos/__init__.py` re-exports every query.
- `db/`: models, engine and session, Alembic migrations.
- `schemas/`: Pydantic models per area: `common`, `scraper`, `access`, `calls`, `workers`, `proxies`.
- `providers/`: `PROVIDER_SPECS` registry; `firecrawl/`, `tavily/`, `exa/`, `tinyfish/` client and fields; `crawl4ai/` fields.
  - `key_pool.py`: key pools; `http.py`: HTTP calls and errors; `pages.py`: page and search shapes of the search API providers.
- `core/`: `enums.py` every fixed value; `errors.py` `ErrorCode`, `Failure`; `deps.py` FastAPI dependencies.
- `utils/`: password and token hashing, logger, `active_calls`.
- Imports flow 1 way: routes, controllers, services, then repos, providers, schemas, core, db, utils.

## Request Routing

- Providers, the `Provider` enum; `providers/__init__.py` `PROVIDER_SPECS` holds what each runs:

| Provider | Operations | Runs on, in order | Does not support |
|---|---|---|---|
| `firecrawl` | all 4 | Firecrawl workers (scrape, map), then `SELF_HOSTED_FIRECRAWL_URL` | what `SELF_HOSTED_UNSUPPORTED` lists, `json,screenshot,search` by default |
| `crawl4ai` | scrape, map | Crawl4AI workers | `headers`, format `json`, a map URL with a port |
| `firecrawl_cloud` | all 4 | The Firecrawl API, with a pool key | nothing |
| `tavily_cloud` | scrape, map, search | The Tavily API, with a pool key | formats but `markdown`, tags, `only_main_content: false`; map `search` and `sitemap: only`; search `country`, `time_range: hour`, over 20 results |
| `exa_cloud` | scrape, search | The Exa API, with a pool key | formats but `markdown` and `links`, tags |
| `tinyfish_cloud` | scrape, search | TinyFetch and TinySearch, with a pool key | `markdown` with `html`, other formats but `links`, `only_main_content: false`; search `formats`, over 10 results |

- `tavily_cloud`, `exa_cloud`, and `tinyfish_cloud` also skip:
  - `headers` and `wait_for_ms`
  - a search with `location`, `images`, or 2 sources

- The request's `providers`: a comma-separated list of provider names, in order.
  - `provider_fallback: true` adds every other provider after them: `DEFAULT_PROVIDERS` order, then the rest of `PROVIDER_SPECS`.
  - `core/enums.py` `parse_providers` checks it: known names, each at most once, at least 1; else `422`.
  - Omitted or null: `DEFAULT_PROVIDERS`, `firecrawl,crawl4ai,firecrawl_cloud` by default; an invalid value logs a warning and uses that default.
  - Only listed providers run the request.
- `services/routing.py`, before the call row exists:
  - `supported`: the listed providers that support the operation and fields, in order.
    - None: `400 provider_unsupported`, each reason in the message; no call row.
  - `next_available`: the first of them that can take the request now.
    - None: `503 no_provider_available`, each reason in the message; no call row.
    - `402 pool_out_of_credits` instead when every one is a cloud provider with only spent keys.
- Available:
  - `firecrawl`: a usable Firecrawl worker for scrape and map, or `SELF_HOSTED_FIRECRAWL_URL` set.
  - `crawl4ai`: a usable Crawl4AI worker.
  - A cloud provider: 1 enabled pool key not out of credits and under its limit.
  - A usable worker: connected, enabled, healthy, that provider's API up at the last heartbeat; busy and cooldown count.
- `services/call_runner.py` runs the provider:
  - `firecrawl`: its workers for scrape and map; every worker failed, or no worker: the self-hosted URL when set.
  - `crawl4ai`: its workers.
  - A cloud provider: its key pool.
- A failure moves the request to the next listed provider that is available now.
  - `400 provider_rejected` and `503 job_cancelled` end it: the next provider would get the same answer.
  - No provider left: the reply is the last provider's error.
  - The call row's `provider` follows each move; at the end it names the provider that served it, or the last one tried.
  - `retries` counts every try after the first, over workers, the self-hosted URL, and pool keys of every provider.
- Reply: `provider`, `served_by`, and `served_by_instance_id`:

| `provider` | `served_by` | `served_by_instance_id` |
|---|---|---|
| `firecrawl` | `worker` | the worker's `worker_id` from hello |
| `firecrawl` | `self_hosted` | the host name of `SELF_HOSTED_FIRECRAWL_URL` |
| `crawl4ai` | `worker` | the worker's `worker_id` from hello |
| a cloud provider | `cloud_api` | the pool key's id |

- Self-hosted Firecrawl:
  - A connect error, timeout, 4xx, 5xx, non-JSON reply, `success: false`, no `data`, or a missing requested format is `502 provider_failed`; the next provider runs.
  - Its default stack has no screenshots (Fire-engine), no `json` (needs an LLM provider), and no reliable search.
- A crawl's polls and cancel go to the Firecrawl that started it, with the same pool key.
  - Their reply names `firecrawl` for a self-hosted crawl, `firecrawl_cloud` for a pool crawl.
- Worker pool, for `firecrawl` and `crawl4ai`:
  - A job goes only to a worker whose hello lists its provider, and whose last heartbeat found that provider API up.
  - Workers take jobs round robin.
  - A worker takes at most `concurrency` jobs from its hello; jobs still running from an earlier connection or a timeout count too.
  - With every worker busy or in cooldown, the job waits in a FIFO queue; no wait cap.
  - A worker error, timeout, `fetch_rejected` or `map_rejected`, or disconnect moves the job to the next worker it has not tried.
  - Every worker failed it, or the last worker left: the provider goes on to the self-hosted URL (`firecrawl`) or fails.
  - `WORKER_MAX_FAILURES` (3) failed jobs in a row put a worker in cooldown for `WORKER_COOLDOWN_SECONDS` (60).
  - Heartbeat: the server sends `worker_status` on connect and every `WORKER_HEARTBEAT_SECONDS` (15).
    - No reply in `WORKER_HEARTBEAT_TIMEOUT_SECONDS`, the full interval by default, a failed reply, or every `providers.<name>.api_up` false marks the worker unhealthy.
    - Some providers down: the worker stays healthy; `providers_down` lists them; they take no new jobs on it.
    - An unhealthy worker takes no new jobs; a healthy heartbeat brings it back.
  - `WORKER_MAX_MESSAGE_MB` (64) caps 1 worker message; the handshake reply sends it as `X-Max-Message-Bytes`.
    - `main.py` passes it to uvicorn as `ws_max_size`.
    - A larger job result arrives as a failed job, so the job moves on.
  - A disabled worker takes no new jobs, like an unhealthy one; running jobs finish.
  - A job an admin sends to a worker waits for that worker's next free slot.
    - Normal routing resumes if that worker goes offline, disabled, or unhealthy.
    - A worker that answers `unsupported` stays healthy.
  - The call id is the job id on every worker try, over every provider.

## Response Cache

- `services/response_cache.py`: TTL, key, lookup, store, invalidation, stats; `repos/response_cache.py` holds its SQL.
- Takes successful `scrape`, `map`, and `search` replies; a page whose `status_code` is 400 or above stays out.
- Key: SHA-256 of the operation and the request fields.
  - Left out: `providers`, `provider_fallback`, `timeout_ms`, `ignore_cache`.
  - `formats` and `sources` are sorted first.
  - A request proxy counts by server and username.
- `call_runner.run_request` looks it up after `routing.supported`, before `routing.next_available`.
  - A hit is the newest fresh entry that a supported provider of the request ran.
  - A hit writes its own call row: `served_by` and `stage` `cache`, the entry's `provider`.
  - `ignore_cache: true` skips the lookup; the reply still replaces the entry.
- TTL: the `cache_ttl_seconds` setting, else `CACHE_TTL_SECONDS`, 86400 by default; 0 turns the cache off.
  - Freshness is the entry's `created_at` against the TTL now, so a new TTL applies at once.
- A database error in the cache only logs; the request runs without it.
- `background.purge_expired_cache` deletes expired entries at start, then every hour.
- Provider caches stay off: `maxAge: 0` and `ignoreCache: true` on the Firecrawl API, `cache_mode: bypass` on Crawl4AI.
  - A self-hosted Firecrawl and a Firecrawl worker get neither field: they store no results and answer 400 to an unknown field.

## Data Model

- Migrations: `d4a7e9b2c613` creates the schema; `ec491824b8d8` adds `response_cache`, `settings`, and `cache_status`.

Tables:

- `users`: UUID id, unique username, bcrypt password hash, created at.
- `auth_sessions`: 1 row per signed in browser.
  - SHA-256 hash of the cookie token, never the token.
  - `user_id` with `ON DELETE CASCADE`, expires at.
  - The cleanup deletes expired rows.
- `api_keys`: keys clients and workers send as `Authorization: Bearer` or `X-API-Key`.
  - Name, kind (`client` or `worker`, checked by a constraint), enabled, created at, last used.
  - `key`: the full key, unique, so the dashboard can show it; null for keys made before it was stored.
  - `key_hash`: SHA-256 of the key; each request looks the key up by it.
  - `key_prefix`: the first 10 characters.
  - Keys look like `sc_` (client) or `sf_` (worker) plus 43 url-safe characters from `secrets.token_urlsafe`.
- `provider_keys`: keys of the cloud providers, 1 pool per provider.
  - Provider, name, key in plain text (the provider needs it), enabled; a key is unique per provider.
  - `sleep_until`: rate limited until; `spent_until`: out of credits until.
  - Stats: calls, failures, last error, last used, created at.
  - Credits from the provider's check, per account: `credits_remaining`, `plan_credits`, `billing_period_end`.
    - Firecrawl: `GET /v2/team/credit-usage`; Tavily: `GET /usage`; TinyFish: `GET /v1/wallet`; Exa: none.
    - Amounts are `NUMERIC(16, 6)`, in the provider's unit.
    - `credits_checked_at` and `credits_error`; a failed check keeps the last numbers.
    - Checked when a key is added, at start, then every `FIRECRAWL_CREDITS_CHECK_SECONDS` (900 by default; 0 turns it off).
  - `credit_limit`: the most the key may spend per `limit_period`, `monthly` or `total`; null: no limit.
    - `credits_used` counts since `credits_used_since`; a monthly count from an earlier month reads as 0.
    - Tavily and Exa: the cost in each reply. Firecrawl and TinyFish: the balance drop between checks.
- `calls`: 1 row per request a client sent.
  - `provider`: a `Provider` value, checked by a constraint; indexed.
    - The provider that served it, or the last one tried.
  - Written when the request comes in, on each change while it runs, and when it ends.
  - `status`: `queued`, `running`, `completed` (status below 400), or `failed`; checked by a constraint; indexed.
  - `stage`: where it runs now or ran last: `worker`, `self_hosted`, `cloud_api`, or `cache`.
  - `queued_at`: when it last joined the worker queue; null outside the queue.
  - `updated_at`: last write; `CALL_UPDATE_SECONDS` (5 by default) caps the gap for a queued or running call.
  - At start, the server marks rows still `queued` or `running` as `failed`: "Server restarted before the call ended".
  - The row id is the call's only id: the reply's `call_id` and the worker `job_id`.
  - Client key, `operation` (`scrape`, `search`, `map`, `crawl`, checked by a constraint), `url` from the body or the search query, last pool key used (`ON DELETE SET NULL`), written as the pool takes each key.
  - `key_attempts`: JSONB list of each pool key tried, in order: key id, name, last 4 characters, outcome.
    - `call_with_key` fills it; outcome is `replied`, `out_of_credits`, `rate_limited`, or `error`.
  - `cache_status`: `hit`, `miss`, or `ignored`, checked by a constraint; null for a crawl or with the cache off.
  - `served_by`: `worker`, `self_hosted`, `cloud_api`, or `cache`, checked by a constraint; null when none replied.
  - `served_by_instance_id`: the worker name, self-hosted host name, or pool key id of who replied.
  - `worker_id`: last worker tried (`ON DELETE SET NULL`); `worker_error`: errors of the workers that failed it.
  - `self_hosted_error`: why the self-hosted try failed, or `Skipped: ...` when `SELF_HOSTED_UNSUPPORTED` skipped it.
  - Attempts (pool keys tried), status code sent to the client, duration in ms, error; null until it ends.
  - `started_at`: request in; `finished_at`: reply out, null until it ends; indexed on `started_at`.
  - `worker_attempts`: JSONB list of each worker tried, in order.
    - Fields: worker id, name, outcome (`ok`, `rejected`, `failed`, `timeout`, `disconnected`), error, `queued_ms`, `run_ms`, `worker_ms`.
    - `run_ms`: send to reply, as the server saw it; `worker_ms`: `duration_ms` from the worker's reply.
  - `queued_ms`: total wait in the worker queue, across every try.
  - `retries`: tries after the first, over workers, the self-hosted Firecrawl, and pool keys.
- `crawl_jobs`: 1 row per Firecrawl crawl a client started.
  - Client key (only it can poll or cancel), Firecrawl's job id, `served_by`, pool key (`ON DELETE SET NULL`), last status.
- `call_payloads`: 1 row per call, `call_id` with `ON DELETE CASCADE`.
  - `request`: the fields the client sent, JSONB; written when the call comes in.
  - `response`: the reply the client got, JSONB, without `call_id`; null until the call ends.
  - NUL characters are dropped from payloads and error text; Postgres rejects them.
  - Deleted after `RESPONSE_RETENTION_DAYS`, never when it is 0; the `calls` row stays.
  - A cleanup thread runs at start, then every 7 days.

- `response_cache`: 1 row per cache key and provider.
  - `cache_key`, `provider`, `operation`, `url` (or search query), `data` (JSONB), `created_at`, indexed.
- `settings`: 1 row per value an admin set: unique `name`, `value` (JSONB), `updated_at`.
  - `cache_ttl_seconds`: no row means `CACHE_TTL_SECONDS`.
- `proxies`: name, `http://host:port`, username, and password; unique name; the password is stored as is.
- `workers`: 1 row per worker key and `worker_id` from hello, unique on both.
  - `proxy_id`: the assigned proxy; `proxy_state`: `pending`, `applied`, `failed`, or null when the server sets none.
  - `proxy_revision`: goes up on each change, so a slow apply cannot mark a newer one done.
  - `online`: true while its websocket is open; the server sets every worker offline at start.
  - `enabled`: false when an admin disabled it; survives reconnects and restarts.
  - `concurrency` and `providers` (JSONB list) from the latest hello; the server ignores hello's `queue_capacity`.
  - Counts: `jobs_completed`, `jobs_failed`, `jobs_rejected`; `last_error`, `connected_at`, `last_seen_at`.

## API Surface

- Scraper routes, enabled `client` key in `Authorization: Bearer` or `X-API-Key`, else 401:
  - No key sent and a dashboard session cookie: the call runs under the client key `admin <username>`.
    - The server creates that key on the admin's first call; disabling it blocks the admin's calls.
  - `POST /scrape`: `ScrapeRequest` in, `ScrapeResult` out.
  - `POST /map`: `MapRequest` in, `MapResult` out.
  - `POST /search`: `SearchRequest` in, `SearchResult` out.
  - `POST /crawl`: `CrawlRequest` in, `CrawlStarted` out, with a `job_id`.
  - `GET /crawl/{job_id}?skip=`: `CrawlStatusResult`; `next_skip` pages the results.
  - `DELETE /crawl/{job_id}`: `CrawlCancelled`.
  - Success: `{"success": true, "call_id", "provider", "served_by", "data"}`; crawl polls and cancels have no `call_id`.
  - `provider`: the provider that ran it; `served_by_instance_id`: the worker, host, or pool key id.
  - Error: `ErrorReply`, `{"success": false, "call_id", "error": {"code", "message"}}`.
  - Codes: `provider_rejected` and `provider_unsupported` 400, `invalid_key` 401, `pool_out_of_credits` 402, `job_not_found` 404, `pool_rate_limited` 429, `provider_unreachable`, `provider_failed`, and `job_key_gone` 502, `no_pool_key`, `job_cancelled`, and `no_provider_available` 503, `provider_timeout` 504.
  - Every code is in `core/errors.py` `ErrorCode`, documented there.
  - A body that fails validation gets FastAPI's 422.
- Client, same key:
  - `GET /client/me`: the key's name and kind.
- Auth:
  - `POST /auth/login`: checks the bcrypt hash, stores an `auth_sessions` row, sets an HttpOnly `SameSite=lax` cookie.
  - `POST /auth/logout`: deletes the row, clears the cookie.
  - An unknown username and a wrong password get the same 401 and cost 1 bcrypt check each.
- Admin, session required:
  - `GET /admin/me`.
  - `POST /admin/api-keys`: creates a key; the reply holds the full key.
  - `GET /admin/api-keys`: lists keys without the full key; `has_key` says whether it is stored.
    - `?q=`: text in the name, full key, or prefix, any case.
  - `GET /admin/api-keys/{id}/key`: the full key, `Cache-Control: no-store`.
  - `PATCH /admin/api-keys/{id}`: sets `enabled`.
  - `DELETE /admin/api-keys/{id}`: sets `deleted_at` and erases the secret; 404 when gone.
    - The row stays for `calls`, `crawl_jobs`, and `workers`; every list and lookup skips it.
    - The hub closes the connections of its workers with 1008; their open jobs go to the next worker.
  - `GET /admin/key-providers`: the cloud providers that take keys, with label, key example, `checks_credits`, and `credit_unit`.
  - `GET /admin/providers`: operations, page formats, and map URLs each provider takes, from the routing checks in `providers/__init__.py`.
  - `POST /admin/provider-keys`: adds a key to the pool of its `provider`; 409 names the key that holds the same value.
  - `GET /admin/provider-keys`: keys with stats; shows the last 4 characters of each key.
    - `?q=`: text in the name or full key, any case; `?provider=`: 1 provider's keys.
  - `GET /admin/provider-keys/{id}/key`: the full key, `Cache-Control: no-store`.
  - `PATCH /admin/provider-keys/{id}`: sets `enabled`.
  - `DELETE /admin/provider-keys/{id}`: the same with `deleted_at`; the same key can be added again.
    - A call that runs on it finishes; a crawl it started answers `job_key_gone`.
  - `POST /admin/provider-keys/check-credits`: checks every pool key's credits now; returns the keys.
  - `GET /admin/calls?limit=100&offset=0`: 1 page of calls, last updated first (`updated_at`, indexed); without payloads.
    - Reply: `total` (every match), `offset`, `limit` (no upper cap), `calls`.
    - Filters, combined: `status` (repeatable), `operation`, `provider`, `served_by` (`none`: nobody replied), `client`, `worker`, `q`, `since`, `until`.
    - `worker` matches the last worker and every worker in `worker_attempts`.
    - `q`: plain text in the URL or query, any case; `%` and `_` match themselves.
    - `active=true`: only queued and running calls, oldest first.
    - Each call shows the client key name and prefix, and every pool key tried with its outcome.
  - `GET /admin/calls/{id}`: 1 call with its request and response; null after cleanup or while it runs.
  - Calls show `status`, `stage`, `started_at`, `finished_at`, `updated_at`, `elapsed_seconds`, `queued_ms`, `retries`, `worker_attempts`, and `failed_workers`.
    - `queued_ms` includes the current wait of a queued call.
  - `GET /admin/stats?minutes=60`: calls that started in the last 1 to 10080 minutes (7 days); 60 by default.
    - Ended calls only: processed, passed (status below 400), failed, retries, queue wait and duration avg and p95.
    - Counts by `served_by`, and per worker try outcome from `worker_attempts`.
    - `series`: counts per bucket: 1 min up to 10 min, 5 min up to 1h, 15 min up to 6h, 1h up to 24h, 6h beyond.
    - Each bucket: `queued_ms_avg`, and `process_ms_avg`: duration minus queue wait.
    - `running` and `queued`: rows with that status now.
    - `counts`: calls by status per client key, per server, and per pool key.
      - `queued` and `running` now; `completed` and `failed` in the window; `total` sums them.
      - Server: the last one a call ran on: each worker, `self_hosted`, `cloud_api`, `cache`, `waiting` (queued), `none` (old rows).
      - Pool key: the last key a call took.
  - `GET /admin/call-counts`: the same `counts` over all time.
  - `GET /admin/cache`: TTL, its env default, entries, expired, bytes, and hits, misses, and ignored of the last 24h; per operation too.
  - `PATCH /admin/cache`: sets `ttl_seconds`, 0 to 30 days; null goes back to `CACHE_TTL_SECONDS`.
  - `GET /admin/cache/entries`: 1 page of entries, newest first, without `data`; filters `operation`, `provider`, `q`, `expired`.
  - `GET /admin/cache/entries/{id}`: 1 entry with its `data`; `DELETE` deletes it; 404 when gone.
  - `DELETE /admin/cache`: deletes entries by the filters of the entry list; no filter deletes all.
  - `GET /admin/workers`: every worker that sent a hello, online first, with its counts.
    - Live state from the hub: `status` (`ready`, `busy`, `cooldown`, `unhealthy`, `disabled`, `offline`), `pending`, `failures_in_row`, `cooldown_seconds`.
    - Heartbeat: `health_error`, `checked_at`, and `status_report`, the latest `worker_status_result`.
  - `PATCH /admin/workers/{id}`: set `enabled`; 404 for an unknown worker.
    - `proxy_id` assigns a proxy; null removes it; the same id again retries a failed apply.
  - `/admin/proxies`: `POST`, `GET`, `PATCH`, `DELETE`; replies carry `has_password`, never the password.
    - A new address or login, or a delete, goes to every worker assigned to the proxy.
  - `GET /admin/worker-jobs`: jobs running on a worker, then jobs waiting in the queue.
    - Each job: try number, failed worker names, start time on its worker, queue wait.
  - `POST /admin/worker-jobs/{id}/cancel`: the client gets 503 `job_cancelled`; 404 unless queued.
  - `POST /admin/worker-jobs/{id}/send-to-cloud`: the job runs on the key pool now; 404 unless queued.
    - The job leaves the worker queue; the call goes on as after a failure: self-hosted URL (`firecrawl`), then the next listed provider.
  - `POST /admin/worker-jobs/{id}/send-to-worker`: the job runs on `worker_id` next; 404 unless queued and the worker can take it.
- Dashboard: `/dashboard/`, static files from `dashboard/`; `/` redirects there.
  - Alpine.js 3.14.1 from `alpine.min.js`; plain HTML, CSS, and ES modules; no build step.
  - `index.html`: the page shell, `data-partial` slots, and a loading screen until the session check answers.
    - Preloads every module, partial, and `alpine.min.js`, so all start at once, not 1 level at a time.
  - `partials/`: 1 HTML file per screen or shared block; `js/partials.js` fills the slots, then `js/main.js` starts Alpine.
  - `js/pages/`: 1 `Alpine.data` component per screen; `js/components/`: logic 2 screens share.
  - `js/stores/`: app state (user, page, menu, open call, dialogs), toasts, all-time call counts.
  - `js/lib/`: formatting, badge colours, chart math, polling, clipboard, call and worker text.
  - `js/directives/`: `x-badge`, `x-trunc`, `x-ago`, `x-url`, `x-icon`, `x-clickable`.
  - `css/`: `tokens.css` holds every colour, size, and font; the other files use its variables.
  - Fonts: Inter and JetBrains Mono from Google Fonts, linked in `index.html`.
  - Icons: `favicon.svg` for tabs, `icon-192.png` for Android, `apple-touch-icon.png` for iOS.
    - The sidebar and sign-in page show `favicon.svg` as the logo.
  - Design rules: `dashboard/design_guideline.md`.
  - Calls the `/auth` and `/admin` routes with the session cookie; all through `js/api.js`.
  - Renders values with `x-text`, `x-badge`, `x-trunc`, or `x-url`, never `x-html`; names, URLs, and errors come from clients.
  - URLs: an http or https value is a link that opens in a new tab, in rows and details.
  - Pages by hash route: `#/request`, `#/workers`, `#/metrics`, `#/calls`, `#/calls/<id>`, `#/access`, `#/provider-keys`, `#/proxies`, `#/cache`, `#/settings`, `#/docs`.
    - Menu groups: Run (New request), Monitor, Manage; `#/workers` is the start page; `#/servers` opens it too.
  - Settings page: `js/pages/settings.js`, `partials/settings.html`: cache TTL.
  - Cache page: `js/pages/cache.js`, `partials/cache.html`, `partials/cache_entries.html`: stats, invalidation, and 50 entries per page.
  - New request page: `js/pages/request.js`, `js/lib/request_body.js`, `partials/request*.html`, `css/request.css`.
    - It shows only the providers that run the operation and options, from `GET /admin/providers`.
    - Send stays off while every picked provider is hidden.
    - Posts to the scraper routes with the session cookie, no key; the server runs it under `admin <username>`.
    - `js/api.js` `send` returns the status and body of any reply; scraper errors carry `error`, not `detail`.
    - The form builds the body; empty fields stay out, so the API defaults apply.
    - A crawl polls `GET /crawl/{job_id}` every 3s until `completed`, `failed`, or `cancelled`.
    - The reply, error, and crawl blocks read their value through a 1-item `x-for`, so a new send clears them without stale reads.
  - From 1024px: side menu, 200px to 320px, and content in a 1:3 split.
  - Below 1024px: a top bar with a burger; the menu slides in from the left and closes on a link click.
  - Keyboard: Tab reaches clickable rows; Enter or Space opens them.
  - Worker dialogs, `js/components/dialog.js`: focus moves inside on open, stays inside, and returns to the opener on close.
    - `worker_window`: details; `worker_proxy`: the proxy picker.
    - `js/components/delete_dialog.js`: the confirm dialog of every delete, opened with `$store.app.openDelete`.
  - Charts: a tap shows the same text as hover.
  - `/dashboard` and `/api-docs` files send `Cache-Control: no-cache`: browsers revalidate by ETag, so a deploy shows at once.
  - Provider keys tab: a provider select on the add form and as a filter; credits left (highlighted under 10% of the plan), reset date, a credit limit, and a Check credits button.
    - Exa, from `credits_used`: "$9.50 of $10.00" left of the limit; "$0.50 used" without one.
    - "1,234 of 3,000" within the plan; "1,400 (plan 1,000)" when coupon or extra credits top it.
    - Used this period shows only within the plan.
    - Click a key: its details open under it: credits, plan, used, reset, checks, state, counts, errors.
    - 1 search box: name or full key, through `GET /admin/provider-keys?q=`; runs 300ms after the last keystroke, or at once on Enter.
  - Succeeded: completed out of total calls, as a percent.
  - Calls by status, all time, with Succeeded, in each expand:
    - a client key row, a provider key row, a row of Calls by who served them, and a worker's Details.
  - Metrics tab: Calls by status tables by client, who served them, and provider key; they follow the range.
  - Access keys tab: Client keys and Worker keys sub-tabs; the open sub-tab sets a new key's kind.
    - 1 search box: name, full key, or prefix, through `GET /admin/api-keys?q=`.
  - Metrics tab: running calls every 2.5s, stats every 10s; window 1h by default, or 10m, 24h, or 7d.
    - Tiles: running, queued, processed, passed, failed, by worker, by cloud API, retries, queue wait, duration.
    - Charts: passed and failed over time, calls by who served them over time, totals by who served them, worker tries.
    - Average queue and process time per call over time: stacked columns, queue at the bottom.
    - Plain HTML and CSS bars; colors checked for color vision deficiency on the dark card surface.
  - Calls tab refreshes every 2.5s while open: 50 calls per page, last updated first.
    - First, Previous, Next, and Last buttons; the refresh keeps the page and the applied filters.
    - Filter bar: status, type, served by, client, worker, URL or query, from and to; each starts on All.
    - A picked filter runs at once, text on Apply or Enter, back to page 1; typing alone fetches nothing.
  - Call status: `queued`, `running`, `completed` (status below 400), or `failed`.
  - A row of the Calls tab opens the call in a new browser tab: `js/pages/call.js`, `partials/call.html`.
    - It reloads every 2.5s until the call ends: stage, queue wait, elapsed, worker tries so far, request.
  - Metrics tab and worker details: a call's details open under its row; Minimise or a 2nd click closes them.
  - The UI shows durations in s, m, h, and d; the API sends ms.
  - Workers tab refreshes every 2.5s while open.
    - 1 card per worker: status, enable switch, providers, Docker, proxy, running jobs.
    - Queue: send a job to a worker or the cloud, or cancel it.
    - Set proxy: a dialog that assigns a saved proxy.
    - Details: machine, health checks, containers, its last 20 calls, including ones it failed, with output, raw status report.
- `/api-docs/`: static files from `docs/`, for the dashboard Docs tab; no login, like `/docs`.
- API docs: `api_docs.py` builds the OpenAPI schema from the code.
  - Enum descriptions: the docstring of each enum in `core/enums.py` and `core/errors.py`.
  - A docstring paragraph of `- ` lines renders as a list.
  - Summary: a route docstring's first line; description: the rest.
  - Sections: route `tags`; errors: route `responses`.
  - Field descriptions: the docstring under each `DocModel` field in `schemas/`.
  - `/docs` and `/openapi.json` serve it live.
  - Its server URL is `PUBLIC_URL` from `.env`; unset: `http://127.0.0.1:8060`.
  - `python main.py --api-docs` writes `docs/openapi.json`, `docs/api-reference.md`, and a Postman collection.
    - They hold `PUBLIC_URL` of the machine that wrote them; the docs test renders with that URL.
- Worker: `WS /ws/worker`, protocol v7 in [`../docs/websocket_protocol.md`](../docs/websocket_protocol.md).
  - Handshake: `X-Protocol-Version: 7`, else 400; an enabled `worker` key as `Authorization: Bearer`, else 401.
  - The first message must be a valid `hello` within 10s, else close 1008.
  - A newer connection of the same worker replaces the old one, which closes with 4000.
  - `services/worker_hub.py` parses hello, holds the open connections and the queue, and picks workers.
  - `services/worker_proxies.py` applies a proxy, 1 at a time per connection:
    - pauses the worker; new jobs wait, running ones get up to 300 seconds to end
    - sends `config_set`, then `docker_up`; tries again while the worker is `busy`
    - reads `config_get` to check the proxy is set, then resumes the worker
    - on each connect, a worker with a proxy stays paused until this check passes or fails
    - after a failed apply the worker takes jobs again; `proxy.error` says why
    - `serves(provider)`: a usable worker runs the provider; routing and the call runner ask it.
    - Hub state lives on the event loop; sync routes wait on it through `run_coroutine_threadsafe`.
    - Worker socket database calls use their own 4-thread executor; waiting jobs hold the shared pool.
    - `run` takes the caller's id as the job id and returns `JobRun`: each try's result and the total queue wait.
    - Each `WorkerResult` holds its queue wait, round trip, and the worker's `duration_ms`.
  - `run` calls `on_event` in the caller's thread for each job change: running on a worker, a try's end, back in the queue.
    - `services/call_runner.py` writes each one to the call's row.
  - `utils/active_calls.py` holds the ids of calls this server runs; a thread stamps their `updated_at` every `CALL_UPDATE_SECONDS`.
  - A late `fetch_result` or `map_result` for a timed out job frees the slot it held.

## Storage

- Postgres 16 in Docker.
- Data directory bind-mounted to `./data/postgres`, ignored by git.

## Deployment

- `deployment/deploy.sh` ships this folder as it is on disk, minus `.gitignore` matches, over ssh to `$DEPLOY_HOST:/opt/scraper_manager`.
- On the server it replaces the files, installs `requirements.txt` into `.venv`, installs `deployment/scraper_manager.service`, then restarts it.
- The systemd service runs as root:
  - `ExecStartPre`: `docker compose up -d --wait`, then `alembic upgrade head`.
  - `ExecStart`: `python main.py --serve`.
- A deploy keeps `.env`, `.venv`, and `data/` on the server.
- `deploy.sh` reads the server `.env` first; it cancels when `REQUIRED_ENV_KEYS` (`PUBLIC_URL`) lack a value.
- `deploy.sh` asks before it uploads; every server prompt needs `yes` typed, then Enter.
- `deployment/migrate.sh` runs Alembic on the server over ssh, with the server's `.env`; every action asks before it connects.
  - `upgrade`: lists pending migrations, asks again, then runs `alembic upgrade head`.
  - `current`: shows the server's revision. `down`: shows the revision, asks again, then `alembic downgrade -1`.
- Both scripts default to that host and folder; `DEPLOY_HOST` and `DEPLOY_DIR` override them.

## Container

- `Dockerfile` builds the server image: `python:3.12-slim`, `requirements.txt`, source in `/app`.
  - `SERVER_HOST=0.0.0.0`, `SERVER_PORT=8060`; `HEALTHCHECK` calls `GET /health`.
- `docker-entrypoint.sh` runs `alembic upgrade head` before `python main.py --serve`.
  - `DB_MIGRATE_ON_START=false` skips it.
  - `/app/.env` as a folder, from a missing host file: it exits with an error.
- Settings: env vars, then `/app/.env`, then code defaults; `load_dotenv` keeps env vars.
- `compose.server.yml` adds the `server` service to `docker-compose.yml`:
  - waits for the `postgres` healthcheck; `DB_URL` points at `postgres:5432`
  - mounts `./.env` read-only; publishes `127.0.0.1:${SERVER_PORT}`
  - `restart: unless-stopped`
- `docker-compose.example.yml` runs the published image and Postgres on a host without the repo:
  - `.env` beside it reaches the server through `env_file`
  - `DB_URL` comes from `POSTGRES_PASSWORD`; Postgres publishes no port
- `.github/workflows/scraper-manager-image.yml` publishes `ghcr.io/lumirank/scraper-manager`:
  - runs on a `scraper-manager-v*` tag, or by hand
  - an `-rc.N` tag pushes no `latest` or `X.Y`
  - builds `linux/amd64` and `linux/arm64`
- `docs/docker-guide.md` covers build, run, update, and publish; `.dockerignore` keeps it out of the image.

## Crawl4AI Requests

- `providers/crawl4ai/fields.py` maps our scrape fields to a Crawl4AI `POST /crawl` body, and 1 result back to our page.
  - `unsupported_reason`: format `json` or `headers`; the Crawl4AI server refuses request headers.
  - `scrape_body`: `BrowserConfig` viewport 1920x1080, Firecrawl's desktop size.
  - `scrape_body`: a screenshot without `wait_for_ms` waits `SCREENSHOT_WAIT_SECONDS` (5) after load, so hero media and animations finish.
  - `scrape_body`: a screenshot sets `remove_consent_popups`, so cookie consent windows do not cover the page.
  - `scrape_body`: `CrawlerRunConfig` params: `cache_mode` `bypass`, `screenshot`, `scan_full_page` for `screenshot_options.full_page`, `css_selector` from `include_tags`, `excluded_selector` from `exclude_tags`, `excluded_tags` for `only_main_content`, `delay_before_return_html`, `page_timeout`.
  - `read_scrape(result, formats)`: `markdown.raw_markdown`, `cleaned_html` as `html`, `html` as `raw_html`, link hrefs, screenshot as a data URL; None when a requested format is missing.
    - Without `quality`, a screenshot that is not a PNG counts as missing: Crawl4AI draws a capture error on a JPEG.
    - With `quality`, the worker sends a JPEG and drops capture errors.
- `services/worker_hub.py` `crawl4ai_scrape_message` turns the body into a `fetch` with `provider: crawl4ai`.
  - `screenshot_options.quality` goes as the job's `screenshot_quality`.
- `map_body` maps our map fields to a `DomainMapper` job; `crawl4ai_map_message` turns it into a `map`.
  - `sitemap`: `include` is `sitemap+homepage+probe`, `skip` is `homepage+probe`, `only` is `sitemap`.
  - `include_subdomains` adds `crt`: certificate logs and common subdomain names.
  - `search` sets `query` and `extract_head`: 1 request per URL found, to rank by title.
  - Without `search`, the worker reads the title and description of the returned URLs only.
  - `source_timeout`: 30 seconds, or a third of `timeout_ms` when shorter.
  - The worker's reply has the shape of Firecrawl's; `firecrawl_fields.read_map` reads it.
- Wait for a worker reply: `timeout_ms` plus `FIRECRAWL_TIMEOUT_MARGIN_SECONDS`, else `FIRECRAWL_DEFAULT_TIMEOUT_SECONDS`.

## Firecrawl Requests

- `providers/firecrawl/fields.py` maps our snake_case fields to Firecrawl v2 bodies, and Firecrawl replies back to ours.
  - `screenshot_options` sends format `{"type": "screenshot", "fullPage": true, "quality": 80}`, with only the set options.
  - `scrape_body`, `map_body`, `search_body`, `crawl_body`; `read_scrape`, `read_map`, `read_search`, `read_crawl_started`, `read_crawl_status`.
  - A reader returns None when the reply lacks its data.
- `providers/firecrawl/client.py` sends every Firecrawl request.
  - `post_self_hosted(path, body, read)` posts to `SELF_HOSTED_FIRECRAWL_URL/<path>`, with `SELF_HOSTED_FIRECRAWL_API_KEY` as Bearer when set.
    - Raises `SelfHostedError` on a connect error, timeout, 4xx, 5xx, non-JSON reply, `success: false`, no data, or a missing requested format.
  - `send_with_key(operation, body, api_key)` posts to `FIRECRAWL_BASE_URL/<operation>`; every cloud client has one.
    - 402 raises `KeySpentError`, 429 raises `KeyRateLimitError`; the pool moves to the next key.
  - `call_firecrawl` and `call_self_hosted` reach a crawl on the Firecrawl that runs it, with the key that started it.
  - Wait for a reply, from Firecrawl or a worker: the body's `timeout` plus `FIRECRAWL_TIMEOUT_MARGIN_SECONDS` (15).
    - No `timeout`: `FIRECRAWL_DEFAULT_TIMEOUT_SECONDS`, Firecrawl's longest timeout plus the margin, 315s.
  - `self_hosted_skip_reason(operation, formats)` names what is in `SELF_HOSTED_UNSUPPORTED`.
- `services/call_runner.py` `run_request` runs scrape, map, search, and crawl start the same way: route, workers, self-hosted, pool, log, reply.
  - `services/pool_runner.py` maps pool outcomes and provider replies to our failures.
  - Pool outcomes: all keys out of credits 402, all rate limited past the wait 429 with `Retry-After`, no enabled key 503, provider unreachable 502.
  - Provider replies: 400 or 422 to 400, 408, 504, or no reply in time to 504, other 4xx and 5xx to 502.
  - Crawl start stores a `crawl_jobs` row with `served_by` and the pool key.
- Crawl polls and cancels save the job's last status; the call log keeps the crawl start.
- A provider 5xx, 401, or 403 counts as a failure on the pool key; a 4xx caused by the body does not.
- FastAPI runs the sync route in AnyIO's thread pool, 40 threads by default, so at most 40 scrapes run at once.
- Every call stores its request body and the response the client got, proxy errors included.
- A failed log write is logged; the client still gets its reply.
- The server lifespan starts a daemon thread: deletes old payloads at start, then every hour.

## Provider Key Pools

- Keys live in Postgres only; admins add them on the dashboard or through `POST /admin/provider-keys`.
- A provider takes keys when its `ProviderSpec` in `providers/__init__.py` has a `KeyPoolSpec`:
  - `label` and `key_example`: what the dashboard shows
  - `credit_unit`: `credits` or `usd`
  - `send`: runs 1 operation with 1 key; raises for a spent or rate limited key
  - `credit_usage`: reads 1 key's credits; None when the provider has no check
  - `reply_cost`: the cost a reply names; None counts the balance drop between checks
- To add a cloud provider, give its spec a `KeyPoolSpec`; the page, routes, and pool then take its keys.
- `providers/key_pool.py`: `call_with_key(provider, request, attempts=None)` runs `request(key)` with the provider's next free key.
  - Appends a `KeyAttempt` per key taken to `attempts`, with its outcome.
  - Free: enabled, not sleeping, not spent, under its credit limit.
  - Picks the key used longest ago, so keys rotate round robin.
  - Each pick locks the row with `SKIP LOCKED` until it stamps `last_used_at`, so 2 picks at once get different keys.
  - The lock ends before the request runs; with more requests than keys, 1 key serves several at once.
- `KeyRateLimitError`: the key sleeps for `Retry-After`, 60s when missing, 1s minimum; the next key runs.
- `KeySpentError`: the key rests 900s, or its `rest_seconds`, then gets 1 more try; the next key runs.
- Any other error: counted on the key, then raised.
- No free key: waits for the earliest wake, up to `max_wait_seconds`, `PROXY_KEY_WAIT_SECONDS` by default.
  - Raises `KeyPoolExhaustedError` when no key is enabled, all are spent or at their limit (`spent=True`), or the wait runs out (`retry_after_seconds` set).

## Tests

- `pytest` runs against the `scraper_manager_test` database in the same Postgres.
  - `TEST_DB_NAME` names another one, so several `pytest` runs can go at once.
- `tests/conftest.py` creates it, migrates it to head, and empties every table before each test.
- Every test uses the default `SELF_HOSTED_UNSUPPORTED`, `json,screenshot,search`, whatever the local `.env` says.
- `tests/fake_firecrawl.py` is a local HTTP server with a scripted reply per key; no real key is used.
- `conftest.py` turns the response cache off; `test_cache.py` turns it on and covers it.
- `test_key_pool.py` covers the pool.
- `test_scrape.py` covers field mapping, the reply shape, error codes, and 422s.
- `test_map_and_search.py` covers map on the self-hosted Firecrawl and search skipping it.
- `test_crawl.py` covers crawl polls and cancel reaching the Firecrawl and pool key that started the crawl.
- `test_self_hosted.py` covers self-hosted first, the format skip, and each fallback.
- `test_call_payloads.py` covers stored payloads, the detail route, and retention.
- `test_dashboard.py` covers full key display and its login check.
- `test_api_docs.py` fails while `docs/` is stale or a route or field lacks a docstring.
- `test_workers.py` also covers running call rows, queue wait, worker tries, retries, and `/admin/stats` counts.
- `test_proxies.py` covers proxy routes, and the apply: paused jobs, reconnects, retries, failures, edits, deletes.
- `test_key_deletes.py` covers key deletes: refused keys, disconnected workers, the call log, and calls in flight.
- `test_request_proxy.py` covers address forms, the job's proxy, the call log, the cache key, and refusals.
- `test_workers.py` covers Crawl4AI: worker-only runs, map jobs, the reply mapping, per-provider heartbeat.
- `test_workers.py` covers `providers`: list order, unsupported providers skipped, failover, `provider_fallback`, a final 400, `DEFAULT_PROVIDERS`, `no_provider_available`, instance ids, 422s.
- `test_call_payloads.py` also covers the start-up cleanup of calls a stop left running.
