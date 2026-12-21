# scraper_manager API guide

Version 1. Scraper providers through 1 API: scrape, map, search, and crawl with our own fields, in 1 reply shape, whichever provider ran it.

- `firecrawl`: every route; workers, a self-hosted Firecrawl, or the Firecrawl API.
- `crawl4ai`: scrape only; Crawl4AI on workers only.

- [The client key](#the-client-key)
- [Overview](#overview)
- [Authentication](#authentication)
- [Conventions](#conventions)
- [Routes](#routes)
- [Page fields](#page-fields)
- [Scrape](#scrape)
- [Map](#map)
- [Search](#search)
- [Crawl](#crawl)
- [Routing](#routing)
- [Errors](#errors)
- [Quickstart](#quickstart)
- [Postman](#postman)
- [Python example](#python-example)
- [Configuration](#configuration)
- [How these docs stay current](#how-these-docs-stay-current)

## The client key

- A client key lets a service send scrapes.
- Keys look like `sc_` (client) or `sf_` (worker) plus 43 random url-safe characters.
- Create one in the dashboard: Access keys tab, a name, kind `client`, Generate key.
  - Or `POST /admin/api-keys` with `{"name": "...", "kind": "client"}` while signed in.
- The dashboard shows the full key at any time: the eye button.
- Revoke a key: untick Enabled in the dashboard, or `PATCH /admin/api-keys/{key_id}` with `{"enabled": false}`.
  - Requests with it get `401` until it is enabled again.
- Kind `worker` is for self-hosted workers; scrape routes refuse it.

## Overview

### Base URL

| Environment | Base URL |
|---|---|
| Local development | `http://127.0.0.1:8060` |
| Production | `https://scraper.example.com` |

- The server's `PUBLIC_URL` in `.env` sets the URL Swagger (`/docs`), `openapi.json`, and Postman call.

### Concepts

- **Operation:** scrape, map, search, or crawl; each has its own route: `/scrape`, `/map`, `/search`, `/crawl`.
- **Provider:** the scraper a request runs on: `firecrawl` (default) or `crawl4ai`; the body's `provider` field.
- **Worker:** a machine that runs `worker_shell` and 1 or both providers; it connects to the server.
- **Self-hosted Firecrawl:** our own Firecrawl; it runs a Firecrawl request first when it supports it.
- **Pool key:** a Firecrawl API key the server holds; clients never see it.
- **Call:** 1 request, logged with its request, reply, and the pool keys tried.
- **Job:** 1 crawl; it runs in the background on the Firecrawl that started it.

### Endpoints

- Every endpoint, body, and reply: [api-reference.md](api-reference.md).
- The running server serves the same schema at `/docs` and `/openapi.json`.

## Authentication

| Routes | Send |
|---|---|
| `/scrape`, `/map`, `/search`, `/crawl`, `/client/me` | `Authorization: Bearer <client key>` or `X-API-Key: <client key>` |
| `/admin/...` | The `scraper_manager_session` cookie from `POST /auth/login` |
| `/health`, `/auth/login`, `/auth/logout` | Nothing |

- Dashboard users come from `python main.py --create-user <username>`.
- A session lasts `AUTH_SESSION_TTL_HOURS`, 168 by default.

## Conventions

- **JSON.** Send `Content-Type: application/json`; replies are JSON.
- **snake_case.** Every request and reply field.
- **Strict bodies.** An unknown field gets `422`, so a typo never passes silently.
- **Timestamps** are ISO 8601 in UTC with an offset, such as `2026-12-03T09:30:00.123456+00:00`.
- **IDs.** Keys have UUIDs; calls have integer ids.
- **Partial updates.** `PATCH` takes only `enabled`.
- **No deletes.** Disable a key instead.
- **Versioning.** New endpoints and reply fields can appear within version 1; ignore fields you do not know.

## Routes

| Route | What it does | Providers | Self-hosted first |
|---|---|---|---|
| `POST /scrape` | Scrape 1 page. | `firecrawl`, `crawl4ai` | Yes |
| `POST /map` | List a site's URLs. | `firecrawl` | Yes |
| `POST /search` | Search the web; scrape the results with `formats`. | `firecrawl` | No by default |
| `POST /crawl` | Start a crawl; returns a `job_id` at once. | `firecrawl` | Yes |
| `GET /crawl/{job_id}` | Crawl progress and pages. | `firecrawl` | Where it started |
| `DELETE /crawl/{job_id}` | Cancel a crawl. | `firecrawl` | Where it started |

- Every body takes `provider`, `firecrawl` by default; another provider on a route gets `400 provider_unsupported`.
- Every success: `{"success": true, "call_id": 42, "provider": "firecrawl", "served_by": "self_hosted", "data": {...}}`.
  - `served_by` is `worker`, `self_hosted`, or `firecrawl_api`; `data` has the same shape each way.
  - `worker` appears on scrapes and maps only; `crawl4ai` is always `worker`.
  - `worker`: a connected worker ran it, on the provider the request named.
  - `call_id` finds the call in the dashboard, Calls tab; crawl polls and cancels have none.

## Page fields

Scrape and crawl read each page with these fields:

| Field | Type | Default | What it does |
|---|---|---|---|
| `formats` | list | `["markdown"]` | Any of `markdown`, `html`, `raw_html`, `links`, `screenshot`, `json`. |
| `json_schema` | object | none | JSON Schema the `json` result follows. |
| `json_prompt` | string | none | What to extract into the `json` result. |
| `only_main_content` | bool | `true` | Drop headers, navigation, and footers. |
| `include_tags` | list of strings | none | Keep only these HTML tags, classes, or ids. |
| `exclude_tags` | list of strings | none | Remove these HTML tags, classes, or ids. |
| `wait_for_ms` | int, 0 to 60000 | none | Wait after a page loads, before reading it. |
| `timeout_ms` | int, 1000 to 300000 | none | Give up on a page after this long. |
| `headers` | object | none | HTTP headers sent to each page, such as a cookie. |

- `json` needs `json_schema` or `json_prompt`; either one without `json` gets `422`.
- `crawl4ai` takes every field except `headers` and format `json`; either gets `400 provider_unsupported`.
  - `html` is Crawl4AI's cleaned HTML; `raw_html` its full HTML; `screenshot` a `data:image/png;base64,` URL.
  - `only_main_content` drops `header`, `nav`, `footer`, and `aside` tags.
  - `metadata.language` is always null.
- A page in a reply:

```json
{
  "markdown": "# Example Domain ...",
  "html": null,
  "raw_html": null,
  "links": null,
  "screenshot": null,
  "json": null,
  "warning": null,
  "metadata": {
    "title": "Example Domain",
    "description": null,
    "language": "en",
    "source_url": "https://example.com",
    "url": "https://example.com/",
    "status_code": 200,
    "content_type": "text/html"
  }
}
```

- A format you did not request is `null`.
- `metadata.status_code` is the page's own status; a page's 404 is still a successful scrape.

## Scrape

`POST /scrape`: `url` plus the page fields. `data` is 1 page.

```json
{
  "url": "https://example.com/product/1",
  "formats": ["markdown", "json"],
  "json_schema": {"type": "object", "properties": {"price": {"type": "number"}}},
  "timeout_ms": 60000
}
```

- On Crawl4AI:

```json
{
  "url": "https://example.com/product/1",
  "provider": "crawl4ai",
  "formats": ["markdown", "links"]
}
```

## Map

`POST /map` lists a site's URLs without scraping them.

| Field | Type | Default | What it does |
|---|---|---|---|
| `url` | string | required | The site. |
| `search` | string | none | Order the URLs by relevance to this text. |
| `limit` | int, 1 to 100000 | Firecrawl's 5000 | Most URLs to return. |
| `include_subdomains` | bool | `true` | Include URLs on subdomains. |
| `ignore_query_parameters` | bool | `true` | Treat URLs that differ only by query string as 1. |
| `sitemap` | string | `include` | `include` the sitemap, `skip` it, or use `only` the sitemap. |
| `timeout_ms` | int | none | Give up after this long. |

- `data`: `{"links": [{"url": "...", "title": "...", "description": "..."}]}`.

## Search

`POST /search` searches the web.

| Field | Type | Default | What it does |
|---|---|---|---|
| `query` | string, up to 500 | required | What to search for. |
| `limit` | int, 1 to 100 | `10` | Most results per source. |
| `sources` | list | `["web"]` | Any of `web`, `news`, `images`. |
| `time_range` | string | none | `hour`, `day`, `week`, `month`, or `year`. |
| `country` | string | none | 2 letter country code, such as `US`. |
| `location` | string | none | Place, such as `San Francisco,California,United States`. |
| `include_domains` | list | none | Only results from these domains. |
| `exclude_domains` | list | none | No results from these domains; not with `include_domains`. |
| `formats` | list | none | Scrape each web and news result: `markdown`, `html`, `raw_html`, `links`, `screenshot`. |
| `only_main_content` | bool | `true` | With `formats`, drop headers, navigation, and footers. |
| `timeout_ms` | int | none | Give up after this long. |

- `data`: `{"web": [...], "news": [...], "images": [...], "warning": null}`; a source not requested is `null`.
  - A web result: `url`, `title`, `description`, and `page` (a page, or `null` without `formats`).
  - A news result: `url`, `title`, `snippet`, `date`, `image_url`, `position`, `page`.
  - An image result: `url`, `title`, `image_url`, `image_width`, `image_height`, `position`.
- Without `formats`, a search costs fewer Firecrawl credits.

## Crawl

`POST /crawl` starts a crawl and returns at once.

| Field | Type | Default | What it does |
|---|---|---|---|
| `url` | string | required | Where the crawl starts. |
| `limit` | int, 1 to 10000 | `100` | Most pages to crawl. |
| `include_paths` | list | none | Only URL paths matching these regular expressions. |
| `exclude_paths` | list | none | Skip URL paths matching these regular expressions. |
| `max_discovery_depth` | int | none | How many links deep to follow. |
| `sitemap` | string | `include` | `include` the sitemap pages as start points, or `skip` the sitemap. |
| `crawl_entire_domain` | bool | `false` | Follow links outside the start path, on the same domain. |
| `allow_subdomains` | bool | `false` | Follow links to subdomains. |
| `allow_external_links` | bool | `false` | Follow links to other domains. |
| `ignore_query_parameters` | bool | `false` | Treat URLs that differ only by query string as 1. |
| page fields | | | How to read each page, as in [Page fields](#page-fields). |

- `data`: `{"job_id": "...", "status": "scraping"}`.
- Poll `GET /crawl/{job_id}` every few seconds:

```json
{
  "success": true,
  "served_by": "firecrawl_api",
  "data": {
    "job_id": "8f6d...",
    "status": "scraping",
    "total": 40,
    "completed": 12,
    "credits_used": 12,
    "expires_at": "2026-12-04T10:00:00.000Z",
    "next_skip": 12,
    "pages": [{"markdown": "...", "metadata": {"url": "..."}}]
  }
}
```

- `status`: `scraping`, `completed`, `failed`, or `cancelled`.
- Each reply holds up to about 10 MB of pages; while `next_skip` is set, call again with `?skip=<next_skip>`.
- `DELETE /crawl/{job_id}` cancels it; pages read before stay readable.
- Only the client key that started a crawl can poll or cancel it; any other gets `404`.

## Routing

1. The server checks the client key; a missing, wrong, or disabled key gets `401`.
2. The server checks the body; a bad body gets `422`; a field the provider cannot run gets `400`.
3. `crawl4ai`: a connected worker that runs Crawl4AI runs it; no step 4 or 5.
   - No such worker: `503 no_provider_worker`.
   - Every such worker failed it: `502 provider_failed`; a timeout: `504 provider_timeout`.
4. `firecrawl` scrape and map: a connected worker that runs Firecrawl runs it first.
   - Every worker failed it, or none is connected: step 5 or 6.
5. With `SELF_HOSTED_FIRECRAWL_URL` set and no worker tried, the self-hosted Firecrawl runs the request.
   - An operation or format in `SELF_HOSTED_UNSUPPORTED`, `json,screenshot,search` by default, skips it.
   - A connect error, timeout, 4xx, 5xx, non-JSON reply, `"success": false`, no data, or a missing requested format falls back to step 6.
6. The pool key used longest ago runs the request on the Firecrawl API.
   - `402` (out of credits): the key rests 900s; the next key runs.
   - `429` (rate limited): the key sleeps for `Retry-After`; the next key runs.
7. The call log stores the provider, the request, the reply, every worker tried, and every pool key tried.
   - Payloads stay `RESPONSE_RETENTION_DAYS`; 0, the default, keeps them.
8. A crawl's polls and cancel go to the Firecrawl that started it, with the same pool key.

## Errors

- A failed request:

```json
{
  "success": false,
  "call_id": 42,
  "error": {"code": "pool_out_of_credits", "message": "All 2 Firecrawl keys are out of credits"}
}
```

- Branch on `error.code`; `message` is for people and can change.
- `call_id` is null for a bad client key, a crawl poll or cancel, and a failed log write.

| Status | `error.code` | Meaning | Retry? |
|---|---|---|---|
| `400` | `provider_rejected` | The provider refused a value in the request. | No; fix the request. |
| `400` | `provider_unsupported` | The provider does not run this route, format, or field. | No; change `provider` or the request. |
| `401` | `invalid_key` | Missing, wrong, or disabled client key. | No. |
| `402` | `pool_out_of_credits` | Every pool key is out of credits. | Later. |
| `404` | `job_not_found` | No crawl with this id for this client key. | No. |
| `429` | `pool_rate_limited` | Every pool key stayed rate limited past `PROXY_KEY_WAIT_SECONDS`. | After `Retry-After`. |
| `502` | `provider_unreachable` | The provider did not answer: connect error or timeout. | Yes. |
| `502` | `provider_failed` | The provider replied with an error, or every worker failed a `crawl4ai` job. | Yes. |
| `502` | `job_key_gone` | The pool key that started the crawl is gone. | No. |
| `503` | `no_pool_key` | No enabled pool key. | Later. |
| `503` | `job_cancelled` | An admin cancelled the request while it waited for a worker. | Resend it. |
| `503` | `no_provider_worker` | No connected worker runs this provider. | Later. |
| `504` | `provider_timeout` | The provider took longer than `timeout_ms`. | Yes, with a longer `timeout_ms`. |

- Validation errors (`422`) carry FastAPI's `detail` list, 1 entry per problem:

```json
{
  "detail": [
    {"type": "value_error", "loc": ["body"], "msg": "Value error, format json needs json_schema or json_prompt"}
  ]
}
```

- Admin and auth errors carry a `detail` text, such as `{"detail": "Not signed in"}`.

| Status | Admin and auth routes |
|---|---|
| `200`, `201`, `204` | Success, created, signed out. |
| `401` | Not signed in, or wrong username or password. |
| `404` | No such key or call, or only a key's prefix is stored. |
| `409` | The Firecrawl key is already in the pool. |
| `503` | `/health`: Postgres does not answer. |

## Quickstart

```bash
BASE=http://127.0.0.1:8060
KEY="<a client key from the dashboard>"

curl -s $BASE/client/me -H "Authorization: Bearer $KEY"

curl -s -X POST $BASE/scrape \
  -H "Authorization: Bearer $KEY" -H 'content-type: application/json' \
  -d '{"url": "https://example.com", "formats": ["markdown"]}'
```

- See the call: dashboard, Calls tab, then click the row.

## Postman

- The collection: [`postman/scraper_manager.postman_collection.json`](postman/scraper_manager.postman_collection.json).
  - Folders: Scrape, Map, Search, Crawl, Client, Auth, Access keys, Firecrawl keys, Calls, Service.
- Import it, then set the collection variables:

| Variable | Value |
|---|---|
| `BASE` | `http://127.0.0.1:8060` |
| `api_key` | a client key, for the Scrape folder |

- Run Auth, Sign in first; admin requests use the cookie it sets.
  - Postman keeps the cookie for the `BASE` host.
- List and create requests save `key_id`, `firecrawl_key_id`, `call_id`, and a crawl's `job_id` for later requests.
- Send with care:
  - **Scrape**, **Map**, **Search**, and **Crawl** requests can spend Firecrawl credits.
  - **Add a Firecrawl key** puts a real key in the pool.
  - **Enable or disable** requests change what clients and the pool can use.

| Problem | Cause |
|---|---|
| `401` on admin requests | Sign in not run, or the session expired. |
| `401` on a Firecrawl request | `api_key` is empty, wrong, a `worker` key, or disabled. |
| `{{BASE}}` in red | The variable is not set. |

## Python example

```python
import os

import requests

BASE = "http://127.0.0.1:8060"
HEADERS = {"Authorization": f"Bearer {os.environ['SCRAPER_MANAGER_KEY']}"}

reply = requests.post(
    f"{BASE}/scrape",
    json={"url": "https://example.com", "formats": ["markdown"]},
    headers=HEADERS,
    timeout=120,
)
body = reply.json()
if body.get("success"):
    print(body["data"]["markdown"])
elif "error" in body:
    print("failed:", reply.status_code, body["error"]["code"], body["error"]["message"])
else:
    print("invalid request:", body["detail"])
```

- Set the client timeout above the server's: a worker try plus the pool can take over 315s without `timeout_ms`.

## Configuration

| Variable | Default | What it does |
|---|---|---|
| `FIRECRAWL_API_KEYS` | empty | Pool keys, comma separated; synced at server start. |
| `FIRECRAWL_BASE_URL` | `https://api.firecrawl.dev/v2` | Firecrawl API root. |
| `SELF_HOSTED_FIRECRAWL_URL` | empty | Self-hosted Firecrawl root; empty sends every scrape to the pool. |
| `SELF_HOSTED_FIRECRAWL_API_KEY` | empty | Bearer key the self-hosted Firecrawl expects. |
| `SELF_HOSTED_UNSUPPORTED` | `json,screenshot,search` | Operations and formats that skip the self-hosted Firecrawl and go to the pool. |
| `PROXY_KEY_WAIT_SECONDS` | `30` | Wait for a rate limited pool key before answering `429`. |
| `RESPONSE_RETENTION_DAYS` | `7` | Days a call's request and reply stay. |
| `AUTH_SESSION_TTL_HOURS` | `168` | Hours a dashboard login lasts. |
| `AUTH_COOKIE_SECURE` | `false` | `true` behind HTTPS. |

## How these docs stay current

- [api-reference.md](api-reference.md), [openapi.json](openapi.json), and the Postman collection come from the code:
  - route docstrings, `tags`, and `responses` in `server.py`;
  - field docstrings in `schemas.py`.
- After changing an endpoint or a field:

```bash
python main.py --api-docs
```

- `tests/test_api_docs.py` fails while the generated files differ from the code, or a route or field has no docstring.
- This guide is the only hand-written part: update it when behavior changes.
