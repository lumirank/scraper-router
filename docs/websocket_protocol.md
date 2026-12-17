# Websocket Protocol

Messages between `scraper_manager` and `worker_shell`.

## Rules

- Every message carries a `type` and a protocol `version`.
- A breaking change bumps the version.
- Update the server and the worker in the same piece of work as a protocol change.

## Version

- Current: `3`.
- v2 adds control requests and the `unsupported` reply.
- v3 adds `map` jobs, with `map_rejected` and `map_result`.

## Connection

- The worker opens the websocket to the server; the server never dials the worker.
- Handshake headers:
  - `Authorization: Bearer <worker API key>`
  - `X-Protocol-Version: 3`
- The server refuses a bad key with HTTP 401 on the handshake.
- Frames are UTF-8 JSON text.
- Keepalive uses websocket ping and pong frames, not JSON messages.
- The worker reconnects with exponential backoff and jitter.

## Messages

### `hello` (worker to server)

- First message after each connect.

```json
{"type": "hello", "version": 3, "worker_id": "home-pc", "queue_capacity": 4, "concurrency": 4, "queued": 0}
```

- `queue_capacity`: max jobs waiting in the worker queue.
- `concurrency`: jobs the worker runs on Firecrawl at once.
- `queued`: jobs waiting or running at connect time.
- These counts cover `fetch` and `map` jobs together.

## Jobs

- `fetch` and `map` are jobs; both go into 1 worker queue.
- They share `queue_capacity`, `concurrency`, and the `job_id` duplicate check.
- A `job_id` is unique across `fetch` and `map`.
- Each accepted job gets 1 `<type>_result`; a refused job gets `<type>_rejected`.

### `fetch` (server to worker)

- Asks the worker to scrape 1 URL.

```json
{"type": "fetch", "version": 3, "job_id": "a1b2", "url": "https://example.com", "options": {"formats": ["markdown"]}}
```

- `job_id`: non-empty string, unique per job.
- `options`: optional object; the worker sends it as the Firecrawl scrape body.
- The worker overwrites `options.url` with `url`.

### `fetch_rejected` (worker to server)

- The worker does not queue the job.

```json
{"type": "fetch_rejected", "version": 3, "job_id": "a1b2", "reason": "queue_full", "detail": ""}
```

- `reason` values:
  - `queue_full`: the queue holds `queue_capacity` jobs.
  - `duplicate`: a job with this `job_id` is queued or running.
  - `invalid`: bad fields or unsupported `version`; `detail` says why.
- `job_id` is `null` when the message had no usable `job_id`.

### `fetch_result` (worker to server)

- Sent once per accepted job.

```json
{"type": "fetch_result", "version": 3, "job_id": "a1b2", "success": true, "status_code": 200, "data": {"markdown": "..."}, "error": null, "duration_ms": 1830}
```

- `data`: the `data` field of the Firecrawl response; `null` on failure.
- `status_code`: Firecrawl HTTP status; `null` when Firecrawl was unreachable.
- `error`: Firecrawl error text or the transport error; `null` on success.
- A result produced while disconnected goes out after the next `hello`.
- The server dedupes results by `job_id`.

### `map` (server to worker)

- Asks the worker for the URLs of 1 site, through Firecrawl map.

```json
{"type": "map", "version": 3, "job_id": "c3d4", "url": "https://example.com", "options": {"search": "pricing", "limit": 100, "sitemap": "include", "includeSubdomains": false}}
```

- `job_id`: non-empty string, unique per job.
- `options`: optional object; the worker sends it as the Firecrawl `/v2/map` body.
  - Firecrawl fields: `search`, `sitemap` (`skip`, `include`, `only`), `includeSubdomains`, `ignoreQueryParameters`, `ignoreCache`, `limit`, `timeout`, `location`.
- The worker overwrites `options.url` with `url`.

### `map_rejected` (worker to server)

