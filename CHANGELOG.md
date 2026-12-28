# Changelog

- Each project release has a `## VERSION - DATE` section; its text becomes the GitHub Release notes.

## Unreleased

- Successful scrape, map, and search replies are cached in Postgres for 1 hour by default.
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
