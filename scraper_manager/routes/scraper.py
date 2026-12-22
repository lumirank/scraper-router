"""Scraper routes: scrape, map, search, and crawl, with a client key."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query

from controllers import scraper
from core.deps import ClientKeyOrNone, DbSession
from routes.responses import scraper_errors
from schemas import (
    CrawlCancelled,
    CrawlRequest,
    CrawlStarted,
    CrawlStatusResult,
    MapRequest,
    MapResult,
    ScrapeRequest,
    ScrapeResult,
    SearchRequest,
    SearchResult,
)

router = APIRouter()


@router.post(
    "/scrape",
    response_model=ScrapeResult,
    tags=["Scrape"],
    responses=scraper_errors(400, 401, 402, 429, 502, 503, 504),
)
def scrape(body: ScrapeRequest, db: DbSession, api_key: ClientKeyOrNone):
    """Scrape a page.

    `provider` is the routing key; omitted, the first available provider in
    `PROVIDER_ORDER` runs it. `firecrawl`: workers first, then the self-hosted
    Firecrawl unless a format is in `SELF_HOSTED_UNSUPPORTED`, then the Firecrawl
    API, where a pool key out of credits (402) or rate limited (429) moves the call
    to the next key. `crawl4ai`: workers that run Crawl4AI only, with no fallback;
    it takes no `headers` and no format `json`, so routing skips it for those."""
    return scraper.scrape(db, api_key, body)


@router.post(
    "/map",
    response_model=MapResult,
    tags=["Map"],
    responses=scraper_errors(400, 401, 402, 429, 502, 503, 504),
)
def map_site(body: MapRequest, db: DbSession, api_key: ClientKeyOrNone):
    """List a site's URLs.

    Reads the sitemap and links of a site without scraping each page. Only
    `firecrawl` runs it: `crawl4ai` routes to Firecrawl, and `crawl4ai:strict`
    gets 400 `provider_unsupported`. Runs on workers and the self-hosted
    Firecrawl first, with the same fallback as scrape."""
    return scraper.map_site(db, api_key, body)


@router.post(
    "/search",
    response_model=SearchResult,
    tags=["Search"],
    responses=scraper_errors(400, 401, 402, 429, 502, 503, 504),
)
def search(body: SearchRequest, db: DbSession, api_key: ClientKeyOrNone):
    """Search the web.

    Returns web, news, or image results, and with `formats` scrapes each web and
    news result. Only `firecrawl` runs it: `crawl4ai` routes to Firecrawl, and
    `crawl4ai:strict` gets 400 `provider_unsupported`. Runs on the Firecrawl API
    while `search` is in `SELF_HOSTED_UNSUPPORTED`, as it is by default."""
    return scraper.search(db, api_key, body)


@router.post(
    "/crawl",
    response_model=CrawlStarted,
    tags=["Crawl"],
    responses=scraper_errors(400, 401, 402, 429, 502, 503, 504),
)
def crawl(body: CrawlRequest, db: DbSession, api_key: ClientKeyOrNone):
    """Start a crawl.

    Starts a crawl of up to `limit` pages and returns its job id at once. Poll
    `GET /crawl/{job_id}` for progress and pages. Only `firecrawl` runs it:
    `crawl4ai` routes to Firecrawl, and `crawl4ai:strict` gets 400
    `provider_unsupported`. The self-hosted Firecrawl runs it first, with the same
    fallback as scrape; every poll goes to whichever Firecrawl started it."""
    return scraper.crawl(db, api_key, body)


@router.get(
    "/crawl/{job_id}",
    response_model=CrawlStatusResult,
    tags=["Crawl"],
    responses=scraper_errors(401, 402, 404, 429, 502, 504),
)
def crawl_status(
    job_id: uuid.UUID,
    db: DbSession,
    api_key: ClientKeyOrNone,
    skip: Annotated[
        int | None,
        Query(
            ge=0, description="The `next_skip` of the previous poll, for more pages."
        ),
    ] = None,
):
    """Get a crawl's status.

    Progress and the pages read so far, up to about 10 MB per reply. While
    `next_skip` is set, poll again with it as `skip` for the next pages. Each poll
    saves the crawl's last status."""
    return scraper.crawl_status(db, api_key, job_id, skip)


@router.delete(
    "/crawl/{job_id}",
    response_model=CrawlCancelled,
    tags=["Crawl"],
    responses=scraper_errors(401, 404, 429, 502),
)
def cancel_crawl(job_id: uuid.UUID, db: DbSession, api_key: ClientKeyOrNone):
    """Cancel a crawl.

    Stops a running crawl on the Firecrawl that runs it. Pages read before the
    cancel stay readable through the status route."""
    return scraper.cancel_crawl(db, api_key, job_id)
