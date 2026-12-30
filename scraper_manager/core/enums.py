"""Fixed values of the API and the database; each docstring documents every value.

The docstring of each enum becomes its description in the API reference."""

from enum import StrEnum


class Provider(StrEnum):
    """A scraper provider; the request's `providers` list names them.

    - `firecrawl`: self-hosted Firecrawl. Runs on workers that run Firecrawl (scrape, map), then the self-hosted Firecrawl at `SELF_HOSTED_FIRECRAWL_URL`. Never spends Firecrawl credits.
    - `crawl4ai`: Crawl4AI. Runs `scrape` and `map`, on workers that run Crawl4AI.
    - `firecrawl_cloud`: the Firecrawl API, with a pool key. Runs every operation. Spends Firecrawl credits.
    - `tavily_cloud`: the Tavily API, with a pool key. Runs `scrape`, `map`, and `search`. Spends Tavily credits.
    - `exa_cloud`: the Exa API, with a pool key. Runs `scrape` and `search`. Spends US dollars.
    - `tinyfish_cloud`: the TinyFish API, with a pool key. Runs `scrape` and `search`. Spends US dollars past its free allowance."""

    FIRECRAWL = "firecrawl"
    CRAWL4AI = "crawl4ai"
    FIRECRAWL_CLOUD = "firecrawl_cloud"
    TAVILY_CLOUD = "tavily_cloud"
    EXA_CLOUD = "exa_cloud"
    TINYFISH_CLOUD = "tinyfish_cloud"


def parse_providers(text: str) -> list[Provider]:
    """A comma-separated provider list, in order; raises ValueError on a bad list."""
    names = [name.strip() for name in text.split(",")]
    if not names or any(not name for name in names):
        raise ValueError("providers: a comma-separated list of provider names")
    known = [p.value for p in Provider]
    unknown = [name for name in names if name not in known]
    if unknown:
        raise ValueError(
            f"providers: unknown {', '.join(unknown)}; use {', '.join(known)}"
        )
    if len(set(names)) != len(names):
        raise ValueError("providers: each provider at most once")
    return [Provider(name) for name in names]


class Operation(StrEnum):
    """What a request does; each operation has its own route.

    - `scrape`: read 1 page, `POST /scrape`.
    - `search`: search the web, `POST /search`.
    - `map`: list a site's URLs, `POST /map`.
    - `crawl`: start a background crawl, `POST /crawl`."""

    SCRAPE = "scrape"
    SEARCH = "search"
    MAP = "map"
    CRAWL = "crawl"


class ServedBy(StrEnum):
    """Who ran a request and gave the reply.

    - `worker`: a connected worker, on the provider in `provider`. Scrape and map only.
    - `self_hosted`: the self-hosted Firecrawl at `SELF_HOSTED_FIRECRAWL_URL`.
    - `cloud_api`: the cloud API of the provider in `provider`, with a pool key.
    - `cache`: the response cache; `provider` names the provider that ran it first. Scrape, map, and search only."""

    WORKER = "worker"
    SELF_HOSTED = "self_hosted"
    CLOUD_API = "cloud_api"
    CACHE = "cache"


class CacheStatus(StrEnum):
    """What the response cache did for a call.

    - `hit`: the cache gave the reply.
    - `miss`: no fresh entry; a provider ran it.
    - `ignored`: the request set `ignore_cache`; a provider ran it."""

    HIT = "hit"
    MISS = "miss"
    IGNORED = "ignored"


class CallServedBy(StrEnum):
    """A `served_by` filter value.

    - `worker`, `self_hosted`, `cloud_api`, `cache`: as in `ServedBy`.
    - `none`: nobody replied: the call failed before any server answered."""

    WORKER = "worker"
    SELF_HOSTED = "self_hosted"
    CLOUD_API = "cloud_api"
    CACHE = "cache"
    NONE = "none"


class CallStatus(StrEnum):
    """Where a call is.

    - `queued`: waits for a free worker.
    - `running`: runs on a worker, the self-hosted Firecrawl, or the key pool.
    - `completed`: ended with a status below 400.
    - `failed`: ended with a status of 400 or above, or the server stopped first."""

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class PageFormat(StrEnum):
    """What to return per page.

    - `markdown`: the page as Markdown.
    - `html`: cleaned HTML.
    - `raw_html`: HTML as the page served it.
    - `links`: the links found on the page.
    - `screenshot`: a screenshot: a URL on Firecrawl, a `data:image/` URL on Crawl4AI.
    - `json`: structured data from `json_schema` or `json_prompt`; Firecrawl only."""

    MARKDOWN = "markdown"
    HTML = "html"
    RAW_HTML = "raw_html"
    LINKS = "links"
    SCREENSHOT = "screenshot"
    JSON = "json"