- The worker does not queue the job; fields and `reason` values match `fetch_rejected`.

```json
{"type": "map_rejected", "version": 3, "job_id": "c3d4", "reason": "duplicate", "detail": ""}
```

### `map_result` (worker to server)

- Sent once per accepted `map` job.

```json
{"type": "map_result", "version": 3, "job_id": "c3d4", "success": true, "status_code": 200, "data": {"links": [{"url": "https://example.com/pricing", "title": "Pricing", "description": "Plans and prices"}]}, "error": null, "duration_ms": 2410}
```

- `data.links`: the `links` field of the Firecrawl response; each link has `url` and optional `title` and `description`.
- `data`: `null` on failure.
- `status_code`, `error`: as in `fetch_result`.

## Control Requests

- The server sends a control request to read or change worker state.
- Each request carries a `request_id`: non-empty string, unique per request.
- The worker replies once with `<type>_result`, carrying the same `request_id`.
- Requests run in parallel with jobs; replies can arrive in any order.
- A reply produced while disconnected goes out after the next `hello`.

### Result Fields

- Every `<type>_result` carries these fields:

```json
{"type": "docker_up_result", "version": 3, "request_id": "r1", "success": true, "reason": null, "error": null, "duration_ms": 41200}
```

- `success`: `true` when the request finished.
- `reason`: `null` on success; else 1 of:
  - `invalid`: bad fields or unsupported `version`; `error` says why.
  - `busy`: another `docker_up`, `docker_down`, or `docker_restart` runs.
  - `failed`: a docker command failed; `error` holds its output.
  - `timeout`: the Firecrawl API did not answer within `timeout_seconds`.
- `error`: text for the failure; `null` on success.
- `duration_ms`: time from receipt to reply.
- Type-specific fields follow; a failed `docker_*` request still carries `docker` and `firecrawl` when the worker can read them.

### Shared Objects

- `docker`: state of the Firecrawl compose stack.

```json
{"overall": "running", "error": "", "containers": [{"service": "api", "name": "worker_shell-api-1", "state": "running", "health": "", "status": "Up 5 minutes", "image": "ghcr.io/firecrawl/firecrawl:latest", "ok": true}]}
```

- `overall`: `running` (all `ok`), `partial`, `stopped` (none `ok`), or `unknown`.
- `error`: why the state is `unknown`; empty otherwise.
- `containers`: 1 entry per compose service, sorted by `service`.
  - `state`: Docker state, e.g. `running`, `exited`; `missing` when no container exists.
  - `health`: `healthy`, `unhealthy`, `starting`, or empty without a healthcheck.
  - `ok`: `state` is `running` and `health` is empty or `healthy`.
- `firecrawl`: the local Firecrawl API.

```json
{"url": "http://localhost:3002", "api_up": true}
```

- `api_up`: the API answered an HTTP request within 3 seconds.

### `worker_status` (server to worker)

- Runs every health check and returns the full worker state.

```json
{"type": "worker_status", "version": 3, "request_id": "r1", "scrape_test": false, "scrape_url": "https://example.com"}
```

- `scrape_test`: optional; `true` scrapes `scrape_url` through local Firecrawl. Default `false`.
- `scrape_url`: optional; `http` or `https` URL. Default `https://example.com`.
- Reply `worker_status_result` adds:

