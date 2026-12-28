# scraper_manager API guide

Version 1. 1 HTTP API for 3 scraper providers: scrape, map, search, and crawl, with our own fields and 1 reply shape.

| Provider | What it is | Spends Firecrawl credits |
|---|---|---|
| `firecrawl` | Self-hosted Firecrawl: your workers, then your self-hosted Firecrawl server | ❌ |
| `crawl4ai` | Crawl4AI on your workers | ❌ |
| `firecrawl_cloud` | The Firecrawl API, with a key from the pool | ✅ |

- `providers` in the request lists who may run it, in order.
- Only listed providers run it; a failure moves it to the next one.

## Contents

- [Quickstart](#quickstart)
- [Concepts](#concepts)
- [Providers](#providers)
- [Routing](#routing)
- [Authentication](#authentication)
- [Conventions](#conventions)
- [Routes](#routes)
- [Reply shape](#reply-shape)
- [Cache](#cache)
- [Scrape](#scrape)
- [Map](#map)
- [Search](#search)
- [Crawl](#crawl)
- [Objects](#objects)
- [Enums](#enums)
- [Errors](#errors)
- [Admin routes](#admin-routes)
- [Configuration](#configuration)
- [Postman](#postman)
- [Python example](#python-example)
- [How these docs stay current](#how-these-docs-stay-current)

## Quickstart

```bash
BASE=http://127.0.0.1:8060
KEY="<a client key from the dashboard>"

# Check the key
curl -s $BASE/client/me -H "Authorization: Bearer $KEY"

# No providers: DEFAULT_PROVIDERS, firecrawl,crawl4ai,firecrawl_cloud by default
curl -s -X POST $BASE/scrape \
  -H "Authorization: Bearer $KEY" -H 'content-type: application/json' \
  -d '{"url": "https://example.com"}'

# Crawl4AI first, then the Firecrawl API
curl -s -X POST $BASE/scrape \
  -H "Authorization: Bearer $KEY" -H 'content-type: application/json' \
  -d '{"url": "https://example.com", "providers": "crawl4ai,firecrawl_cloud"}'

# Crawl4AI only
curl -s -X POST $BASE/scrape \
  -H "Authorization: Bearer $KEY" -H 'content-type: application/json' \
  -d '{"url": "https://example.com", "providers": "crawl4ai"}'
```

- Find the call: dashboard, Calls tab, then click the row.
- Or send requests from the dashboard: New request page; they run under the client key `admin <username>`.

## Concepts

| Term | Meaning |
|---|---|
| Operation | What a request does: `scrape`, `map`, `search`, or `crawl`; 1 route each. |
| Provider | Who runs it: `firecrawl`, `crawl4ai`, or `firecrawl_cloud`. |
| Provider list | The request's `providers` field: the providers that may run it, in order. |
| Supports | The provider runs the operation and every field of the request. |
| Available | The provider supports the request and can take it now. |
| Worker | A machine running `worker_shell`; it runs `firecrawl`, `crawl4ai`, or both, and connects to the server. |
| Self-hosted Firecrawl | Your own Firecrawl server at `SELF_HOSTED_FIRECRAWL_URL`; part of provider `firecrawl`. |
| Pool key | A Firecrawl API key the server holds for `firecrawl_cloud`; clients never see it. |
| Instance | The exact machine or key that ran a request: a worker, the self-hosted server, or a pool key. |
| Call | 1 logged request: its request, reply, providers, workers, and pool keys tried. |
| Crawl job | 1 crawl; it runs in the background on the Firecrawl that started it. |

## Providers

### firecrawl

- Self-hosted Firecrawl. Upstream: [firecrawl/firecrawl](https://github.com/firecrawl/firecrawl), API v2.
- Runs on, in order:
  1. Workers that run Firecrawl, for scrape and map; round robin; a failed worker moves the job to the next one.
  2. The self-hosted Firecrawl at `SELF_HOSTED_FIRECRAWL_URL`, when set; it also runs search and crawl.
- Does not support an operation or format listed in `SELF_HOSTED_UNSUPPORTED`, `json,screenshot,search` by default.
- Available: a usable Firecrawl worker for scrape and map, or `SELF_HOSTED_FIRECRAWL_URL` set.
- Never spends Firecrawl credits.

### crawl4ai

- Crawl4AI. Upstream: [unclecode/crawl4ai](https://github.com/unclecode/crawl4ai), its Docker API `POST /crawl` and its `DomainMapper`.
- Runs on workers that run Crawl4AI; round robin; a failed worker moves the job to the next one.
- Supports `scrape` and `map`; does not support `headers`, format `json`, or a map URL with a port.
- Available: a usable Crawl4AI worker.
- A worker needs `crawl4ai` in `PROVIDERS` and `CRAWL4AI_API_TOKEN` set.

### firecrawl_cloud

- The Firecrawl API at `FIRECRAWL_BASE_URL`, with a pool key.
- Admins add pool keys on the dashboard, Provider keys tab.
- The pool picks the key used longest ago.
  - `402` (out of credits): the key rests 900s; the next key runs.
  - `429` (rate limited): the key sleeps for `Retry-After`; the next key runs.
- Supports every operation and field.
- Available: 1 enabled pool key that is not out of credits.
- Spends Firecrawl credits.

### Usable worker

- Connected, enabled, healthy, and its last heartbeat found that provider's API up.
- A busy worker, or one in cooldown, counts: the job waits in the queue for it.

### Capabilities

✅: supported. ❌: not supported.

| Capability | `firecrawl` | `crawl4ai` | `firecrawl_cloud` |
|---|---|---|---|
| `POST /scrape` | ✅ | ✅ | ✅ |
| `POST /map` | ✅ | ✅ | ✅ |
| `POST /search` | ❌ | ❌ | ✅ |
| `POST /crawl`, polls, cancel | ✅ self-hosted server only | ❌ | ✅ |
| Formats `markdown`, `html`, `raw_html`, `links` | ✅ | ✅ | ✅ |
| Format `screenshot` | ❌ | ✅ | ✅ |
| `screenshot_options` | ❌ | ✅ | ✅ |
| Format `json` | ❌ | ❌ | ✅ |
| `headers` | ✅ | ❌ | ✅ |
| `include_tags`, `exclude_tags` | ✅ | ✅ | ✅ |
| `only_main_content` | ✅ | ✅ | ✅ |
| `wait_for_ms`, `timeout_ms` | ✅ | ✅ | ✅ |
| `metadata.language` filled | ✅ | ❌ always `null` | ✅ |
| Runs on workers | ✅ scrape, map | ✅ scrape, map | ❌ |
| Runs on the self-hosted server | ✅ | ❌ | ❌ |
| Runs on the Firecrawl API | ❌ | ❌ | ✅ |
| Spends Firecrawl credits | ❌ | ❌ | ✅ |

- `SELF_HOSTED_UNSUPPORTED` holds what `firecrawl` skips: `json`, `screenshot`, `search`.
- The self-hosted Firecrawl stack lacks what they need:
  - `screenshot`: a separate Fire-engine service
  - `json`: an LLM provider
  - `search`: a reliable search backend
- With that part added to your Firecrawl, remove the name from `SELF_HOSTED_UNSUPPORTED`.
  - `search` then runs on the self-hosted server only.

| Output difference | `firecrawl`, `firecrawl_cloud` | `crawl4ai` |
|---|---|---|
| `screenshot` | A URL | A data URL: `data:image/png;base64,`, or `data:image/jpeg;base64,` with `quality` |
| `html` | Cleaned HTML | Crawl4AI's cleaned HTML |
| `only_main_content` | Firecrawl's main content | Drops `header`, `nav`, `footer`, `aside` tags |
| `include_tags`, `exclude_tags` | Tags, classes, or ids | The same, as CSS selectors |

## Routing

### The provider list

`providers` in the body of `/scrape`, `/map`, `/search`, and `/crawl`:

| `providers` | Providers tried, in order |
|---|---|
| omitted or `null` | `DEFAULT_PROVIDERS`, `firecrawl,crawl4ai,firecrawl_cloud` by default |
| `"crawl4ai"` | `crawl4ai` only |
| `"crawl4ai,firecrawl_cloud"` | `crawl4ai`, then `firecrawl_cloud` |
| `"firecrawl_cloud,firecrawl"` | `firecrawl_cloud`, then `firecrawl` |

- A string of provider names, separated by commas; spaces around a name are ignored.
- Each name at most once; at least 1 name; an unknown name gets `422`.
- Only listed providers run the request, unless `provider_fallback` is `true`.

### Provider fallback

`provider_fallback` in the same bodies; `false` by default.

- `true`: the listed providers run first, in order; then every other provider.
  - The others follow in the order of `DEFAULT_PROVIDERS`, then any provider it leaves out.
- It covers a listed provider that fails, is not available, or does not support the request.
- `400 provider_rejected` and `503 job_cancelled` still end the request.
- It can run on `firecrawl_cloud`, which spends credits, even when `providers` does not list it.
- Each provider gets its own timeout, so a failing request can take longer.
- The reply's `provider` names who ran it.

```json
{"url": "https://example.com", "providers": "crawl4ai", "provider_fallback": true}
```

### Steps

1. The server drops each provider in the list that does not support the request; with `provider_fallback`, the list holds every provider.
   - None left: `400 provider_unsupported`; no call is logged.
   - A fresh cached reply from a remaining provider ends the request here; see [Cache](#cache).
2. The first remaining provider that is available runs it.
   - None available: `503 no_provider_available`; no call is logged.
3. The provider runs the request, as described in [Providers](#providers).
4. Success: the reply goes out.
5. Failure: the next remaining provider that is available runs it, from step 3.
   - Except `400 provider_rejected` and `503 job_cancelled`: these end the request.
   - No provider left: the reply is the last provider's error.
6. The call log stores the request, the reply, the provider that served it, every worker try, and every pool key try.

- The `message` of `400 provider_unsupported` and `503 no_provider_available` gives the reason per provider.
- A crawl's polls and cancel go to the Firecrawl that started it, with the same pool key.

### Examples

State: a Crawl4AI worker is up; no Firecrawl worker; `SELF_HOSTED_FIRECRAWL_URL` empty; 1 pool key with credits.

| Request | Runs on | Reply |
|---|---|---|
| scrape, no `providers` | `firecrawl` is not available; `crawl4ai` runs it | `200`, `provider: crawl4ai`, `served_by: worker` |
| scrape, `"firecrawl_cloud,crawl4ai"` | `firecrawl_cloud` | `200`, `provider: firecrawl_cloud`, `served_by: firecrawl_api` |
| scrape with `headers`, `"crawl4ai,firecrawl_cloud"` | `crawl4ai` does not support `headers`; `firecrawl_cloud` | `200`, `provider: firecrawl_cloud` |
| map, `"crawl4ai,firecrawl_cloud"` | `crawl4ai` | `200`, `provider: crawl4ai` |
| scrape, `"crawl4ai,firecrawl_cloud"`, the worker fails | `crawl4ai`, then `firecrawl_cloud` | `200`, `provider: firecrawl_cloud` |
| scrape, `"crawl4ai"`, the worker fails | `crawl4ai` | `502 provider_failed` |
| the same, with `provider_fallback: true` | `crawl4ai`, then `firecrawl_cloud`; `firecrawl` is not available | `200`, `provider: firecrawl_cloud` |
| search, `"crawl4ai"` | none | `400 provider_unsupported` |
| scrape, `"firecrawl"` | none | `503 no_provider_available` |
| scrape with a bad field, `"firecrawl_cloud,crawl4ai"` | `firecrawl_cloud` answers 400 | `400 provider_rejected`; `crawl4ai` does not run it |

## Authentication

| Routes | Send |
|---|---|
| `/scrape`, `/map`, `/search`, `/crawl`, `/client/me` | `Authorization: Bearer <client key>` or `X-API-Key: <client key>` |
| `/admin/...` | The `scraper_manager_session` cookie from `POST /auth/login` |
| `/health`, `/auth/login`, `/auth/logout` | Nothing |

- Client keys look like `sc_` plus 43 url-safe characters; worker keys start with `sf_`.
- Create a client key in the dashboard: Access keys tab, kind `client`, Generate key.
  - Or `POST /admin/api-keys` with `{"name": "...", "kind": "client"}` while signed in.
- Revoke a key: untick Enabled, or `PATCH /admin/api-keys/{key_id}` with `{"enabled": false}`.
- A worker key on a scraper route gets `401 invalid_key`.
- A signed in dashboard user without a key runs scraper calls under the client key `admin <username>`.
- Dashboard users come from `python main.py --create-user <username>`; a login lasts `AUTH_SESSION_TTL_HOURS`.

## Conventions

- **JSON**: send `Content-Type: application/json`; every reply is JSON.
- **snake_case**: every request and reply field.
- **Strict bodies**: an unknown field gets `422`.
- **Enums**: a value outside its enum gets `422`; values are case sensitive.
- **Timestamps**: ISO 8601 in UTC with an offset, such as `2026-12-03T09:30:00.123456+00:00`.
- **IDs**: keys, workers, and crawl jobs have UUIDs; calls have integer ids.
- **Partial updates**: `PATCH` takes only `enabled`; `PATCH /admin/cache` takes `ttl_seconds`.
- **No key deletes**: disable a key instead.
- **Versioning**: new routes, reply fields, and enum values can appear within version 1; ignore what you do not know.

## Routes

| Route | Operation | Providers that support it |
|---|---|---|
| `POST /scrape` | Scrape 1 page. | `firecrawl`, `crawl4ai`, `firecrawl_cloud` |
| `POST /map` | List a site's URLs. | `firecrawl`, `crawl4ai`, `firecrawl_cloud` |
| `POST /search` | Search the web; scrape the results with `formats`. | `firecrawl_cloud`; `firecrawl` once `search` leaves `SELF_HOSTED_UNSUPPORTED` |
| `POST /crawl` | Start a crawl; returns a `job_id` at once. | `firecrawl` (self-hosted server), `firecrawl_cloud` |
| `GET /crawl/{job_id}` | Crawl progress and pages. | The provider that started it |
| `DELETE /crawl/{job_id}` | Cancel a crawl. | The provider that started it |
| `GET /client/me` | Check the client key. | None |

- Every endpoint, body, and reply, generated from the code: [api-reference.md](api-reference.md).
- The running server serves the same schema at `/docs` and `/openapi.json`.

## Reply shape

- Success:

```json
{
  "success": true,
  "call_id": 42,
  "provider": "firecrawl",
  "served_by": "worker",
  "served_by_instance_id": "home-pc",
  "cached_at": null,
  "data": {}
}
```

| Field | Type | Meaning |
|---|---|---|
| `success` | bool | Always `true`. |
| `call_id` | int or null | The call log id; null when the log write failed. Crawl polls and cancels have none. |
| `provider` | [Provider](#provider) | The provider that ran it. |
| `served_by` | [ServedBy](#servedby) | Where it ran: `worker`, `self_hosted`, or `firecrawl_api`; `cache` for a cached reply. |
| `served_by_instance_id` | string or null | The exact instance; see the table below. |
| `cached_at` | string or null | When a provider gave a cached reply; null for a fresh one. Crawl replies have none. |
| `data` | object | The operation's data; the same shape whichever provider ran it. |

| `provider` | `served_by` | `served_by_instance_id` |
|---|---|---|
| `firecrawl` | `worker` | The worker's name, its `WORKER_ID` |
| `firecrawl` | `self_hosted` | The host name of `SELF_HOSTED_FIRECRAWL_URL` |
| `crawl4ai` | `worker` | The worker's name, its `WORKER_ID` |
| `firecrawl_cloud` | `firecrawl_api` | The pool key's id, as on the Provider keys tab; null once that key is deleted |
| the one that ran it first | `cache` | `null` |

- No other pair occurs.
- Failure: see [Errors](#errors).

## Cache

- The server keeps successful `/scrape`, `/map`, and `/search` replies in Postgres and reuses them until the TTL.
- Not cached: crawls, failed requests, and pages whose own `status_code` is 400 or above.
- A cached reply has `served_by` `cache`, the `provider` that ran it first, and `cached_at`.
- Same request: the same operation and the same fields that change the result, `headers` included.
  - `providers`, `provider_fallback`, `timeout_ms`, and `ignore_cache` do not count.
  - The order of `formats` and `sources` does not count.
- A cached reply counts only when one of the request's providers ran it.
- Every client key shares the cache.
- A cached reply spends no credits, and needs no provider available.
- `ignore_cache: true`: the request runs now, and its reply replaces the cached one.
  - Firecrawl and Crawl4AI caches stay off for every request, so a fresh reply reads the live page.
- TTL: `CACHE_TTL_SECONDS`, 3600 by default, until an admin sets one on the Settings page.
  - `0` turns the cache off; `ignore_cache` stays a valid field and has no effect.
  - A new TTL applies to stored replies at once.
- See and invalidate entries: the Cache page, or the `/admin/cache` routes.

```json
{"url": "https://example.com", "ignore_cache": true}
```

## Scrape

`POST /scrape`: `url`, `providers`, plus the page fields. `data` is 1 [Page](#page).

| Field | Type | Default | Meaning |
|---|---|---|---|
| `url` | string, http or https, up to 2000 | required | The page. |
| `providers` | string or null | `null` | Providers that may run it, comma separated, in order. See [Routing](#routing). |
| `provider_fallback` | bool | `false` | `true`: after the listed providers, try every other one. See [Provider fallback](#provider-fallback). |
| `ignore_cache` | bool | `false` | `true`: skip the cache and run now; the reply replaces the cached one. See [Cache](#cache). |
| `formats` | list of [PageFormat](#pageformat), 1 or more | `["markdown"]` | What to return. |
| `json_schema` | object | none | JSON Schema the `json` result follows. |
| `json_prompt` | string, up to 10000 | none | What to extract into the `json` result. |
| `only_main_content` | bool | `true` | Drop headers, navigation, and footers. |
| `screenshot_options` | [ScreenshotOptions](#screenshotoptions) | none | How to capture the screenshot. |
| `include_tags` | list of strings | none | Keep only these HTML tags, classes, or ids. |
| `exclude_tags` | list of strings | none | Remove these HTML tags, classes, or ids. |
| `wait_for_ms` | int, 0 to 60000 | none | Wait after the page loads, before reading it. |
| `timeout_ms` | int, 1000 to 300000 | none | Give up after this long. |
| `headers` | object of strings | none | HTTP headers sent to the page. |

- Format `json` needs `json_schema` or `json_prompt`; either one without `json` gets `422`.
- `screenshot_options` needs format `screenshot`; without it the request gets `422`.
- A full-page screenshot on `crawl4ai` scrolls the whole page first; long pages take longer.
- A `crawl4ai` result over `WORKER_MAX_MESSAGE_MB` fails; the next listed provider runs the request.
- Which providers support which field: [Capabilities](#capabilities).

```json
{
  "url": "https://example.com/product/1",
  "providers": "firecrawl_cloud",
  "formats": ["markdown", "json"],
  "json_schema": {"type": "object", "properties": {"price": {"type": "number"}}},
  "timeout_ms": 60000
}
```

Reply:

```json
{
  "success": true,
  "call_id": 4182,
  "provider": "firecrawl_cloud",
  "served_by": "firecrawl_api",
  "served_by_instance_id": "0b6e5a52-6b3e-4f3a-9d0c-2f1e8c7a9b10",
  "data": {
    "markdown": "# Product 1\n\nPrice: $19.00 ...",
    "html": null,
    "raw_html": null,
    "links": null,
    "screenshot": null,
    "json": {"price": 19.0},
    "warning": null,
    "metadata": {
      "title": "Product 1",
      "description": null,
      "language": "en",
      "source_url": "https://example.com/product/1",
      "url": "https://example.com/product/1",
      "status_code": 200,
      "content_type": "text/html"
    }
  }
}
```

| Field | Values and meaning |
|---|---|
| `provider` | `firecrawl`, `crawl4ai`, or `firecrawl_cloud`: the provider that ran it. |
| `served_by` | `worker` with `firecrawl` or `crawl4ai`; `self_hosted` with `firecrawl`; `firecrawl_api` with `firecrawl_cloud`; `cache` for a cached reply. |
| `served_by_instance_id` | As in [Reply shape](#reply-shape). |
| `data` | A [Page](#page); a format not in `formats` is `null`. |

## Map

`POST /map` lists a site's URLs without scraping them.

| Field | Type | Default | Meaning |
|---|---|---|---|
| `url` | string | required | The site. |
| `providers` | string or null | `null` | As in [Routing](#routing). |
| `provider_fallback` | bool | `false` | `true`: after the listed providers, try every other one. See [Provider fallback](#provider-fallback). |
| `ignore_cache` | bool | `false` | `true`: skip the cache and run now; the reply replaces the cached one. See [Cache](#cache). |
| `search` | string | none | Order the URLs by relevance to this text. |
| `limit` | int, 1 to 100000 | `10` | Most URLs to return. |
| `include_subdomains` | bool | `true` | Include URLs on subdomains. |
| `ignore_query_parameters` | bool | `true` | Treat URLs that differ only by query string as 1. |
| `sitemap` | [MapSitemap](#mapsitemap) | `include` | How to use the sitemap. |
| `timeout_ms` | int, 1000 to 300000 | none | Give up after this long. |

`title` and `description` come from the provider; `null` when it does not give them.

On `crawl4ai`:

- It maps the URL's whole domain: `https://example.com/blog` maps `example.com`.
- `sitemap`: `include` reads the sitemap, homepage links, and common paths; `skip` leaves the sitemap out; `only` reads the sitemap alone.
- Without `search`, URLs of the site itself come first, then its subdomains.
- `include_subdomains` finds subdomains in certificate logs and by common names; `false` is faster.
- It reads the title and meta description of each returned URL, for at most 60 seconds; the rest stay `null`.
- `search` reads every page it finds, even with a small `limit`; a large site takes longer.
- No URLs found counts as a failure; the next listed provider runs it.

Reply:

```json
{
  "success": true,
  "call_id": 4183,
  "provider": "firecrawl",
  "served_by": "worker",
  "served_by_instance_id": "home-pc",
  "data": {"links": [{"url": "https://example.com/pricing", "title": "Pricing", "description": null}]}
}
```

| Field | Values and meaning |
|---|---|
| `provider` | `firecrawl`, `crawl4ai`, or `firecrawl_cloud`. |
| `served_by` | `worker` or `self_hosted` with `firecrawl`; `worker` with `crawl4ai`; `firecrawl_api` with `firecrawl_cloud`; `cache` for a cached reply. |
| `data.links` | List of [MapLink](#maplink); most relevant first with `search`. |

## Search

`POST /search` searches the web.

| Field | Type | Default | Meaning |
|---|---|---|---|
| `query` | string, 1 to 500 | required | What to search for. |
| `providers` | string or null | `null` | As in [Routing](#routing); `crawl4ai` does not support search. |
| `provider_fallback` | bool | `false` | `true`: after the listed providers, try every other one. See [Provider fallback](#provider-fallback). |
| `ignore_cache` | bool | `false` | `true`: skip the cache and run now; the reply replaces the cached one. See [Cache](#cache). |
| `limit` | int, 1 to 100 | `10` | Most results per source. |
| `sources` | list of [SearchSource](#searchsource), 1 or more | `["web"]` | Which results. |
| `time_range` | [TimeRange](#timerange) | none | Only results from this past period. |
| `country` | string, 2 capital letters | none | Country code, such as `US`. |
| `location` | string | none | Place, such as `San Francisco,California,United States`. |
| `include_domains` | list of strings | none | Only results from these domains. |
| `exclude_domains` | list of strings | none | No results from these domains; not with `include_domains`. |
| `formats` | list of [SearchFormat](#searchformat) | none | Scrape each web and news result; null scrapes nothing. |
| `only_main_content` | bool | `true` | With `formats`, drop headers, navigation, and footers. |
| `screenshot_options` | [ScreenshotOptions](#screenshotoptions) | none | How to capture each result's screenshot; needs format `screenshot`. |
| `timeout_ms` | int, 1000 to 300000 | none | Give up after this long. |

| Field | Values and meaning |
|---|---|
| `provider` | `firecrawl_cloud`; `firecrawl` once `search` leaves `SELF_HOSTED_UNSUPPORTED`. |
| `served_by` | `firecrawl_api` with `firecrawl_cloud`; `self_hosted` with `firecrawl`; `cache` for a cached reply. Never `worker`. |
| `data.web` | List of [WebResult](#webresult); null unless `sources` has `web`. |
| `data.news` | List of [NewsResult](#newsresult); null unless `sources` has `news`. |
| `data.images` | List of [ImageResult](#imageresult); null unless `sources` has `images`. |
| `data.warning` | A note from the search, such as fewer results than asked; else null. |

- Without `formats`, a search costs fewer Firecrawl credits on `firecrawl_cloud`.

## Crawl

`POST /crawl` starts a crawl and returns at once.

| Field | Type | Default | Meaning |
|---|---|---|---|
| `url` | string | required | Where the crawl starts. |
| `providers` | string or null | `null` | As in [Routing](#routing); `crawl4ai` does not support crawl. |
| `provider_fallback` | bool | `false` | `true`: after the listed providers, try every other one. See [Provider fallback](#provider-fallback). |
| `limit` | int, 1 to 10000 | `100` | Most pages to crawl. |
| `include_paths` | list of regex strings | none | Only URL paths matching these. |
| `exclude_paths` | list of regex strings | none | Skip URL paths matching these. |
| `max_discovery_depth` | int, 0 or more | none | Links deep to follow; the start page and sitemap pages are 0. |
| `sitemap` | [CrawlSitemap](#crawlsitemap) | `include` | How to use the sitemap. |
| `crawl_entire_domain` | bool | `false` | Follow links outside the start path, on the same domain. |
| `allow_subdomains` | bool | `false` | Follow links to subdomains. |
| `allow_external_links` | bool | `false` | Follow links to other domains. |
| `ignore_query_parameters` | bool | `false` | Treat URLs that differ only by query string as 1. |
| page fields | | | Every [Scrape](#scrape) field from `formats` to `headers`, for each page. |

Start reply:

| Field | Values and meaning |
|---|---|
| `provider` | `firecrawl` (self-hosted server; workers do not crawl) or `firecrawl_cloud`. |
| `served_by` | `self_hosted` with `firecrawl`; `firecrawl_api` with `firecrawl_cloud`. |
| `data.job_id` | string (uuid): poll `GET /crawl/{job_id}` with it. |
| `data.status` | Always `scraping`. |

- Poll `GET /crawl/{job_id}` every few seconds:

```json
{
  "success": true,
  "provider": "firecrawl_cloud",
  "served_by": "firecrawl_api",
  "served_by_instance_id": "0b6e5a52-6b3e-4f3a-9d0c-2f1e8c7a9b10",
  "data": {
    "job_id": "8f6d2c1e-4b7a-4e0f-9a51-3d2c7b1e6f90",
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

Poll reply:

| Field | Values and meaning |
|---|---|
| `success` | Always `true`; a poll has no `call_id`. |
| `provider`, `served_by`, `served_by_instance_id` | The same as the crawl start. |
| `data.status` | [CrawlState](#crawlstate): `scraping`, `completed`, `failed`, or `cancelled`. |
| `data.total` | Pages found so far; null when unknown. |
| `data.completed` | Pages read so far; null when unknown. |
| `data.credits_used` | Firecrawl credits spent so far; null when unknown. |
| `data.expires_at` | When Firecrawl deletes the results; null when unknown. |
| `data.next_skip` | More pages wait: send it as `?skip=`; null once every page is in. |
| `data.pages` | List of [Page](#page): this part of the results. |

- Each reply holds up to about 10 MB of pages.
- `DELETE /crawl/{job_id}` cancels it; pages read before stay readable.
  - Reply: `success` `true`, the start's `provider`, `served_by`, and `served_by_instance_id`, `data.job_id`, and `data.status` `cancelled`.
- Only the client key that started a crawl can poll or cancel it; any other gets `404 job_not_found`.

## Objects

### Page

1 scraped page. A format not in `formats` is `null`.

| Field | Type | Meaning |
|---|---|---|
| `markdown` | string or null | The page as Markdown. |
| `html` | string or null | Cleaned HTML. |
| `raw_html` | string or null | HTML as the page served it. |
| `links` | list or null | URLs found on the page. |
| `screenshot` | string or null | A URL; a `data:image/` URL on `crawl4ai`, PNG or JPEG. |
| `json` | any | The data `json_schema` or `json_prompt` asked for. |
| `warning` | string or null | A note from the scraper, such as a partial result; null when all went well. |
| `metadata` | [PageMetadata](#pagemetadata) | Facts about the page; always present. |

- A requested format the provider did not return fails that try; the request moves on as in [Routing](#routing).

### PageMetadata

| Field | Type | Meaning |
|---|---|---|
| `title` | string or null | The page title. |
| `description` | string or null | The meta description. |
| `language` | string or null | Such as `en`; always null on `crawl4ai`. |
| `source_url` | string or null | The URL requested. |
| `url` | string or null | The URL after redirects. |
| `status_code` | int or null | The page's own status; a 404 page is still a successful scrape. |
| `content_type` | string or null | The page's content type. |

### MapLink

| Field | Type | Meaning |
|---|---|---|
| `url` | string | The URL. |
| `title` | string or null | The page title, when known. |
| `description` | string or null | The page description, when known. |

### WebResult

`url`, `title`, `description`, and `page`: a [Page](#page), or null without `formats`.

### NewsResult

`url`, `title`, `snippet`, `date` (as the search engine shows it), `image_url`, `position` (rank from 1), and `page`.

### ImageResult

`url` (the page the image is on), `title`, `image_url`, `image_width`, `image_height` (pixels), `position` (rank from 1).

## Enums

Every fixed value the API takes or sends. A new value can appear within version 1.

### Provider

The names in `providers`, and the reply's `provider`.

| Value | Meaning |
|---|---|
| `firecrawl` | Self-hosted Firecrawl: its workers, then `SELF_HOSTED_FIRECRAWL_URL`. |
| `crawl4ai` | Crawl4AI on its workers; scrape and map. |
| `firecrawl_cloud` | The Firecrawl API with a pool key; spends credits. |

### ServedBy

| Value | Meaning | With `provider` |
|---|---|---|
| `worker` | A connected worker ran it. | `firecrawl`, `crawl4ai` |
| `self_hosted` | The self-hosted Firecrawl at `SELF_HOSTED_FIRECRAWL_URL` ran it. | `firecrawl` |
| `firecrawl_api` | The Firecrawl API ran it, with a pool key. | `firecrawl_cloud` |
| `cache` | The response cache had it. | The provider that ran it first |

- The `served_by` filter of `GET /admin/calls` also takes `none`: nobody replied.

### Operation

| Value | Route |
|---|---|
| `scrape` | `POST /scrape` |
| `search` | `POST /search` |
| `map` | `POST /map` |
| `crawl` | `POST /crawl` |

### PageFormat

| Value | Meaning |
|---|---|
| `markdown` | The page as Markdown. |
| `html` | Cleaned HTML. |
| `raw_html` | HTML as the page served it. |
| `links` | URLs found on the page. |
| `screenshot` | A screenshot: a URL, or a data URL on `crawl4ai`. |
| `json` | Structured data from `json_schema` or `json_prompt`. |

### ScreenshotOptions

| Field | Type | Default | Description |
|---|---|---|---|
| `full_page` | bool | `false` | Capture the full page height, not only the visible part. |
| `quality` | int, 1 to 100 | none | JPEG quality; a lower value gives a smaller image. |

- With `quality`, both providers give a JPEG; without it `crawl4ai` gives a PNG.
- `crawl4ai` keeps a PNG for a page over 65535 pixels tall, the most a JPEG holds.
- Both providers render the page in a 1920x1080 window; without `full_page` the screenshot is that window.
- `crawl4ai` waits 1500 ms after the page loads before the screenshot, so animations finish; `wait_for_ms` sets another wait.

```json
{
  "url": "https://example.com",
  "formats": ["markdown", "screenshot"],
  "screenshot_options": {"full_page": true, "quality": 80}
}
```

### SearchFormat

`markdown`, `html`, `raw_html`, `links`, `screenshot`: as in [PageFormat](#pageformat); no `json`.

### SearchSource

| Value | Meaning |
|---|---|
| `web` | Web pages. |
| `news` | News articles. |
| `images` | Images. |

### TimeRange

`hour`, `day`, `week`, `month`, `year`: only results from that past period.

### MapSitemap

| Value | Meaning |
|---|---|
| `include` | The sitemap and the links found on pages. |
| `skip` | Only the links found on pages. |
| `only` | Only the sitemap. |

### CrawlSitemap

| Value | Meaning |
|---|---|
| `include` | Sitemap pages are start points too. |
| `skip` | Follow links from the start URL only. |

### CrawlState

| Value | Meaning |
|---|---|
| `scraping` | The crawl runs. |
| `completed` | Every page is in. |
| `failed` | The crawl stopped on an error. |
| `cancelled` | A client cancelled it. |

### CallStatus

| Value | Meaning |
|---|---|
| `queued` | Waits for a free worker. |
| `running` | Runs on a worker, the self-hosted Firecrawl, or the Firecrawl API. |
| `completed` | Ended with a status below 400. |
| `failed` | Ended with a status of 400 or above, or the server stopped first. |

### ApiKeyKind

| Value | Meaning |
|---|---|
| `client` | Sends requests to the scraper routes; starts with `sc_`. |
| `worker` | A self-hosted worker on `/ws/worker`; starts with `sf_`. |

### KeyOutcome

How 1 pool key try ended, in a call's `provider_keys`.

| Value | Meaning |
|---|---|
| `replied` | Firecrawl replied; the reply can still be an error. |
| `out_of_credits` | `402`: the key rests and the next key runs. |
| `rate_limited` | `429`: the key sleeps and the next key runs. |
| `error` | No reply: connect error or timeout. |

### WorkerOutcome

How 1 worker try ended, in a call's `worker_attempts`.

| Value | Meaning |
|---|---|
| `ok` | The worker returned the data. |
| `rejected` | The worker refused the job: queue full, duplicate, or a provider it does not run. |
| `failed` | The job failed on the worker, or its reply missed a requested format. |
| `timeout` | No reply in time. |
| `disconnected` | The websocket closed before the reply. |

### WorkerStatus

| Value | Meaning |
|---|---|
| `ready` | Takes jobs. |
| `busy` | Every slot is in use. |
| `cooldown` | Sits out after `WORKER_MAX_FAILURES` failed jobs in a row. |
| `unhealthy` | Its latest heartbeat got no reply or found every provider API down. |
| `disabled` | An admin turned it off. |
| `offline` | Not connected. |

## Errors

- A failed scraper request:

```json
{
  "success": false,
  "call_id": 42,
  "error": {"code": "pool_out_of_credits", "message": "All 2 firecrawl_cloud keys are out of credits"}
}
```

| Field | Type | Meaning |
|---|---|---|
| `success` | bool | Always `false`. |
| `call_id` | int or null | The call log id; null in the cases below. |
| `error.code` | [ErrorCode](#errorcode) | A stable code; branch on it. |
| `error.message` | string | Readable detail for people; it can change. |

- `call_id` is null for:
  - a bad client key;
  - `400 provider_unsupported` and `503 no_provider_available` from routing, before any provider ran;
  - a crawl poll or cancel;
  - a failed log write.
- After a failover, the error is the last provider's.

### ErrorCode

| Status | `error.code` | Meaning | Moves to the next provider | Retry? |
|---|---|---|---|---|
| `400` | `provider_rejected` | The provider refused a value in the request. | ❌ | No; fix the request. |
| `400` | `provider_unsupported` | No listed provider supports this operation or these fields. | | No; change `providers`, set `provider_fallback`, or change the request. |
| `401` | `invalid_key` | Missing, wrong, or disabled client key. | | No. |
| `402` | `pool_out_of_credits` | Every pool key is out of credits. | ✅ | Later. |
| `404` | `job_not_found` | No crawl with this id for this client key. | | No. |
| `429` | `pool_rate_limited` | Every pool key stayed rate limited past `PROXY_KEY_WAIT_SECONDS`. | ✅ | After `Retry-After`. |
| `502` | `provider_unreachable` | The provider did not answer: connect error or timeout. | ✅ | Yes. |
| `502` | `provider_failed` | The provider replied with an error, or every worker failed the job. | ✅ | Yes. |
| `502` | `job_key_gone` | The pool key that started the crawl is gone. | | No. |
| `503` | `no_provider_available` | A listed provider supports the request, but none can take it now; `message` says why per provider. | | Later. |
| `503` | `no_pool_key` | No enabled pool key. | ✅ | Later. |
| `503` | `job_cancelled` | An admin cancelled the request while it waited for a worker. | ❌ | Resend it. |
| `504` | `provider_timeout` | The provider took longer than `timeout_ms`. | ✅ | Yes, with a longer `timeout_ms`. |

- An empty cell in "Moves to the next provider": the code comes before or after any provider runs.
- `422`: FastAPI's `detail` list, 1 entry per problem:

```json
{
  "detail": [
    {"type": "value_error", "loc": ["body", "providers"], "msg": "Value error, providers: unknown auto; use firecrawl, crawl4ai, firecrawl_cloud"}
  ]
}
```

- Admin and auth errors carry a `detail` text, such as `{"detail": "Not signed in"}`:

| Status | Admin and auth routes |
|---|---|
| `200`, `201`, `204` | Success, created, signed out. |
| `401` | Not signed in, or wrong username or password. |
| `404` | No such key, call, worker, or queued job; or only a key's prefix is stored. |
| `409` | The provider key is already in the pool. |
| `503` | `/health`: Postgres does not answer. |

## Admin routes

- Every admin route needs the session cookie; details in [api-reference.md](api-reference.md).

| Area | Routes |
|---|---|
| Auth | `POST /auth/login`, `POST /auth/logout`, `GET /admin/me` |
| Access keys | `POST`, `GET /admin/api-keys`; `GET /admin/api-keys/{key_id}/key`; `PATCH /admin/api-keys/{key_id}` |
| Providers | `GET /admin/providers` |
| Provider keys | `GET /admin/key-providers`; `POST`, `GET /admin/provider-keys`; `POST /admin/provider-keys/check-credits`; `GET .../{key_id}/key`; `PATCH .../{key_id}` |
| Calls | `GET /admin/calls`, `GET /admin/calls/{call_id}`, `GET /admin/stats`, `GET /admin/call-counts` |
| Cache | `GET`, `PATCH`, `DELETE /admin/cache`; `GET /admin/cache/entries`; `GET`, `DELETE /admin/cache/entries/{entry_id}` |
| Workers | `GET /admin/workers`, `PATCH /admin/workers/{worker_id}`, `GET /admin/worker-jobs` |
| Worker jobs | `POST /admin/worker-jobs/{id}/cancel`, `/send-to-worker`, `/send-to-cloud` |

- `GET /admin/calls` filters: `status` ([CallStatus](#callstatus), repeatable), `operation` ([Operation](#operation)), `provider` ([Provider](#provider)), `served_by` ([ServedBy](#servedby) or `none`), `client`, `worker`, `q`, `since`, `until`, `active`.
- `PATCH /admin/cache` takes `ttl_seconds`; `null` goes back to `CACHE_TTL_SECONDS`.
- `DELETE /admin/cache` filters: `operation`, `q` (URL or query text), `expired`; none deletes every entry.
- `GET /admin/cache/entries` filters: `operation`, `provider`, `q`, `expired`; `limit` and `offset` pick the page.
- A call's `cache_status`: `hit`, `miss`, `ignored`, or null for a crawl or with the cache off.
- A call's `provider` is the provider that served it, or the last one tried.
- `send-to-cloud`: the job leaves the worker queue now.
  - A `firecrawl` job goes on to the self-hosted Firecrawl when it is set.
  - Then, as on a failure, the call moves to the next listed provider, such as `firecrawl_cloud`.

## Configuration

Server `.env` keys that change API behavior:

| Variable | Default | Meaning |
|---|---|---|
| `DEFAULT_PROVIDERS` | `firecrawl,crawl4ai,firecrawl_cloud` | Provider list of a request without `providers`; invalid: the default. |
| `SELF_HOSTED_FIRECRAWL_URL` | empty | The self-hosted Firecrawl of provider `firecrawl`; empty: `firecrawl` runs on workers only. |
| `SELF_HOSTED_FIRECRAWL_API_KEY` | empty | Bearer key the self-hosted Firecrawl expects. |
| `SELF_HOSTED_UNSUPPORTED` | `json,screenshot,search` | Operations and formats provider `firecrawl` does not support. |
| `FIRECRAWL_BASE_URL` | `https://api.firecrawl.dev/v2` | The Firecrawl API root of `firecrawl_cloud`. |
| `PROXY_KEY_WAIT_SECONDS` | `30` | Wait for a rate limited pool key before `429`. |
| `FIRECRAWL_DEFAULT_TIMEOUT_SECONDS` | `315` | Wait for a provider when the body sets no `timeout_ms`. |
| `FIRECRAWL_TIMEOUT_MARGIN_SECONDS` | `15` | Extra wait past `timeout_ms`. |
| `WORKER_MAX_FAILURES` | `3` | Failed jobs in a row before a worker cooldown. |
| `WORKER_COOLDOWN_SECONDS` | `60` | Cooldown length. |
| `WORKER_HEARTBEAT_SECONDS` | `15` | Seconds between worker health checks; `0` turns them off. |
| `WORKER_MAX_MESSAGE_MB` | `64` | Largest message a worker may send, in MB; a larger job result fails the job. |
| `CACHE_TTL_SECONDS` | `3600` | Seconds a cached reply stays fresh, until the Settings page sets a TTL; `0` turns the cache off. |
| `RESPONSE_RETENTION_DAYS` | `0` | Days a call's request and reply stay; `0` keeps them. |
| `AUTH_SESSION_TTL_HOURS` | `168` | Hours a dashboard login lasts. |
| `AUTH_COOKIE_SECURE` | `false` | `true` behind HTTPS. |

- The full list with comments: `scraper_manager/.env.example`.

## Postman

- The collection: [`postman/scraper_manager.postman_collection.json`](postman/scraper_manager.postman_collection.json).
- Import it, then set the collection variables:

| Variable | Value |
|---|---|
| `BASE` | `http://127.0.0.1:8060` |
| `api_key` | A client key, for the Scrape, Map, Search, and Crawl folders. |

- Run Auth, Sign in first; admin requests use the cookie it sets.
- List and create requests save `key_id`, `provider_key_id`, `call_id`, and a crawl's `job_id`.
- Requests that reach `firecrawl_cloud` spend Firecrawl credits.

## Python example

```python
import os

import requests

BASE = "http://127.0.0.1:8060"
HEADERS = {"Authorization": f"Bearer {os.environ['SCRAPER_MANAGER_KEY']}"}

reply = requests.post(
    f"{BASE}/scrape",
    json={"url": "https://example.com", "providers": "crawl4ai,firecrawl_cloud"},
    headers=HEADERS,
    timeout=660,
)
body = reply.json()
if body.get("success"):
    print(body["provider"], body["served_by"], body["served_by_instance_id"])
    print(body["data"]["markdown"][:200])
elif "error" in body:
    print("failed:", reply.status_code, body["error"]["code"], body["error"]["message"])
else:
    print("invalid request:", body["detail"])
```

- Set the client timeout above the server's: each listed provider can take up to `FIRECRAWL_DEFAULT_TIMEOUT_SECONDS` without `timeout_ms`.

## How these docs stay current

- [api-reference.md](api-reference.md), [openapi.json](openapi.json), and the Postman collection come from the code:
  - route docstrings, `tags`, and `responses` in `routes/`;
  - field docstrings in `schemas/`;
  - enum docstrings in `core/enums.py` and `core/errors.py`.
- After changing a route, a field, or an enum: `python main.py --api-docs`.
- `tests/test_api_docs.py` fails while the generated files differ from the code.
- This guide is hand-written: update it when behavior changes.
