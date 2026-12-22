"""Fixed values of the API and the database; each docstring documents every value.

The docstring of each enum becomes its description in the API reference."""

from enum import StrEnum


class Provider(StrEnum):
    """A scraper provider.

    - `firecrawl`: Firecrawl. Runs `scrape`, `map`, `search`, and `crawl`, on workers, the self-hosted Firecrawl, or the Firecrawl API key pool.
    - `crawl4ai`: Crawl4AI. Runs `scrape` only, on workers only."""

    FIRECRAWL = "firecrawl"
    CRAWL4AI = "crawl4ai"


# Separator of a strict routing key: <provider>:strict
STRICT_SUFFIX = ":strict"


class RoutingKey(StrEnum):
    """The request's `provider` field: which provider runs the request.

    - omitted or `null`: auto. The first available provider in `PROVIDER_ORDER` runs it.
    - `firecrawl`: prefer Firecrawl. Not available: the next available provider in `PROVIDER_ORDER`.
    - `crawl4ai`: prefer Crawl4AI. Not available: the next available provider in `PROVIDER_ORDER`.
    - `firecrawl:strict`: Firecrawl only. Not available: an error, no other provider.
    - `crawl4ai:strict`: Crawl4AI only. Not available: an error, no other provider.

    Available: the provider runs the operation and every field, and can take the request now.
    The choice happens once, before the request runs. A provider that runs it and fails returns its error."""

    FIRECRAWL = "firecrawl"
    CRAWL4AI = "crawl4ai"
    FIRECRAWL_STRICT = "firecrawl:strict"
    CRAWL4AI_STRICT = "crawl4ai:strict"

    @property
    def provider(self) -> Provider:
        return Provider(self.value.removesuffix(STRICT_SUFFIX))

    @property
    def strict(self) -> bool:
        return self.value.endswith(STRICT_SUFFIX)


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
    - `firecrawl_api`: the Firecrawl API, with a pool key."""

    WORKER = "worker"
    SELF_HOSTED = "self_hosted"
    FIRECRAWL_API = "firecrawl_api"


class CallServedBy(StrEnum):
    """A `served_by` filter value.

    - `worker`, `self_hosted`, `firecrawl_api`: as in `ServedBy`.
    - `none`: nobody replied: the call failed before any server answered."""

    WORKER = "worker"
    SELF_HOSTED = "self_hosted"
    FIRECRAWL_API = "firecrawl_api"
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
    - `screenshot`: a screenshot: a URL on Firecrawl, a `data:image/png;base64,` URL on Crawl4AI.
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


class KeyOutcome(StrEnum):
    """How a pool key try ended.

    - `replied`: Firecrawl replied; the reply can still be an error.
    - `out_of_credits`: Firecrawl answered 402; the key rests and the next key runs.
    - `rate_limited`: Firecrawl answered 429; the key sleeps and the next key runs.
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


def values(enum: type[StrEnum]) -> tuple[str, ...]:
    """The enum's values, for database check constraints."""
    return tuple(member.value for member in enum)