class SearchFormat(StrEnum):
    """What to scrape from each web and news search result; `PageFormat` without `json`.

    - `markdown`, `html`, `raw_html`, `links`, `screenshot`: as in `PageFormat`."""

    MARKDOWN = "markdown"
    HTML = "html"
    RAW_HTML = "raw_html"
    LINKS = "links"
    SCREENSHOT = "screenshot"


class SearchSource(StrEnum):
    """Which search results to return.

    - `web`: web pages.
    - `news`: news articles.
    - `images`: images."""

    WEB = "web"
    NEWS = "news"
    IMAGES = "images"


class TimeRange(StrEnum):
    """Only search results from the past `hour`, `day`, `week`, `month`, or `year`."""

    HOUR = "hour"
    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    YEAR = "year"


class MapSitemap(StrEnum):
    """How a map uses the site's sitemap.

    - `include`: the sitemap and the links found on pages.
    - `skip`: only the links found on pages.
    - `only`: only the sitemap."""

    INCLUDE = "include"
    SKIP = "skip"
    ONLY = "only"


class CrawlSitemap(StrEnum):
    """How a crawl uses the site's sitemap.

    - `include`: sitemap pages are start points too.
    - `skip`: follow links from the start URL only."""

    INCLUDE = "include"
    SKIP = "skip"


class CrawlState(StrEnum):
    """A crawl's state.

    - `scraping`: the crawl runs.
    - `completed`: every page is in.
    - `failed`: the crawl stopped on an error.
    - `cancelled`: a client cancelled it."""

    SCRAPING = "scraping"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ApiKeyKind(StrEnum):
    """Who uses an access key.

    - `client`: sends requests to the scraper routes; starts with `sc_`.
    - `worker`: a self-hosted worker on `/ws/worker`; starts with `sf_`."""

    CLIENT = "client"
    WORKER = "worker"


class CreditUnit(StrEnum):
    """What a cloud provider counts a key's spending in.

    - `credits`: the provider's own credits.
    - `usd`: US dollars."""

    CREDITS = "credits"
    USD = "usd"


class LimitPeriod(StrEnum):
    """When the spending under a key's credit limit starts again from 0.

    - `monthly`: on the first of each month, 00:00 UTC.
    - `total`: never."""

    MONTHLY = "monthly"
    TOTAL = "total"


class KeyOutcome(StrEnum):
    """How a pool key try ended.

    - `replied`: the provider replied; the reply can still be an error.
    - `out_of_credits`: the provider reports no credits left; the key rests and the next key runs.
    - `rate_limited`: the provider answered 429; the key sleeps and the next key runs.
    - `error`: no reply: a connect error or timeout."""

    REPLIED = "replied"
    OUT_OF_CREDITS = "out_of_credits"
    RATE_LIMITED = "rate_limited"
    ERROR = "error"


class WorkerOutcome(StrEnum):
    """How a worker try ended.

    - `ok`: the worker returned the data.
    - `rejected`: the worker refused the job: queue full, duplicate, or a provider it does not run.
    - `failed`: the worker ran the job and it failed, or its reply missed a requested format.
    - `timeout`: no reply in time.
    - `disconnected`: the websocket closed before the reply."""

    OK = "ok"
    REJECTED = "rejected"
    FAILED = "failed"
    TIMEOUT = "timeout"
    DISCONNECTED = "disconnected"


class WorkerStatus(StrEnum):
    """A worker's live state.

    - `ready`: takes jobs.
    - `busy`: every slot is in use.
    - `cooldown`: sits out after too many failed jobs in a row.
    - `unhealthy`: its latest heartbeat got no reply or found every provider API down.
    - `disabled`: an admin turned it off.
    - `offline`: not connected."""

    READY = "ready"
    BUSY = "busy"
    COOLDOWN = "cooldown"
    UNHEALTHY = "unhealthy"
    DISABLED = "disabled"
    OFFLINE = "offline"


class ProxyState(StrEnum):
    """Where a worker's proxy change is.

    - `pending`: waits for the worker to connect, or to finish its jobs.
    - `applying`: the server sends it to the worker now.
    - `applied`: the worker's providers use it.
    - `failed`: the worker refused it or its containers did not start."""

    PENDING = "pending"
    APPLYING = "applying"
    APPLIED = "applied"
    FAILED = "failed"


def values(enum: type[StrEnum]) -> tuple[str, ...]:
    """The enum's values, for database check constraints."""
    return tuple(member.value for member in enum)