```json
{
  "healthy": true,
  "checks": [{"name": "config", "ok": true, "detail": "required keys set"}],
  "worker": {"worker_id": "home-pc", "worker_version": "0.1.0", "protocol_version": 3, "pid": 4120, "started_at": 1764830000.5, "uptime_seconds": 3600},
  "connection": {"server": "wss://host:20202/ws/worker", "state": "connected", "since": 1764830001.2, "last_error": null},
  "service": {"active": "active", "enabled": "enabled", "under_systemd": true, "in_container": false, "restart_on_exit": true},
  "queue": {"capacity": 4, "concurrency": 4, "queued": 2, "running": 4, "outbox": 0},
  "jobs": {"ok": 120, "failed": 3, "last_job_at": 1764833500.1, "last_job_error": null},
  "config": {"missing": [], "pending_restart": [], "firecrawl_tag": "2.11.895"},
  "system": {"hostname": "home-pc", "os": "Linux-6.8.0-x86_64", "python": "3.12.3", "cpu_count": 8, "load_avg": [0.5, 0.4, 0.3], "memory_total_mb": 15691, "memory_available_mb": 9155, "disk_total_gb": 501.9, "disk_free_gb": 46.3},
  "docker_engine": {"available": true, "server_version": "27.3.1", "compose_version": "2.29.7", "error": ""},
  "docker": {"overall": "running", "error": "", "containers": []},
  "docker_busy": null,
  "firecrawl": {"url": "http://localhost:3002", "api_up": true, "latency_ms": 12, "tag": "2.11.895", "scrape_test": null}
}
```

- `healthy`: every check is `ok`.
- `checks`: 1 entry per check, in this order:
  - `config`: `WORKER_API_KEY` is set, in `.env` or as an env var; `SERVER_WS_URL` defaults to `ws://127.0.0.1:8060/ws/worker`.
  - `config_applied`: `.env` with env vars on top matches the settings the worker loaded.
  - `docker`: Docker engine and Compose v2 answer.
  - `containers`: every Firecrawl container is `ok`.
  - `firecrawl_api`: the Firecrawl API answers.
  - `disk`: at least 5 GB free on the worker disk.
  - `memory`: at least 10% memory available.
  - `queue`: the queue has a free slot.
  - `scrape_test`: the test scrape succeeded; only with `scrape_test: true`.
- `connection.state`, `since`, `last_error`: from the worker connection loop.
- `service.under_systemd`: `true` when systemd runs the worker.
- `service.in_container`: `true` when the worker runs in its Docker container.
- `service.restart_on_exit`: `true` when systemd or the container restart policy starts the worker after exit; `worker_restart` needs it.
- `jobs`: counts since the worker process started; `last_job_error` is the error of the last job, `null` on success.
- `config.pending_restart`: `.env` keys changed since the worker started.
- `docker_busy`: the running `docker_*` action, or `null`.
- `firecrawl.latency_ms`: API answer time; `null` when the API is down.
- `firecrawl.scrape_test`: `null`, or `{"url", "success", "status_code", "error", "duration_ms"}`.

### `docker_status` (server to worker)

```json
{"type": "docker_status", "version": 3, "request_id": "r2"}
```

- Reply `docker_status_result` adds `docker` and `firecrawl`.

### `docker_up` (server to worker)

- Runs `docker compose up -d`.

```json
{"type": "docker_up", "version": 3, "request_id": "r3", "pull": false, "wait": true, "timeout_seconds": 120}
```

- `pull`: optional; `true` runs `docker compose pull` first. Default `false`.
- `wait`: optional; `true` waits until the Firecrawl API answers. Default `true`.
- `timeout_seconds`: optional; max wait, in `(0, 900]`. Default `120`.
- Reply `docker_up_result` adds `docker` and `firecrawl`.

### `docker_down` (server to worker)

- Runs `docker compose down`.

```json
{"type": "docker_down", "version": 3, "request_id": "r4"}
```

- Reply `docker_down_result` adds `docker` and `firecrawl`.
- Queued and running `fetch` jobs fail until the next `docker_up`.
- The server stops sending `fetch` to the worker until then.

### `docker_restart` (server to worker)

- Runs `docker compose down`, then `docker compose up -d`.

```json
{"type": "docker_restart", "version": 3, "request_id": "r5", "wait": true, "timeout_seconds": 120}
```

- `wait`, `timeout_seconds`: as in `docker_up`.
- Reply `docker_restart_result` adds `docker` and `firecrawl`.

