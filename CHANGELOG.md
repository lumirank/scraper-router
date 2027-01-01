# Changelog

- Each project release has a `## VERSION - DATE` section; its text becomes the GitHub Release notes.

## Unreleased

- Fix: a self-hosted Firecrawl and Firecrawl workers run scrape and map again.
  - Since 0.5.0 their bodies held `maxAge` and `ignoreCache`; they answered `400 Unrecognized key in body`, and each call went to the Firecrawl API.
  - Only the Firecrawl API gets these 2 fields now.

## 0.2.0 - 2027-01-01

- Access keys and provider keys can be deleted: the red trash button at the end of its row, or `DELETE /admin/api-keys/{id}` and `DELETE /admin/provider-keys/{id}`.
  - The secret is erased; past calls keep the key's name.
  - A deleted worker key disconnects its workers.
  - A new migration, `f4b9d2c86a13`; the service and the image run it at start.
- Dashboard: the Servers page is now Workers, at `#/workers`; `#/servers` links still open it.
  - Set proxy on a worker card opens its own dialog; Details shows health, containers, and calls.
  - A click on a call of the Calls page opens it in a new tab, at `#/calls/<id>`.
  - Deletes of keys, proxies, and the cache ask first in 1 shared dialog.
  - Tables end with an Actions column that stays in view; times read as "5m ago".
  - Send request and Copy as cURL sit beside the URL; the page scrolls to the reply.
  - Picking a filter runs it at once; on phones the filters open from a button.
  - An offline worker's card shows only what still applies.
- `DELETE /admin/cache` also filters by `provider`; `expired=false` now means only fresh entries.
- Workers can scrape through an outbound proxy, such as a residential one.
  - The new dashboard Proxies page holds them; Set proxy on the Workers page assigns 1 to a worker.
  - `worker-shell set proxy=...` sets one on the machine.
- A scrape or map request can bring its own proxy: `proxy` (`user:pass@host:port`, or `url`, `username`, `password`) or `proxy_id` of a saved one.
  - `crawl4ai` workers use it; `firecrawl` skips the request; `_cloud` providers ignore it.
- The proxy address field takes `user:pass@host:port`.
- Websocket protocol v7: update the server and the workers together; the server refuses older workers.
- 3 new cloud providers, each with its own key pool:
  - `tavily_cloud`: scrape, map, search; spends credits
  - `exa_cloud`: scrape, search; spends dollars
  - `tinyfish_cloud`: scrape, search; spends dollars past its free allowance
  - `DEFAULT_PROVIDERS` leaves them out; `provider_fallback: true` tries them once they have a key.
- Provider keys take a `credit_limit`, in credits or dollars, per month or in total; the pool skips a key at its limit.
  - The dashboard shows Exa credits left from the key's limit and its counted spending.
- The API guide and website docs are rewritten: providers side by side, routing, cache, errors, and timeouts.
- A cloud provider that gives no reply in time gets `504 provider_timeout`; before, `502 provider_unreachable`.
- `402 pool_out_of_credits` also answers later requests while every listed provider is out of credits; before, `503`.
- Breaking: `served_by` `firecrawl_api` is now `cloud_api`, in replies, filters, and stats.
  - The migration renames it in stored calls.
- `crawl4ai` screenshots keep the page layout: the provider compose replaces the Crawl4AI script that resized every image to its file size.
- `crawl4ai` screenshots wait 5 seconds after load without `wait_for_ms`; before, 1.5.
- `crawl4ai` screenshots remove cookie consent windows.
- `credits_remaining` and `plan_credits` of a provider key are decimal numbers.
- Successful scrape, map, and search replies are cached in Postgres for 1 day by default.
  - `CACHE_TTL_SECONDS` sets the default TTL; the new dashboard Settings page overrides it; 0 turns the cache off.
  - `ignore_cache: true` skips the cache and replaces the cached reply.
  - A cached reply has `served_by` `cache` and `cached_at`.
  - The new dashboard Cache page lists entries, shows stats, and invalidates them.
- Firecrawl's own cache is off for every request; pages are read live.
- `POST /map` runs on `crawl4ai` too, through its `DomainMapper`.
  - A map without `providers` tries `crawl4ai` before `firecrawl_cloud`.
- `POST /map` returns 10 URLs by default; set `limit` for more.
- `install.sh` sets up a new worker with both providers by default; a rerun keeps the worker's `PROVIDERS`.
- Websocket protocol 6: update the server and every worker together.

### Packages

| Package | Version | Image |
| ------- | ------- | ----- |
| Server | 0.5.1 | `ghcr.io/lumirank/scraper-manager:0.5.1` |
| Worker | 0.3.1 | `ghcr.io/lumirank/worker-shell:0.3.1` |

- Both use websocket protocol 7.

## 0.1.0 - 2026-12-24

**1 API for all your scraper providers, on your own machines first.**

Scraper Router is an open-source router for scraper providers.
Your apps call 1 API with 1 client key and get 1 reply shape.
The server picks a provider and a machine for each request.

### Highlights

- **1 API**: scrape a page, map a site, search the web, and crawl a site.
- **3 providers**:
  - `firecrawl`: self-hosted [Firecrawl](https://github.com/firecrawl/firecrawl); scrape, map, crawl
  - `crawl4ai`: self-hosted [Crawl4AI](https://github.com/unclecode/crawl4ai); scrape
  - `firecrawl_cloud`: the Firecrawl API; scrape, map, search, crawl
- **Routing you control**: each request lists its providers in order; a failure moves it to the next one.
  - `provider_fallback: true` also tries the providers outside the list.
- **Your machines first**: workers on a VM or a home PC run the self-hosted providers.
- **No inbound ports**: workers connect out to the server, so a machine behind NAT works.
- **Paid API last**: by default, Firecrawl API keys run a request after the self-hosted providers; the key pool tracks credits and handles rate limits.
- **Dashboard**: send test requests, manage keys, and watch live workers, the call log, and metrics.

### Install

```bash
curl -fsSL https://raw.githubusercontent.com/lumirank/scraper-router/main/install.sh | bash
```

- Installs the server or a worker, with Docker or systemd; the same script updates and removes them.

### Packages

| Package | Version | Image |
| ------- | ------- | ----- |
| Server | 0.2.1 | `ghcr.io/lumirank/scraper-manager:0.2.1` |
| Worker | 0.2.0 | `ghcr.io/lumirank/worker-shell:0.2.0` |

- Both use websocket protocol 5.

### Docs

- [Docs site](https://lumirank.github.io/scraper-router/)
- [API guide](https://github.com/lumirank/scraper-router/blob/v0.1.0/scraper_manager/docs/api-guide.md)
- [Architecture](https://github.com/lumirank/scraper-router/blob/v0.1.0/architecture.md)
