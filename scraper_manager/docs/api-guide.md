# scraper_manager API guide

1 HTTP API to scrape a page, list a site's URLs, search the web, and crawl a site.

- You send 1 kind of request, and get 1 kind of reply.
- Behind it, 1 of 6 [providers](#providers) does the work: your own machines, or a paid API.
- If a provider fails, the next one in your list takes over.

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
- [Proxies](#proxies)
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

# The server picks the provider
curl -s -X POST $BASE/scrape \
  -H "Authorization: Bearer $KEY" -H 'content-type: application/json' \
  -d '{"url": "https://example.com"}'

# Crawl4AI first; the Firecrawl API if that fails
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
| Provider | The scraper that runs your request, such as `crawl4ai` or `tavily_cloud`. |
| Client key | The key your app sends with each request; it starts with `sc_`. |
| API key | A key of a paid provider. The server holds it; your app never sees it. The code calls it a pool key. |
| Worker | A machine of yours that runs Firecrawl, Crawl4AI, or both for the server. |
| Call | 1 request in the log on the dashboard, Calls tab. |
| Crawl job | 1 crawl. It runs in the background; you ask for its progress. |

## Providers

A provider is the scraper that does the work for your request. You send the same request and get the same reply shape, whichever provider runs it.

| Provider | What it is | Cost |
|---|---|---|
| `firecrawl` | Firecrawl on your own machines | Free |
| `crawl4ai` | Crawl4AI on your own machines | Free |
| `firecrawl_cloud` | The [Firecrawl](https://docs.firecrawl.dev/api-reference/introduction) API | Firecrawl credits |
| `tavily_cloud` | The [Tavily](https://docs.tavily.com) API | Tavily credits |
| `exa_cloud` | The [Exa](https://exa.ai/docs) API | US dollars |
| `tinyfish_cloud` | The [TinyFish](https://docs.tinyfish.ai) API | US dollars, after a free allowance |

The names that end in `_cloud` are paid APIs. The server holds the API keys for them; your app never needs one.

### Choose a provider

List the providers you want in `providers`, best one first:

```json
{"url": "https://example.com", "providers": "crawl4ai,tavily_cloud"}
```

- The server tries them in that order. If 1 fails or cannot run the request, it tries the next.
- Without `providers`, the server tries `firecrawl`, then `crawl4ai`, then `firecrawl_cloud`. An admin can change this list with `DEFAULT_PROVIDERS`.
- The `provider` field of the reply names the one that ran it.

### What each provider can do

**Operations**

| Provider | Scrape | Map | Search | Crawl |
|---|---|---|---|---|
| `firecrawl` | ✅ | ✅ | ❌ | ✅ |
| `crawl4ai` | ✅ | ✅ | ❌ | ❌ |
| `firecrawl_cloud` | ✅ | ✅ | ✅ | ✅ |
| `tavily_cloud` | ✅ | ✅ | ✅ | ❌ |
| `exa_cloud` | ✅ | ❌ | ✅ | ❌ |
| `tinyfish_cloud` | ✅ | ❌ | ✅ | ❌ |

**Page formats**, the values of `formats`

| Provider | `markdown` | `html` | `raw_html` | `links` | `screenshot` | `json` |
|---|---|---|---|---|---|---|
| `firecrawl` | ✅ | ✅ | ✅ | ✅ | ❌ | ❌ |
| `crawl4ai` | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ |
| `firecrawl_cloud` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `tavily_cloud` | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| `exa_cloud` | ✅ | ❌ | ❌ | ✅ | ❌ | ❌ |
| `tinyfish_cloud` | ✅ | ✅ | ❌ | ✅ | ❌ | ❌ |

These tables show a default setup. An admin who adds the missing parts to the self-hosted Firecrawl can turn on search, `screenshot`, and `json` for `firecrawl`; see [For admins](#for-admins-set-up-providers).

### Options that skip a provider

Some options work only on some providers. If your request uses an option below, the server skips the providers next to it and tries the next one in your list. If none is left, you get `400 provider_unsupported` with the reasons.

| Request | Option | Skipped providers |
|---|---|---|
| Scrape | `headers` | `crawl4ai`, `tavily_cloud`, `exa_cloud`, `tinyfish_cloud` |
| Scrape | `wait_for_ms` | `tavily_cloud`, `exa_cloud`, `tinyfish_cloud` |
| Scrape | `include_tags`, `exclude_tags` | `tavily_cloud`, `exa_cloud` |
| Scrape | `only_main_content: false` | `tavily_cloud`, `tinyfish_cloud` |
| Scrape | `markdown` and `html` together | `tavily_cloud`, `exa_cloud`, `tinyfish_cloud` |
| Map | `search` | `tavily_cloud` |
| Map | `sitemap: only` | `tavily_cloud` |
| Map | a URL with a port, such as `https://example.com:8443` | `crawl4ai` |
| Scrape, map | `proxy`, `proxy_id` | `firecrawl`; the `_cloud` providers ignore it |
| Search | `limit` over 10 | `tinyfish_cloud` |
| Search | `limit` over 20 | `tavily_cloud`, `tinyfish_cloud` |
| Search | `sources` with `images`, or with 2 sources | `tavily_cloud`, `exa_cloud`, `tinyfish_cloud` |
| Search | `location` | `tavily_cloud`, `exa_cloud`, `tinyfish_cloud` |
| Search | `country` | `tavily_cloud` |
| Search | `time_range: hour` | `tavily_cloud` |
| Search | any `formats` | `tinyfish_cloud` |

For example, `headers` with `"tavily_cloud,firecrawl_cloud"` runs on `firecrawl_cloud`.

- `tinyfish_cloud` also skips a scrape with more than 20 entries in `include_tags` or `exclude_tags`, and a search with more than 1,000 characters of domains.

### Differences in the reply

The reply has the same fields on every provider, but some values differ:

| Field | What differs |
|---|---|
| `screenshot` | A link to the image on `firecrawl_cloud`; the image itself, as a `data:image/` URL, on `crawl4ai`. |
| `metadata.description` | Always null on `tavily_cloud` and `exa_cloud`. |
| `metadata.language` | Always null on `crawl4ai`, `tavily_cloud`, and `exa_cloud`. |
| `metadata.status_code`, `metadata.content_type` | Always null on `tavily_cloud`, `exa_cloud`, and `tinyfish_cloud`. |

### For admins: set up providers

| Provider | What it needs |
|---|---|
| `firecrawl` | A worker that runs Firecrawl, or your Firecrawl server at `SELF_HOSTED_FIRECRAWL_URL`. Crawl needs the server; workers only scrape and map. |
| `crawl4ai` | A worker with `crawl4ai` in `PROVIDERS` and `CRAWL4AI_API_TOKEN` set. |
| every `_cloud` provider | 1 or more API keys, added on the dashboard, Provider keys tab. |

- `firecrawl` uses its workers first, then your Firecrawl server.
- A busy worker still takes requests; they wait in its queue.
- `SELF_HOSTED_UNSUPPORTED` lists what `firecrawl` leaves to other providers: `json,screenshot,search` by default. Remove a name once your Firecrawl has the part it needs:
  - `json`: an LLM provider
  - `screenshot`: the Fire-engine service
  - `search`: a search backend; search then runs on your Firecrawl server
- `provider_fallback: true` in a request can use any `_cloud` provider that has a key, which costs money.

**Several keys for 1 provider.** Each request uses the key that was idle the longest. When a provider refuses a key, the server pauses that key and tries the next one:

| Reason | Pause |
|---|---|
| Too many requests | As long as the provider asks; 60 seconds if it does not say |
| Out of credits | 15 minutes |
| TinyFish daily free allowance used up | Until 00:00 UTC |

### For admins: credit limits

You can give each key a credit limit on the Provider keys tab, per month or in total. The server stops using a key that reached its limit. Monthly limits start again on the first of the month, 00:00 UTC.

How the server knows what a key has spent. "Outside use" is what the key spends without this server; "Balance" is what the dashboard shows.

| Provider | Limit in | How spending is counted | Counts outside use | Balance |
|---|---|---|---|---|
| `firecrawl_cloud` | credits | The account balance goes down | Yes | Shown |
| `tavily_cloud` | credits | The cost in each reply | No | Shown |
| `exa_cloud` | US dollars | The cost in each reply | No | The limit minus counted spending; without a limit, the spending |
| `tinyfish_cloud` | US dollars | The account balance goes down | Yes | Shown |

- The server reads the balance when it starts, every 15 minutes, when you add a key, and when you click Check credits. `FIRECRAWL_CREDITS_CHECK_SECONDS` changes the 15 minutes for all providers.
- A key can go slightly over its limit: requests already running still finish, and spending counted from the balance shows only at the next check.
- 2 `firecrawl_cloud` or `tinyfish_cloud` keys of the same account share 1 balance, so each key counts the spending of both.
- Exa does not show a balance to a normal API key. The cost in its replies is an estimate, so the bill can differ slightly.

## Routing

2 fields decide who runs a request. Scrape, map, search, and crawl all take them:

| Field | Default | What it does |
|---|---|---|
| `providers` | the server's default list | The providers that may run the request, in the order to try them. |
| `provider_fallback` | `false` | `true`: when your list is used up, try every other provider too, paid ones included. |

### Write the list

| `providers` | Tried in this order |
|---|---|
| left out, or `null` | `firecrawl`, `crawl4ai`, `firecrawl_cloud`, unless an admin changed `DEFAULT_PROVIDERS` |
| `"crawl4ai"` | `crawl4ai` only |
| `"crawl4ai,firecrawl_cloud"` | `crawl4ai`, then `firecrawl_cloud` |

Use each name once. An unknown name gets `422`.

### What happens to a request

1. The server leaves out the providers that cannot do the request; see [Options that skip a provider](#options-that-skip-a-provider). None left: `400 provider_unsupported`.
2. It looks for a saved reply to the same request; see [Cache](#cache). Found: you get it at once.
3. It picks the first provider in your list that is ready. None is ready: `503 no_provider_available`, or `402 pool_out_of_credits` when all of them are out of credits.
4. That provider runs the request. It works: you get the reply.
5. It fails: the next ready provider runs it. Nobody left: you get the last provider's error.

A provider is **ready** when it can start now: a self-hosted one has a healthy worker connected, or its Firecrawl server is set up; a `_cloud` one has an API key with credits.

2 errors stop the request without trying the next provider: `provider_rejected`, because the request itself is wrong, and `job_cancelled`, because an admin stopped it.

### Use every provider as a backup

```json
{"url": "https://example.com", "providers": "crawl4ai", "provider_fallback": true}
```

The server tries `crawl4ai` first, then every other provider that can do the request. This can cost money, because it includes every `_cloud` provider with an API key.

### Examples

In these examples, `crawl4ai` and `firecrawl_cloud` are ready, and `firecrawl` is not.

| You send | What happens | You get |
|---|---|---|
| a scrape without `providers` | `firecrawl` is not ready, so `crawl4ai` runs it | a reply from `crawl4ai` |
| a scrape with `headers`, `"crawl4ai,firecrawl_cloud"` | `crawl4ai` cannot send headers, so `firecrawl_cloud` runs it | a reply from `firecrawl_cloud` |
| a scrape, `"crawl4ai,firecrawl_cloud"` | `crawl4ai` fails, so `firecrawl_cloud` runs it | a reply from `firecrawl_cloud` |
| a scrape, `"crawl4ai"` | `crawl4ai` fails, and the list has no other provider | `502 provider_failed` |
| a search, `"crawl4ai"` | `crawl4ai` cannot search | `400 provider_unsupported` |
| a scrape, `"firecrawl"` | `firecrawl` is not ready | `503 no_provider_available` |

## Authentication

| Routes | Send |
|---|---|
| `/scrape`, `/map`, `/search`, `/crawl`, `/client/me` | `Authorization: Bearer <client key>` or `X-API-Key: <client key>` |
| `/admin/...` | The `scraper_manager_session` cookie from `POST /auth/login` |
| `/health`, `/auth/login`, `/auth/logout` | Nothing |

- Client keys look like `sc_` plus 43 url-safe characters; worker keys start with `sf_`.
- Create a client key in the dashboard: Access keys tab, kind `client`, Generate key.
  - Or `POST /admin/api-keys` with `{"name": "...", "kind": "client"}` while signed in.
- Pause a key: switch Enabled off, or `PATCH /admin/api-keys/{key_id}` with `{"enabled": false}`.
- Delete a key: the red trash button at the end of its row, or `DELETE /admin/api-keys/{key_id}`. It stops at once and cannot come back.
- A worker key on a scraper route gets `401 invalid_key`.
- A signed in dashboard user without a key runs scraper calls under the client key `admin <username>`.
- Dashboard users come from `python main.py --create-user <username>`; a login lasts `AUTH_SESSION_TTL_HOURS`.

## Conventions

- **JSON**: send `Content-Type: application/json`; every reply is JSON.
- **snake_case**: every request and reply field.
- **Strict bodies**: scrape, map, search, and crawl answer an unknown field with `422`; most admin routes ignore it.
- **Enums**: a value outside its enum gets `422`; values are case sensitive.
- **Timestamps**: ISO 8601 in UTC with an offset, such as `2026-12-03T09:30:00.123456+00:00`.
- **IDs**: keys, workers, and crawl jobs have UUIDs; calls have integer ids.
- **Partial updates**: `PATCH` changes only the fields you send. Every key and worker takes `enabled`; provider keys also take `credit_limit` and `limit_period`; `/admin/cache` takes `ttl_seconds`.
- **Key deletes**: a delete is final and erases the secret; calls keep the key's name. Disable a key to stop it for a while.
- **Versioning**: new routes, reply fields, and enum values can appear within version 1; ignore what you do not know.

## Routes

| Route | Operation | Providers that support it |
|---|---|---|
| `POST /scrape` | Scrape 1 page. | every provider |
| `POST /map` | List a site's URLs. | `firecrawl`, `crawl4ai`, `firecrawl_cloud`, `tavily_cloud` |
| `POST /search` | Search the web; scrape the results with `formats`. | every `_cloud` provider; `firecrawl` once `search` leaves `SELF_HOSTED_UNSUPPORTED` |
| `POST /crawl` | Start a crawl; returns a `job_id` at once. | `firecrawl` (self-hosted server), `firecrawl_cloud` |
| `GET /crawl/{job_id}` | Crawl progress and pages. | The provider that started it |
| `DELETE /crawl/{job_id}` | Cancel a crawl. | The provider that started it |
| `GET /client/me` | Check the client key. | None |

- Every endpoint, body, and reply, generated from the code: [api-reference.md](api-reference.md).
- The running server serves the same schema at `/docs` and `/openapi.json`.

## Reply shape

Every successful reply looks like this; only `data` differs per request:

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
| `call_id` | int or null | The number of the call on the dashboard, Calls tab; null when it was not logged. |
| `provider` | [Provider](#provider) | The provider that ran it. |
| `served_by` | [ServedBy](#servedby) | Where it ran; see the table below. |
| `served_by_instance_id` | string or null | The exact machine or API key; see the table below. |
| `cached_at` | string or null | When a saved reply was made; null for a fresh one. |
| `data` | object | The result. |

`provider` says which provider ran the request. `served_by` says where:

| `served_by` | Where it ran | `served_by_instance_id` |
|---|---|---|
| `worker` | A worker machine, for `firecrawl` and `crawl4ai` | The worker's name |
| `self_hosted` | Your own Firecrawl server, for `firecrawl` | The server's host name |
| `cloud_api` | The provider's paid API, for every `_cloud` provider | The id of the API key |
| `cache` | Nowhere: it is a saved reply; `provider` ran it the first time | null |

Crawl polls and cancels have no `call_id` and no `cached_at`. They repeat the other values of the crawl start.

A failed request has an `error` instead of `data`; see [Errors](#errors).

## Cache

The server saves successful scrape, map, and search replies, for 1 day by default. The same request then gets the saved reply at once, at no cost.

- A saved reply has `"served_by": "cache"`, and `cached_at` says when it was made.
- To get a fresh result, send `"ignore_cache": true`. The new reply replaces the saved one.
- 2 requests are the same when every field that changes the result is the same. `providers`, `provider_fallback`, and `timeout_ms` do not count.
- You get a saved reply only from a provider your request allows.
- All client keys share the saved replies.
- Crawls and failed requests are not saved. Error pages of a site, such as a 404, are not saved either when the provider reports the page's status; `tavily_cloud` and `exa_cloud` do not.

A fresh result reads the live page, with 2 exceptions: `tavily_cloud` can return Tavily's own copy, and `exa_cloud` returns its last copy when the live page does not load.

**For admins.** The Settings page sets how long replies stay, and `0` turns the cache off. Until you set it there, `CACHE_TTL_SECONDS` applies. The Cache page lists and deletes saved replies.

## Proxies

A worker can load pages through an outbound proxy, such as a residential one. Send a proxy with a request, or let an admin set one per worker.

**With a request.** `/scrape` and `/map` take 1 of these:

```json
{"url": "https://example.com", "providers": "crawl4ai", "proxy": "user:pass@host:port"}
```

```json
{"url": "https://example.com", "providers": "crawl4ai", "proxy": {"url": "host:port", "username": "user", "password": "pass"}}
```

```json
{"url": "https://example.com", "providers": "crawl4ai", "proxy_id": "ID_FROM_THE_PROXIES_PAGE"}
```

- `crawl4ai` uses the proxy, in place of the worker's own. A scrape takes a few seconds longer.
- `firecrawl` skips the request. The `_cloud` providers run it without the proxy; leave them out of `providers` when the proxy matters.
- `http://` in front of the address is optional. No port means `80`.
- A password can hold `@`, `/`, or `#`. `%XX` counts as percent-encoding; send a `%` as `%25`.
- An address in `proxy` must be public. A saved proxy can be private.
- The call log shows the password as `***`.

**For every request of a worker.** An admin assigns a proxy to it:

- Every scrape and map of that worker goes through it, on `firecrawl` and `crawl4ai`.
- Each worker has 1 proxy at a time; several workers can share 1.
- The server does not look at proxies when it picks a worker. A retry on another worker or provider can go out without one.
- The `_cloud` providers and the self-hosted Firecrawl of `SELF_HOSTED_FIRECRAWL_URL` do not use these proxies.
- A saved reply can come from before the proxy was set. Send `"ignore_cache": true` for a fresh one.

**For admins.** Set a proxy on the dashboard:

1. Proxies page: add a proxy with its name and address, `user:pass@host:port`.
2. Workers page: click Set proxy on a worker, pick the proxy, and click Apply.

- Running jobs get up to 5 minutes to finish; then the worker's provider containers restart. New jobs wait.
- An offline worker gets its proxy when it connects.
- HTTP proxies only; they carry http and https pages.
- `crawl4ai` asks the proxy for an IP address, not a hostname; check that your proxy accepts this.

The state next to the proxy shows how it goes:

| State | Meaning |
|---|---|
| `pending` | Waits for the worker to connect |
| `applying` | The server sends it to the worker now |
| `applied` | The worker uses it |
| `failed` | The worker did not take it; the dashboard shows the reason. The worker still takes jobs, maybe without the proxy |

The same over HTTP, with a dashboard session:

| Route | What it does |
|---|---|
| `POST /admin/proxies` | Add a proxy |
| `GET /admin/proxies` | List proxies; passwords stay hidden |
| `PATCH /admin/proxies/{proxy_id}` | Change a proxy; its workers get the change |
| `DELETE /admin/proxies/{proxy_id}` | Delete a proxy; its workers stop using it |
| `PATCH /admin/workers/{worker_id}` | Set `proxy_id` on a worker; null removes it |

## Scrape

`POST /scrape`: `url`, `providers`, plus the page fields. `data` is 1 [Page](#page).

| Field | Type | Default | Meaning |
|---|---|---|---|
| `url` | string, http or https, up to 2000 | required | The page. |
| `providers` | string or null | `null` | The providers that may run it, best first, separated by commas. See [Routing](#routing). |
| `provider_fallback` | bool | `false` | `true`: when your list is used up, try every other provider too, paid ones included. |
| `ignore_cache` | bool | `false` | `true`: get a fresh result, not a saved one. See [Cache](#cache). |
| `proxy` | string or object | none | Load the page through this proxy. See [Proxies](#proxies). |
| `proxy_id` | string | none | The same with a proxy saved on the dashboard. See [Proxies](#proxies). |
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
- `crawl4ai` cannot return a very large result, over 64 MB by default; the next provider in your list then runs the request.
- Some fields work only on some providers; see [Options that skip a provider](#options-that-skip-a-provider).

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
  "served_by": "cloud_api",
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

The outer fields are the same for every request; see [Reply shape](#reply-shape). This request returns:

| Field | Values and meaning |
|---|---|
| `data` | A [Page](#page); a format not in `formats` is `null`. |

## Map

`POST /map` lists a site's URLs without scraping them.

| Field | Type | Default | Meaning |
|---|---|---|---|
| `url` | string | required | The site. |
| `providers` | string or null | `null` | The providers that may run it, best first, separated by commas. See [Routing](#routing). |
| `provider_fallback` | bool | `false` | `true`: when your list is used up, try every other provider too, paid ones included. |
| `ignore_cache` | bool | `false` | `true`: get a fresh result, not a saved one. See [Cache](#cache). |
| `proxy` | string or object | none | Load the page through this proxy. See [Proxies](#proxies). |
| `proxy_id` | string | none | The same with a proxy saved on the dashboard. See [Proxies](#proxies). |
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

The outer fields are the same for every request; see [Reply shape](#reply-shape). This request returns:

| Field | Values and meaning |
|---|---|
| `data.links` | List of [MapLink](#maplink); most relevant first with `search`. |

## Search

`POST /search` searches the web.

| Field | Type | Default | Meaning |
|---|---|---|---|
| `query` | string, 1 to 500 | required | What to search for. |
| `providers` | string or null | `null` | The providers that may run it, best first, separated by commas. See [Routing](#routing). |
| `provider_fallback` | bool | `false` | `true`: when your list is used up, try every other provider too, paid ones included. |
| `ignore_cache` | bool | `false` | `true`: get a fresh result, not a saved one. See [Cache](#cache). |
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

The outer fields are the same for every request; see [Reply shape](#reply-shape). This request returns:

| Field | Values and meaning |
|---|---|
| `data.web` | List of [WebResult](#webresult); null unless `sources` has `web`. |
| `data.news` | List of [NewsResult](#newsresult); null unless `sources` has `news`. |
| `data.images` | List of [ImageResult](#imageresult); null unless `sources` has `images`. |
| `data.warning` | A note from the search, such as fewer results than asked; else null. |

- A search without `formats` costs fewer credits on `firecrawl_cloud`.
- News results from `tavily_cloud` and `tinyfish_cloud` have no `image_url`.

## Crawl

`POST /crawl` starts a crawl and returns at once.

| Field | Type | Default | Meaning |
|---|---|---|---|
| `url` | string | required | Where the crawl starts. |
| `providers` | string or null | `null` | The providers that may run it, best first, separated by commas. See [Routing](#routing). |
| `provider_fallback` | bool | `false` | `true`: when your list is used up, try every other provider too, paid ones included. |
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

The outer fields are the same for every request; see [Reply shape](#reply-shape). This request returns:

| Field | Values and meaning |
|---|---|
| `data.job_id` | string (uuid): poll `GET /crawl/{job_id}` with it. |
| `data.status` | Always `scraping`. |

- Poll `GET /crawl/{job_id}` every few seconds:

```json
{
  "success": true,
  "provider": "firecrawl_cloud",
  "served_by": "cloud_api",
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

The outer fields are the same for every request; see [Reply shape](#reply-shape). This request returns:

| Field | Values and meaning |
|---|---|
| `data.status` | [CrawlState](#crawlstate): `scraping`, `completed`, `failed`, or `cancelled`. |
| `data.total` | Pages found so far; null when unknown. |
| `data.completed` | Pages read so far; null when unknown. |
| `data.credits_used` | Firecrawl credits spent so far; null when unknown. |
| `data.expires_at` | When Firecrawl deletes the results; null when unknown. |
| `data.next_skip` | More pages wait: send it as `?skip=`; null once every page is in. |
| `data.pages` | List of [Page](#page): this part of the results. |

- Each reply holds up to about 10 MB of pages.
- `DELETE /crawl/{job_id}` cancels it; pages read before stay readable.
  - The reply has `data.job_id`, and `data.status` is `cancelled`.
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

- Some `metadata` fields are always null on some providers; see [Differences in the reply](#differences-in-the-reply).
- When a provider leaves out a format you asked for, that counts as a failure and the next provider runs the request.

### PageMetadata

| Field | Type | Meaning |
|---|---|---|
| `title` | string or null | The page title. |
| `description` | string or null | The meta description. |
| `language` | string or null | Such as `en`. |
| `source_url` | string or null | The URL requested. |
| `url` | string or null | The URL after redirects. |
| `status_code` | int or null | The page's own status. On `firecrawl`, `crawl4ai`, and `firecrawl_cloud`, a 404 page is still a successful scrape. |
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
| `tavily_cloud` | The Tavily API with a pool key; scrape, map, and search; spends credits. |
| `exa_cloud` | The Exa API with a pool key; scrape and search; spends dollars. |
| `tinyfish_cloud` | The TinyFish API with a pool key; scrape and search; spends dollars past its free allowance. |

### ServedBy

| Value | Meaning | With `provider` |
|---|---|---|
| `worker` | A connected worker ran it. | `firecrawl`, `crawl4ai` |
| `self_hosted` | The self-hosted Firecrawl at `SELF_HOSTED_FIRECRAWL_URL` ran it. | `firecrawl` |
| `cloud_api` | The provider's cloud API ran it, with a pool key. | the `_cloud` providers |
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

- `quality` gives a JPEG. Without it, `crawl4ai` gives a PNG.
- `crawl4ai` keeps a PNG for a page over 65535 pixels tall, the most a JPEG holds.
- The browser window is 1920x1080; without `full_page` the screenshot shows that window.
- `crawl4ai` waits 5000 ms after the page loads before the screenshot, so hero media and animations finish; `wait_for_ms` sets another wait.
- `crawl4ai` removes cookie consent windows before the screenshot.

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
| `running` | A provider runs it now. |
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
| `replied` | The provider replied; the reply can still be an error. |
| `out_of_credits` | No credits left: the key rests and the next key runs. |
| `rate_limited` | Too many requests: the key sleeps and the next key runs. |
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

A failed request looks like this:

```json
{
  "success": false,
  "call_id": 42,
  "error": {"code": "pool_out_of_credits", "message": "All 2 firecrawl_cloud keys are out of credits or at their limit"}
}
```

| Field | Type | Meaning |
|---|---|---|
| `success` | bool | Always `false`. |
| `call_id` | int or null | The number of the call on the dashboard; null when it was not logged, such as with a bad client key or when no provider could start. |
| `error.code` | [ErrorCode](#errorcode) | 1 of the codes below; use it in your code. |
| `error.message` | string | An explanation for people; the text can change. |

### ErrorCode

| Status | `error.code` | What it means | What to do |
|---|---|---|---|
| 400 | `provider_rejected` | The provider says the request is wrong, such as a bad value. | Fix the request. |
| 400 | `provider_unsupported` | No provider in your list can do this request. | List another provider, or leave out the option. |
| 400 | `proxy_not_found` | No saved proxy has this `proxy_id`. | Copy the id from the Proxies page. |
| 401 | `invalid_key` | The client key is missing, wrong, disabled, or deleted. | Check the key. |
| 402 | `pool_out_of_credits` | No API key has credits left under its limit: at the last provider tried, or at every provider in your list. | List another provider, or ask an admin to add credits. |
| 404 | `job_not_found` | Your client key has no crawl with this id. | Check the id and the key. |
| 429 | `pool_rate_limited` | Every API key of the provider is over its rate limit. | Retry after the seconds in `Retry-After`. |
| 502 | `provider_unreachable` | The server could not connect to the provider. | Retry later. |
| 502 | `provider_failed` | The provider tried and failed, such as on a page it cannot read. | Retry, or list another provider. |
| 502 | `job_key_gone` | The API key that started the crawl no longer exists. | Start the crawl again. |
| 503 | `no_provider_available` | Your providers can do this request, but none is ready now. | Retry later, or list another provider. |
| 503 | `no_pool_key` | An admin disabled or deleted the provider's last API key while your request ran. | List another provider, or ask an admin to add a key. |
| 503 | `job_cancelled` | An admin cancelled the request while it waited for a worker. | Send it again. |
| 504 | `provider_timeout` | The provider took too long: longer than `timeout_ms`, or than its own limit. | Retry with a longer `timeout_ms`. |

When several providers failed, the error is from the last one tried.

A request with a wrong or unknown field gets `422`, with 1 `detail` entry per problem:

```json
{
  "detail": [
    {"type": "value_error", "loc": ["body", "providers"], "msg": "Value error, providers: unknown auto; use firecrawl, crawl4ai, firecrawl_cloud, tavily_cloud, exa_cloud, tinyfish_cloud"}
  ]
}
```

### Timeouts and retries

| Provider | Longest wait per try without `timeout_ms` |
|---|---|
| `firecrawl`, `crawl4ai`, `firecrawl_cloud` | 315 seconds; `FIRECRAWL_DEFAULT_TIMEOUT_SECONDS` changes it |
| `tavily_cloud`, `exa_cloud` | About 10 seconds to read a page, their own default; 165 seconds for the rest |
| `tinyfish_cloud` | 165 seconds |

- `timeout_ms` applies to each try. The server can try several workers, your Firecrawl server, and every provider in your list, so a request can take several times as long.
- Set the timeout of your HTTP client longer than all tries together.
- `tavily_cloud` stops a scrape after 60 seconds, even with a longer `timeout_ms`. Its map runs at least 10 seconds, even with a shorter one.
- Wait a little longer before each retry. Do not retry `400`, `401`, or `422`: the same request fails again.

### Admin and login errors

These carry a `detail` text, such as `{"detail": "Not signed in"}`:

| Status | Meaning |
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
| Access keys | `POST`, `GET /admin/api-keys`; `GET /admin/api-keys/{key_id}/key`; `PATCH`, `DELETE /admin/api-keys/{key_id}` |
| Providers | `GET /admin/providers` |
| Provider keys | `GET /admin/key-providers`; `POST`, `GET /admin/provider-keys`; `POST /admin/provider-keys/check-credits`; `GET .../{key_id}/key`; `PATCH`, `DELETE .../{key_id}` |
| Calls | `GET /admin/calls`, `GET /admin/calls/{call_id}`, `GET /admin/stats`, `GET /admin/call-counts` |
| Cache | `GET`, `PATCH`, `DELETE /admin/cache`; `GET /admin/cache/entries`; `GET`, `DELETE /admin/cache/entries/{entry_id}` |
| Workers | `GET /admin/workers`, `PATCH /admin/workers/{worker_id}`, `GET /admin/worker-jobs` |
| Proxies | `POST`, `GET /admin/proxies`; `PATCH`, `DELETE /admin/proxies/{proxy_id}` |
| Worker jobs | `POST /admin/worker-jobs/{id}/cancel`, `/send-to-worker`, `/send-to-cloud` |

- `GET /admin/calls` filters: `status` ([CallStatus](#callstatus), repeatable), `operation` ([Operation](#operation)), `provider` ([Provider](#provider)), `served_by` ([ServedBy](#servedby) or `none`), `client`, `worker`, `q`, `since`, `until`, `active`.
- `PATCH /admin/cache` takes `ttl_seconds`; `null` goes back to `CACHE_TTL_SECONDS`.
- `DELETE /admin/cache` filters: `operation`, `provider`, `q` (URL or query text), `expired`; none deletes every entry.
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
| `FIRECRAWL_DEFAULT_TIMEOUT_SECONDS` | `315` | Wait for Firecrawl and Crawl4AI when the body sets no `timeout_ms`. |
| `FIRECRAWL_TIMEOUT_MARGIN_SECONDS` | `15` | Extra wait past `timeout_ms`. |
| `WORKER_MAX_FAILURES` | `3` | Failed jobs in a row before a worker cooldown. |
| `WORKER_COOLDOWN_SECONDS` | `60` | Cooldown length. |
| `WORKER_HEARTBEAT_SECONDS` | `15` | Seconds between worker health checks; `0` turns them off. |
| `WORKER_MAX_MESSAGE_MB` | `64` | Largest message a worker may send, in MB; a larger job result fails the job. |
| `CACHE_TTL_SECONDS` | `86400` | Seconds a cached reply stays fresh, until the Settings page sets a TTL; `0` turns the cache off. |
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
- Requests that run on a `_cloud` provider cost credits or dollars.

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
    timeout=1000,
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

- `timeout=1000` leaves room for 3 tries of 315 seconds; see [Timeouts and retries](#timeouts-and-retries).

## How these docs stay current

- [api-reference.md](api-reference.md), [openapi.json](openapi.json), and the Postman collection come from the code:
  - route docstrings, `tags`, and `responses` in `routes/`;
  - field docstrings in `schemas/`;
  - enum docstrings in `core/enums.py` and `core/errors.py`.
- After changing a route, a field, or an enum: `python main.py --api-docs`.
- `tests/test_api_docs.py` fails while the generated files differ from the code.
- This guide is hand-written: update it when behavior changes.
