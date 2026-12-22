# scraper_manager API guide

Version 1. 1 HTTP API for scraper providers: scrape, map, search, and crawl, with our own fields and 1 reply shape, whichever provider ran the request.

- `firecrawl`: every operation; on workers, a self-hosted Firecrawl, or the Firecrawl API key pool.
- `crawl4ai`: scrape only; on workers only.
- The request's `provider` field is a routing key: a preference, a strict choice, or omitted for auto routing.

## Contents

- [Quickstart](#quickstart)
- [Concepts](#concepts)
- [Providers](#providers)
- [Authentication](#authentication)
- [Conventions](#conventions)
- [Routes](#routes)
- [Routing](#routing)
- [Reply shape](#reply-shape)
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

# Auto routing: the first available provider in PROVIDER_ORDER
curl -s -X POST $BASE/scrape \
  -H "Authorization: Bearer $KEY" -H 'content-type: application/json' \
  -d '{"url": "https://example.com"}'

# Prefer Crawl4AI; Firecrawl runs it when no Crawl4AI worker is usable
curl -s -X POST $BASE/scrape \
  -H "Authorization: Bearer $KEY" -H 'content-type: application/json' \
  -d '{"url": "https://example.com", "provider": "crawl4ai"}'

# Crawl4AI only; an error when no Crawl4AI worker is usable
curl -s -X POST $BASE/scrape \
  -H "Authorization: Bearer $KEY" -H 'content-type: application/json' \
  -d '{"url": "https://example.com", "provider": "crawl4ai:strict"}'
```

- Find the call: dashboard, Calls tab, then click the row.
- Or send requests from the dashboard: New request page; it runs under the client key `admin <username>`.

## Concepts

| Term | Meaning |
|---|---|
| Operation | What a request does: `scrape`, `map`, `search`, or `crawl`; 1 route each. |
| Provider | The scraper that runs it: `firecrawl` or `crawl4ai`. |
| Routing key | The request's `provider` field: which provider runs it, and whether it may fall back. |
| Available | A provider runs the operation and every field, and can take the request now. |
| Worker | A machine running `worker_shell` with 1 or both providers; it connects to the server over a websocket. |
| Self-hosted Firecrawl | Your own Firecrawl at `SELF_HOSTED_FIRECRAWL_URL`. |
| Pool key | A Firecrawl API key the server holds; clients never see it. |
| Call | 1 logged request: its request, reply, provider, workers tried, and pool keys tried. |
| Crawl job | 1 crawl; it runs in the background on the Firecrawl that started it. |

## Providers

The server routes each request to 1 of these providers. The `Provider` enum holds their names.

### Firecrawl

- Name: `firecrawl`.
- Upstream: [firecrawl/firecrawl](https://github.com/firecrawl/firecrawl), API v2.
- Operations: `scrape`, `map`, `search`, `crawl`.
- Runs on, in order:
  1. A worker that runs Firecrawl: scrape and map only.
  2. The self-hosted Firecrawl at `SELF_HOSTED_FIRECRAWL_URL`.
  3. The Firecrawl API, with a pool key from `FIRECRAWL_API_KEYS` or the dashboard.
- `SELF_HOSTED_UNSUPPORTED`, `json,screenshot,search` by default, sends those operations and formats past workers and self-hosted, to the pool.
- Takes every request field, `headers` and format `json` included.
- Needs at least 1 of: a worker with `firecrawl` in `PROVIDERS`, a self-hosted Firecrawl, a pool key.

### Crawl4AI

- Name: `crawl4ai`.
- Upstream: [unclecode/crawl4ai](https://github.com/unclecode/crawl4ai), its Docker API `POST /crawl`.
- Operations: `scrape` only.
- Runs on: workers that run Crawl4AI only; no self-hosted URL, no API, no fallback after it runs.
- Refuses `headers` and format `json`: a `crawl4ai` preference sends those requests to Firecrawl; `crawl4ai:strict` gets `400 provider_unsupported`.
- Needs a worker with `crawl4ai` in `PROVIDERS` and `CRAWL4AI_API_TOKEN` set.

### Capabilities

| Capability | `firecrawl` | `crawl4ai` |
|---|---|---|
| `POST /scrape` | yes | yes |
| `POST /map` | yes | no |
| `POST /search` | yes | no |
| `POST /crawl`, polls, cancel | yes | no |
| Formats `markdown`, `html`, `raw_html`, `links` | yes | yes |
| Format `screenshot` | yes, a URL; pool only by default | yes, a `data:image/png;base64,` URL |
| Format `json` with `json_schema` or `json_prompt` | yes; pool only by default | no |
| `headers` | yes | no |
| `include_tags`, `exclude_tags` | yes | yes, as CSS selectors |
| `only_main_content` | yes | yes, drops `header`, `nav`, `footer`, `aside` |
| `wait_for_ms`, `timeout_ms` | yes | yes |
| `metadata.language` | yes | always `null` |
| Runs on workers | scrape, map | scrape |
| Self-hosted Firecrawl | yes | no |
| Firecrawl API key pool | yes | no |
| `served_by` values | `worker`, `self_hosted`, `firecrawl_api` | `worker` |
| Spends Firecrawl credits | on the pool only | never |

- The reply shape is the same on both; a format a provider did not return fails that try.
- How the server picks between them: [Routing](#routing).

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
- **Enums**: a value outside its enum gets `422` with `type: "enum"`; values are case sensitive.
- **Timestamps**: ISO 8601 in UTC with an offset, such as `2026-12-03T09:30:00.123456+00:00`.
- **IDs**: keys, workers, and crawl jobs have UUIDs; calls have integer ids.
- **Partial updates**: `PATCH` takes only `enabled`.
- **No deletes**: disable a key instead.
- **Versioning**: new routes, reply fields, and enum values can appear within version 1; ignore what you do not know.

## Routes

| Route | Operation | Runs on |
|---|---|---|
| `POST /scrape` | Scrape 1 page. | `firecrawl`, `crawl4ai` |
| `POST /map` | List a site's URLs. | `firecrawl` |
| `POST /search` | Search the web; scrape the results with `formats`. | `firecrawl` |
| `POST /crawl` | Start a crawl; returns a `job_id` at once. | `firecrawl` |
| `GET /crawl/{job_id}` | Crawl progress and pages. | The Firecrawl that started it |
| `DELETE /crawl/{job_id}` | Cancel a crawl. | The Firecrawl that started it |
| `GET /client/me` | Check the client key. | None |

- Every endpoint, body, and reply, generated from the code: [api-reference.md](api-reference.md).
- The running server serves the same schema at `/docs` and `/openapi.json`.

## Routing

### The routing key

`provider` in the body of `/scrape`, `/map`, `/search`, and `/crawl`:

| Value | Kind | Providers tried, in order | Not available |
|---|---|---|---|
| omitted or `null` | auto | Every provider in `PROVIDER_ORDER` | Next provider; none left: `503 no_provider_available` |
| `firecrawl` | preference | `firecrawl`, then the rest of `PROVIDER_ORDER` | Next provider; none left: `503 no_provider_available` |
| `crawl4ai` | preference | `crawl4ai`, then the rest of `PROVIDER_ORDER` | Next provider; none left: `503 no_provider_available` |
| `firecrawl:strict` | strict | `firecrawl` only | Its fallback chain answers: `402`, `503 no_pool_key`, and more |
| `crawl4ai:strict` | strict | `crawl4ai` only | Unsupported: `400 provider_unsupported`; no worker: `503 no_provider_worker` |

- `PROVIDER_ORDER` is `firecrawl,crawl4ai` by default.
- The choice happens once, before the request runs.
- The chosen provider runs it; a failure there returns that provider's error. No second provider runs.
- The reply's `provider` names the provider that ran it.
- The call log keeps the routing key in the stored request body; `calls.provider` holds the provider routing picked.

### When a provider is available

A provider is available when both hold:

1. It supports the request:

| Provider | Operations | Fields it refuses |
|---|---|---|
| `firecrawl` | `scrape`, `map`, `search`, `crawl` | none |
| `crawl4ai` | `scrape` | `headers`; format `json` |

2. It can take the request now:

| Provider | Takes the request now when |
|---|---|
| `firecrawl` | Any of these: a usable worker that runs Firecrawl (scrape and map only); `SELF_HOSTED_FIRECRAWL_URL` set; 1 enabled pool key not out of credits. |
| `crawl4ai` | A usable worker that runs Crawl4AI. |

- A usable worker is connected, enabled, healthy, and its last heartbeat found that provider's API up.
  - The server learns this from each worker's hello (`providers`) and its `worker_status` heartbeats.
- A busy worker, or one in cooldown, still counts: the job waits in the queue for it.
- An operation or format in `SELF_HOSTED_UNSUPPORTED` makes Firecrawl skip workers and the self-hosted URL; the pool still counts.
- A rate limited pool key counts: the call waits up to `PROXY_KEY_WAIT_SECONDS` for it.

### Inside a provider

`firecrawl`, after routing picks it:

1. A usable worker that runs Firecrawl, for scrape and map; workers take jobs round robin.
   - A worker failure, timeout, rejection, or disconnect moves the job to the next untried worker.
2. With no worker tried, the self-hosted Firecrawl at `SELF_HOSTED_FIRECRAWL_URL`.
   - Skipped for an operation or format in `SELF_HOSTED_UNSUPPORTED`, `json,screenshot,search` by default.
   - A connect error, timeout, 4xx, 5xx, non-JSON reply, `success: false`, no data, or a missing requested format moves on.
3. The Firecrawl API with the pool key used longest ago.
   - `402`: the key rests 900s; the next key runs.
   - `429`: the key sleeps for `Retry-After`; the next key runs.

`crawl4ai`, after routing picks it:

1. A usable worker that runs Crawl4AI; a failed try moves to the next untried one.
2. No fallback: every worker failed it gives `502 provider_failed`; the last try timed out gives `504 provider_timeout`.

### Examples

| Request | State | Runs on | Reply |
|---|---|---|---|
| scrape, no `provider` | Firecrawl worker up | `firecrawl`, worker | `200`, `served_by: worker` |
| scrape, `crawl4ai` | Crawl4AI worker up | `crawl4ai`, worker | `200`, `provider: crawl4ai` |
| scrape, `crawl4ai` | No Crawl4AI worker; pool key | `firecrawl`, pool | `200`, `provider: firecrawl` |
| scrape, `crawl4ai`, with `headers` | Crawl4AI worker up | `firecrawl` | `200`, `provider: firecrawl` |
| map, `crawl4ai` | Any | `firecrawl` | `200`, `provider: firecrawl` |
| map, `crawl4ai:strict` | Any | none | `400 provider_unsupported` |
| scrape, `crawl4ai:strict` | No Crawl4AI worker | none | `503 no_provider_worker` |
| scrape, `crawl4ai` | Crawl4AI worker up, its job fails | `crawl4ai` | `502 provider_failed` |
| scrape, `firecrawl` | No worker, no self-hosted, no pool key; no Crawl4AI worker | none | `503 no_provider_available` |
| scrape, `firecrawl:strict` | No worker, no self-hosted, no pool key | `firecrawl`, pool | `503 no_pool_key` |

### Order of checks

1. The client key: missing, wrong, or disabled gets `401 invalid_key`.
2. The body: a bad field or enum value gets `422`.
3. Routing picks the provider, or answers `400` or `503`; no call is logged.
4. The call is logged as `queued` or `running`, then runs on the provider.
5. The reply goes out; the call log stores it with every worker and pool key tried.

## Reply shape

- Success:

```json
{
  "success": true,
  "call_id": 42,
  "provider": "firecrawl",
  "served_by": "self_hosted",
  "data": {}
}
```

| Field | Type | Meaning |
|---|---|---|
| `success` | bool | Always `true`. |
| `call_id` | int or null | The call log id; null when the log write failed. Crawl polls and cancels have none. |
| `provider` | [`Provider`](#provider) | The provider that ran it: `firecrawl` or `crawl4ai`. |
| `served_by` | [`ServedBy`](#servedby) | Who ran it: `worker`, `self_hosted`, or `firecrawl_api`. |
| `data` | object | The operation's data; the same shape whichever provider ran it. |

- Each route below lists the `provider` and `served_by` values it can send.
- Failure: see [Errors](#errors).

## Scrape

`POST /scrape`: `url`, `provider`, plus the page fields. `data` is 1 [page](#page).

| Field | Type | Default | Meaning |
|---|---|---|---|
| `url` | string, http or https, up to 2000 | required | The page. |
| `provider` | [`RoutingKey`](#routingkey) or null | `null` | Which provider runs it. |
| `formats` | list of [`PageFormat`](#pageformat), 1 or more | `["markdown"]` | What to return. |
| `json_schema` | object | none | JSON Schema the `json` result follows. |
| `json_prompt` | string, up to 10000 | none | What to extract into the `json` result. |
| `only_main_content` | bool | `true` | Drop headers, navigation, and footers. |
| `include_tags` | list of strings | none | Keep only these HTML tags, classes, or ids. |
| `exclude_tags` | list of strings | none | Remove these HTML tags, classes, or ids. |
| `wait_for_ms` | int, 0 to 60000 | none | Wait after the page loads, before reading it. |
| `timeout_ms` | int, 1000 to 300000 | none | Give up after this long. |
| `headers` | object of strings | none | HTTP headers sent to the page; Firecrawl only. |

- Format `json` needs `json_schema` or `json_prompt`; either one without `json` gets `422`.
- `crawl4ai` refuses `headers` and format `json`: a preference skips it, a strict key gets `400`.
- On `crawl4ai`:
  - `html` is cleaned HTML; `raw_html` is the full HTML.
  - `screenshot` is a `data:image/png;base64,` URL.
  - `only_main_content` drops `header`, `nav`, `footer`, and `aside` tags.
  - `metadata.language` is always null.

```json
{
  "url": "https://example.com/product/1",
  "provider": "firecrawl",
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
  "provider": "firecrawl",
  "served_by": "firecrawl_api",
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

| Field | Type | Values and meaning |
|---|---|---|
| `success` | bool | Always `true`. |
| `call_id` | int or null | The call log id; null when the log write failed. |
| `provider` | string | `firecrawl`: Firecrawl ran it. `crawl4ai`: a Crawl4AI worker ran it. |
| `served_by` | string | `worker`: a connected worker ran it; always the case for `crawl4ai`. `self_hosted`: the self-hosted Firecrawl; Firecrawl only. `firecrawl_api`: the Firecrawl API, with a pool key; Firecrawl only. |
| `data` | [Page](#page) | The scraped page; a format not in `formats` is `null`. |

## Map

`POST /map` lists a site's URLs without scraping them. Firecrawl only.

| Field | Type | Default | Meaning |
|---|---|---|---|
| `url` | string | required | The site. |
| `provider` | [`RoutingKey`](#routingkey) or null | `null` | `crawl4ai` routes to Firecrawl; `crawl4ai:strict` gets `400`. |
| `search` | string | none | Order the URLs by relevance to this text. |
| `limit` | int, 1 to 100000 | Firecrawl's 5000 | Most URLs to return. |
| `include_subdomains` | bool | `true` | Include URLs on subdomains. |
| `ignore_query_parameters` | bool | `true` | Treat URLs that differ only by query string as 1. |
| `sitemap` | [`MapSitemap`](#mapsitemap) | `include` | How to use the sitemap. |
| `timeout_ms` | int, 1000 to 300000 | none | Give up after this long. |

Reply:

```json
{
  "success": true,
  "call_id": 4183,
  "provider": "firecrawl",
  "served_by": "worker",
  "data": {"links": [{"url": "https://example.com/pricing", "title": "Pricing", "description": null}]}
}
```

| Field | Type | Values and meaning |
|---|---|---|
| `success` | bool | Always `true`. |
| `call_id` | int or null | The call log id; null when the log write failed. |
| `provider` | string | Always `firecrawl`: only Firecrawl runs this route. |
| `served_by` | string | `worker`: a connected worker ran it. `self_hosted`: the self-hosted Firecrawl. `firecrawl_api`: the Firecrawl API, with a pool key. |
| `data.links` | list of [MapLink](#maplink) | Every URL found; most relevant first with `search`. |

## Search

`POST /search` searches the web. Firecrawl only; workers do not run it.

| Field | Type | Default | Meaning |
|---|---|---|---|
| `query` | string, 1 to 500 | required | What to search for. |
| `provider` | [`RoutingKey`](#routingkey) or null | `null` | `crawl4ai` routes to Firecrawl; `crawl4ai:strict` gets `400`. |
| `limit` | int, 1 to 100 | `10` | Most results per source. |
| `sources` | list of [`SearchSource`](#searchsource), 1 or more | `["web"]` | Which results. |
| `time_range` | [`TimeRange`](#timerange) | none | Only results from this past period. |
| `country` | string, 2 capital letters | none | Country code, such as `US`. |
| `location` | string | none | Place, such as `San Francisco,California,United States`. |
| `include_domains` | list of strings | none | Only results from these domains. |
| `exclude_domains` | list of strings | none | No results from these domains; not with `include_domains`. |
| `formats` | list of [`SearchFormat`](#searchformat) | none | Scrape each web and news result; null scrapes nothing. |
| `only_main_content` | bool | `true` | With `formats`, drop headers, navigation, and footers. |
| `timeout_ms` | int, 1000 to 300000 | none | Give up after this long. |

| Field | Type | Values and meaning |
|---|---|---|
| `success` | bool | Always `true`. |
| `call_id` | int or null | The call log id; null when the log write failed. |
| `provider` | string | Always `firecrawl`: only Firecrawl runs this route. |
| `served_by` | string | `self_hosted`: the self-hosted Firecrawl. `firecrawl_api`: the Firecrawl API, with a pool key. Never `worker`. |
| `data.web` | list of [WebResult](#webresult) or null | Null unless `sources` has `web`. |
| `data.news` | list of [NewsResult](#newsresult) or null | Null unless `sources` has `news`. |
| `data.images` | list of [ImageResult](#imageresult) or null | Null unless `sources` has `images`. |
| `data.warning` | string or null | A note from the search, such as fewer results than asked. |
- Without `formats`, a search costs fewer Firecrawl credits.

## Crawl

`POST /crawl` starts a crawl and returns at once. Firecrawl only.

| Field | Type | Default | Meaning |
|---|---|---|---|
| `url` | string | required | Where the crawl starts. |
| `provider` | [`RoutingKey`](#routingkey) or null | `null` | `crawl4ai` routes to Firecrawl; `crawl4ai:strict` gets `400`. |
| `limit` | int, 1 to 10000 | `100` | Most pages to crawl. |
| `include_paths` | list of regex strings | none | Only URL paths matching these. |
| `exclude_paths` | list of regex strings | none | Skip URL paths matching these. |
| `max_discovery_depth` | int, 0 or more | none | Links deep to follow; the start page and sitemap pages are 0. |
| `sitemap` | [`CrawlSitemap`](#crawlsitemap) | `include` | How to use the sitemap. |
| `crawl_entire_domain` | bool | `false` | Follow links outside the start path, on the same domain. |
| `allow_subdomains` | bool | `false` | Follow links to subdomains. |
| `allow_external_links` | bool | `false` | Follow links to other domains. |
| `ignore_query_parameters` | bool | `false` | Treat URLs that differ only by query string as 1. |
| page fields | | | Every [Scrape](#scrape) field from `formats` to `headers`, for each page. |

Start reply:

| Field | Type | Values and meaning |
|---|---|---|
| `success` | bool | Always `true`. |
| `call_id` | int or null | The call log id; null when the log write failed. |
| `provider` | string | Always `firecrawl`: only Firecrawl runs this route. |
| `served_by` | string | `self_hosted`: the self-hosted Firecrawl runs the crawl. `firecrawl_api`: the Firecrawl API runs it. Every poll and cancel goes to the same one. |
| `data.job_id` | string (uuid) | Poll `GET /crawl/{job_id}` with it. |
| `data.status` | string | Always `scraping` at the start. |

- Poll `GET /crawl/{job_id}` every few seconds:

```json
{
  "success": true,
  "provider": "firecrawl",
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

Poll reply:

| Field | Type | Values and meaning |
|---|---|---|
| `success` | bool | Always `true`; a poll has no `call_id`. |
| `provider` | string | Always `firecrawl`. |
| `served_by` | string | `self_hosted` or `firecrawl_api`: whichever started the crawl. |
| `data.job_id` | string (uuid) | The crawl's id. |
| `data.status` | [CrawlState](#crawlstate) | `scraping`: runs. `completed`: every page is in. `failed`: stopped on an error. `cancelled`: a client cancelled it. |
| `data.total` | int or null | Pages found so far. |
| `data.completed` | int or null | Pages read so far. |
| `data.credits_used` | int or null | Firecrawl credits spent so far. |
| `data.expires_at` | string or null | When Firecrawl deletes the results. |
| `data.next_skip` | int or null | More pages wait: send it as `skip`; null once every page is in. |
| `data.pages` | list of [Page](#page) | The pages in this part of the results. |

- Each reply holds up to about 10 MB of pages; while `next_skip` is set, call again with `?skip=<next_skip>`.
- `DELETE /crawl/{job_id}` cancels it; pages read before stay readable.
  - Reply: `success` `true`, `provider` `firecrawl`, the crawl's `served_by`, `data.job_id`, and `data.status` always `cancelled`.
- Only the client key that started a crawl can poll or cancel it; any other gets `404 job_not_found`.
- Polls and cancels go to the Firecrawl that started the crawl, with the same pool key.

## Objects

### Page

1 scraped page. A format not requested is `null`.

| Field | Type | Meaning |
|---|---|---|
| `markdown` | string or null | The page as Markdown. |
| `html` | string or null | Cleaned HTML. |
| `raw_html` | string or null | HTML as the page served it. |
| `links` | list or null | Links found on the page. |
| `screenshot` | string or null | A URL on Firecrawl; a `data:image/png;base64,` URL on Crawl4AI. |
| `json` | any | The extracted JSON; Firecrawl only. |
| `warning` | string or null | A note from the scraper, such as a partial result. |
| `metadata` | [PageMetadata](#pagemetadata) | Facts about the page. |

### PageMetadata

| Field | Type | Meaning |
|---|---|---|
| `title` | string or null | The page title. |
| `description` | string or null | The meta description. |
| `language` | string or null | Such as `en`; always null on Crawl4AI. |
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

`url`, `title`, `snippet`, `date`, `image_url`, `position` (rank from 1), and `page`.

### ImageResult

`url` (the page), `title`, `image_url`, `image_width`, `image_height`, `position`.

## Enums

Every fixed value the API takes or sends. A new value can appear within version 1.

### RoutingKey

The request's `provider` field. See [Routing](#routing).

| Value | Meaning |
|---|---|
| omitted or `null` | Auto: the first available provider in `PROVIDER_ORDER`. |
| `firecrawl` | Prefer Firecrawl; not available: the next available provider. |
| `crawl4ai` | Prefer Crawl4AI; not available: the next available provider. |
| `firecrawl:strict` | Firecrawl only; its own chain answers when nothing runs it. |
| `crawl4ai:strict` | Crawl4AI only; not available: `400` or `503`. |

### Provider

In replies, the call log, and the `provider` filter of `GET /admin/calls`.

| Value | Meaning |
|---|---|
| `firecrawl` | Firecrawl: every operation; workers, self-hosted, or the API key pool. |
| `crawl4ai` | Crawl4AI: scrape only; workers only. |

### ServedBy

| Value | Meaning |
|---|---|
| `worker` | A connected worker ran it, on the reply's `provider`; scrape and map only. |
| `self_hosted` | The self-hosted Firecrawl at `SELF_HOSTED_FIRECRAWL_URL`. |
| `firecrawl_api` | The Firecrawl API, with a pool key. |

- `crawl4ai` is always `worker`; search and crawl are never `worker`.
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
| `links` | Links found on the page. |
| `screenshot` | A screenshot: a URL on Firecrawl, a data URL on Crawl4AI. |
| `json` | Structured data from `json_schema` or `json_prompt`; Firecrawl only. |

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
| `running` | Runs on a worker, the self-hosted Firecrawl, or the key pool. |
| `completed` | Ended with a status below 400. |
| `failed` | Ended with a status of 400 or above, or the server stopped first. |

### ApiKeyKind

| Value | Meaning |
|---|---|
| `client` | Sends requests to the scraper routes; starts with `sc_`. |
| `worker` | A self-hosted worker on `/ws/worker`; starts with `sf_`. |

### KeyOutcome

How 1 pool key try ended, in a call's `firecrawl_keys`.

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
  "error": {"code": "pool_out_of_credits", "message": "All 2 Firecrawl keys are out of credits"}
}
```

| Field | Type | Values and meaning |
|---|---|---|
| `success` | bool | Always `false`. |
| `call_id` | int or null | The call log id; null in the cases below. |
| `error.code` | [ErrorCode](#errorcode) | A stable code; branch on it. |
| `error.message` | string | Readable detail for people; it can change. |

- `call_id` is null for a bad key, a request routing refused, a crawl poll or cancel, and a failed log write.

### ErrorCode

| Status | `error.code` | Meaning | Retry? |
|---|---|---|---|
| `400` | `provider_rejected` | The provider refused a value in the request. | No; fix the request. |
| `400` | `provider_unsupported` | A strict provider does not run this operation or field. | No; change `provider` or the request. |
| `401` | `invalid_key` | Missing, wrong, or disabled client key. | No. |
| `402` | `pool_out_of_credits` | Every pool key is out of credits. | Later. |
| `404` | `job_not_found` | No crawl with this id for this client key. | No. |
| `429` | `pool_rate_limited` | Every pool key stayed rate limited past `PROXY_KEY_WAIT_SECONDS`. | After `Retry-After`. |
| `502` | `provider_unreachable` | The provider did not answer: connect error or timeout. | Yes. |
| `502` | `provider_failed` | The provider replied with an error, or every worker failed the job. | Yes. |
| `502` | `job_key_gone` | The pool key that started the crawl is gone. | No. |
| `503` | `no_provider_available` | No provider can run the request now; `message` says why per provider. | Later. |
| `503` | `no_provider_worker` | No usable worker runs the strict provider. | Later. |
| `503` | `no_pool_key` | No enabled pool key. | Later. |
| `503` | `job_cancelled` | An admin cancelled the request while it waited for a worker. | Resend it. |
| `504` | `provider_timeout` | The provider took longer than `timeout_ms`. | Yes, with a longer `timeout_ms`. |

- `422`: FastAPI's `detail` list, 1 entry per problem:

```json
{
  "detail": [
    {"type": "enum", "loc": ["body", "provider"], "msg": "Input should be 'firecrawl', 'crawl4ai', 'firecrawl:strict' or 'crawl4ai:strict'"}
  ]
}
```

- Admin and auth errors carry a `detail` text, such as `{"detail": "Not signed in"}`:

| Status | Admin and auth routes |
|---|---|
| `200`, `201`, `204` | Success, created, signed out. |
| `401` | Not signed in, or wrong username or password. |
| `404` | No such key, call, worker, or queued job; or only a key's prefix is stored. |
| `409` | The Firecrawl key is already in the pool. |
| `503` | `/health`: Postgres does not answer. |

## Admin routes

- Every admin route needs the session cookie; details in [api-reference.md](api-reference.md).

| Area | Routes |
|---|---|
| Auth | `POST /auth/login`, `POST /auth/logout`, `GET /admin/me` |
| Access keys | `POST`, `GET /admin/api-keys`; `GET /admin/api-keys/{key_id}/key`; `PATCH /admin/api-keys/{key_id}` |
| Firecrawl keys | `POST`, `GET /admin/firecrawl-keys`; `POST /admin/firecrawl-keys/check-credits`; `GET .../{key_id}/key`; `PATCH .../{key_id}` |
| Calls | `GET /admin/calls`, `GET /admin/calls/{call_id}`, `GET /admin/stats`, `GET /admin/call-counts` |
| Workers | `GET /admin/workers`, `PATCH /admin/workers/{worker_id}`, `GET /admin/worker-jobs` |
| Worker jobs | `POST /admin/worker-jobs/{id}/cancel`, `/send-to-worker`, `/send-to-cloud` |

- `GET /admin/calls` filters: `status` ([CallStatus](#callstatus), repeatable), `operation` ([Operation](#operation)), `provider` ([Provider](#provider)), `served_by` ([ServedBy](#servedby) or `none`), `client`, `worker`, `q`, `since`, `until`, `active`.
- `send-to-cloud` on a Crawl4AI job: it has no cloud, so the client gets `503 no_provider_worker`.

## Configuration

Server `.env` keys that change API behavior:

| Variable | Default | Meaning |
|---|---|---|
| `PROVIDER_ORDER` | `firecrawl,crawl4ai` | Auto routing order, and the fallback order after a preference; unlisted providers follow. |
| `FIRECRAWL_API_KEYS` | empty | Pool keys, comma separated; synced at server start. |
| `FIRECRAWL_BASE_URL` | `https://api.firecrawl.dev/v2` | Firecrawl API root. |
| `SELF_HOSTED_FIRECRAWL_URL` | empty | Self-hosted Firecrawl root; empty skips it. |
| `SELF_HOSTED_FIRECRAWL_API_KEY` | empty | Bearer key the self-hosted Firecrawl expects. |
| `SELF_HOSTED_UNSUPPORTED` | `json,screenshot,search` | Firecrawl operations and formats that skip workers and the self-hosted URL. |
| `PROXY_KEY_WAIT_SECONDS` | `30` | Wait for a rate limited pool key before `429`. |
| `FIRECRAWL_DEFAULT_TIMEOUT_SECONDS` | `315` | Wait for a provider when the body sets no `timeout_ms`. |
| `FIRECRAWL_TIMEOUT_MARGIN_SECONDS` | `15` | Extra wait past `timeout_ms`. |
| `WORKER_MAX_FAILURES` | `3` | Failed jobs in a row before a worker cooldown. |
| `WORKER_COOLDOWN_SECONDS` | `60` | Cooldown length. |
| `WORKER_HEARTBEAT_SECONDS` | `15` | Seconds between worker health checks; `0` turns them off. |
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
- List and create requests save `key_id`, `firecrawl_key_id`, `call_id`, and a crawl's `job_id`.
- Scrape, Map, Search, and Crawl requests can spend Firecrawl credits.

## Python example

```python
import os

import requests

BASE = "http://127.0.0.1:8060"
HEADERS = {"Authorization": f"Bearer {os.environ['SCRAPER_MANAGER_KEY']}"}

reply = requests.post(
    f"{BASE}/scrape",
    json={"url": "https://example.com", "provider": "crawl4ai"},
    headers=HEADERS,
    timeout=360,
)
body = reply.json()
if body.get("success"):
    print(body["provider"], body["served_by"], body["data"]["markdown"][:200])
elif "error" in body:
    print("failed:", reply.status_code, body["error"]["code"], body["error"]["message"])
else:
    print("invalid request:", body["detail"])
```

- Set the client timeout above the server's: a worker try plus the pool can take over 315s without `timeout_ms`.

## How these docs stay current

- [api-reference.md](api-reference.md), [openapi.json](openapi.json), and the Postman collection come from the code:
  - route docstrings, `tags`, and `responses` in `routes/`;
  - field docstrings in `schemas/`;
  - enum docstrings in `core/enums.py` and `core/errors.py`.
- After changing a route, a field, or an enum: `python main.py --api-docs`.
- `tests/test_api_docs.py` fails while the generated files differ from the code.
- This guide is hand-written: update it when behavior changes.