### `docker_logs` (server to worker)

- Reads the last log lines of 1 compose service.

```json
{"type": "docker_logs", "version": 3, "request_id": "r6", "service": "api", "tail": 100}
```

- `service`: optional; a compose service name. Default `api`.
- `tail`: optional; lines to return, in `[1, 2000]`. Default `100`.
- Reply `docker_logs_result` adds:

```json
{"service": "api", "tail": 100, "logs": "api-1  | ...\n"}
```

- An unknown `service` fails with `reason` `invalid`.

### `config_get` (server to worker)

- Reads `worker_shell/.env`, with env vars on top for its keys and the `.env.example` keys.

```json
{"type": "config_get", "version": 3, "request_id": "r7"}
```

- Reply `config_get_result` adds:

```json
{"settings": {"SERVER_WS_URL": "wss://host:20202/ws/worker", "WORKER_API_KEY": "sc_a****", "QUEUE_CONCURRENCY": "4"}, "pending_restart": [], "aliases": {"api_key": "WORKER_API_KEY", "concurrency": "QUEUE_CONCURRENCY"}}
```

- `settings`: every `.env` key, env var value first; secrets show only their first 4 characters.
- `pending_restart`: keys changed since the worker started.
- `aliases`: short names `config_set` accepts, mapped to `.env` keys.

### `config_set` (server to worker)

- Writes settings to `worker_shell/.env`.

```json
{"type": "config_set", "version": 3, "request_id": "r8", "settings": {"concurrency": 8, "firecrawl_tag": "2.11.895"}, "restart": true}
```

- `settings`: required, non-empty object.
  - Key: a short name from `aliases`, or any `.env` or `.env.example` key, any case.
  - Value: 1-line string, number, or bool; numbers and bools become strings.
- `restart`: optional; `true` restarts the worker after the reply. Default `false`.
- The worker checks every setting first; 1 bad setting fails the request with `reason` `invalid` and writes nothing.
- Reply `config_set_result` adds:

```json
{"updated": {"QUEUE_CONCURRENCY": "8", "FIRECRAWL_TAG": "2.11.895"}, "pending_restart": ["FIRECRAWL_TAG", "QUEUE_CONCURRENCY"], "restarting": true, "restart_error": null}
```

- `updated`: written keys, secrets masked; `firecrawl_port` also writes `FIRECRAWL_URL`.
- `restarting`: `true` when the worker restarts after this reply.
- `restart_error`: why `restart` did not run; the settings stay written.
- New settings apply on the next worker start.
- Firecrawl settings like `FIRECRAWL_TAG` apply on the next `docker_up`, `docker_restart`, or worker restart.
- A wrong `SERVER_WS_URL` or `WORKER_API_KEY` cuts the worker off after restart; fix it on the machine with `worker-shell set`.

### `worker_restart` (server to worker)

- Restarts the worker process.

```json
{"type": "worker_restart", "version": 3, "request_id": "r9"}
```

- Reply `worker_restart_result` adds `{"restarting": true}`.
- The worker sends its outbox for up to 10 seconds, then exits; systemd or the container restart policy starts it again.
- On start, systemd or the container entrypoint runs `docker compose up -d`; changed Firecrawl images and settings apply then.
- Queued jobs are lost; the server resends them.
- Fails with `reason` `failed` when `service.restart_on_exit` is `false`.
- The worker reconnects and sends `hello`.

### Concurrency

- `docker_up`, `docker_down`, and `docker_restart` run 1 at a time.
- A second one during a running one fails at once with `reason` `busy`.
- Other requests run at any time.

## Other Messages

### `unsupported` (worker to server)

- Reply to a message with an unknown `type`.

```json
{"type": "unsupported", "version": 3, "message_type": "reboot", "request_id": "r10"}
```

- `request_id`: copied from the message; `null` when it had none.
- The worker drops frames that are not a JSON object with a string `type`.
