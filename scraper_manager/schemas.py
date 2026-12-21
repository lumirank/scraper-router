import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from db import CALL_URL_MAX_LENGTH, FIRECRAWL_KEY_MAX_LENGTH, KEY_NAME_MAX_LENGTH

# Postgres text rejects NUL characters, so inputs refuse them with a 422
NO_NUL_PATTERN = r"^[^\x00]*$"
NoNulStr = Annotated[str, StringConstraints(pattern=NO_NUL_PATTERN)]
# Key name, spaces trimmed, never blank
KeyName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=KEY_NAME_MAX_LENGTH,
        pattern=NO_NUL_PATTERN,
    ),
]


class DocModel(BaseModel):
    """A model the API shows; the docstring under each field documents it."""

    model_config = ConfigDict(use_attribute_docstrings=True)


class ApiError(DocModel):
    """The reply of a refused request."""

    detail: str
    """What went wrong."""


# Longest json_prompt a request accepts
JSON_PROMPT_MAX_LENGTH = 10_000
# Longest search query Firecrawl accepts
SEARCH_QUERY_MAX_LENGTH = 500
# Pages a crawl visits when the request sets no limit
CRAWL_DEFAULT_LIMIT = 100
# An http or https URL without spaces
WebUrl = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        max_length=CALL_URL_MAX_LENGTH,
        pattern=r"^https?://[^\s\x00]+$",
    ),
]
PageFormat = Literal["markdown", "html", "raw_html", "links", "screenshot", "json"]
SearchSource = Literal["web", "news", "images"]
Sitemap = Literal["include", "skip", "only"]
CrawlSitemap = Literal["include", "skip"]
ServedBy = Literal["self_hosted", "firecrawl_api"]
# Scraper a request runs on; only firecrawl runs map, search, and crawl
Provider = Literal["firecrawl", "crawl4ai"]
# Scrapes and maps also run on workers
WorkerServedBy = Literal["worker", "self_hosted", "firecrawl_api"]


class ProviderField(DocModel):
    """A request that names its scraper."""

    provider: Provider = Field(default="firecrawl", examples=["firecrawl"])
    """The scraper to run on: `firecrawl` or `crawl4ai`."""


class UrlField(ProviderField):
    """A request for 1 site or page."""

    url: WebUrl = Field(examples=["https://example.com"])
    """The page or site, http or https."""


class PageOptions(DocModel):
    """What to read from each page and how; unknown fields get 422."""

    model_config = ConfigDict(extra="forbid")

    formats: list[PageFormat] = Field(
        default=["markdown"], min_length=1, examples=[["markdown"]]
    )
    """What to return per page. `json` needs `json_schema` or `json_prompt`."""
    json_schema: dict[str, Any] | None = None
    """JSON Schema the `json` result follows."""
    json_prompt: (
        Annotated[
            str,
            StringConstraints(
                max_length=JSON_PROMPT_MAX_LENGTH, pattern=NO_NUL_PATTERN
            ),
        ]
        | None
    ) = None
    """What to extract into the `json` result."""
    only_main_content: bool = True
    """Drop headers, navigation, and footers."""
    include_tags: list[NoNulStr] | None = None
    """Keep only these HTML tags, classes, or ids."""
    exclude_tags: list[NoNulStr] | None = None
    """Remove these HTML tags, classes, or ids."""
    wait_for_ms: int | None = Field(default=None, ge=0, le=60_000)
    """Wait this long after a page loads, before reading it."""
    timeout_ms: int | None = Field(default=None, ge=1_000, le=300_000)
    """Give up on a page after this long."""
    headers: dict[NoNulStr, NoNulStr] | None = None
    """HTTP headers sent to each page, such as a cookie or user agent."""

    @model_validator(mode="after")
    def _json_fields_match_format(self):
        wants_json = "json" in self.formats
        has_json_fields = self.json_schema is not None or bool(self.json_prompt)
        if wants_json and not has_json_fields:
            raise ValueError("format json needs json_schema or json_prompt")
        if has_json_fields and not wants_json:
            raise ValueError("json_schema and json_prompt need format json")
        return self


class ScrapeRequest(PageOptions, UrlField):
    """A page to scrape and what to return.

    `crawl4ai` runs on workers only; it takes every field except `headers` and
    format `json`."""


class MapRequest(UrlField):
    """A site whose URLs to list; unknown fields get 422."""

    model_config = ConfigDict(extra="forbid")

    search: NoNulStr | None = None
    """Order the URLs by relevance to this text."""
    limit: int | None = Field(default=None, ge=1, le=100_000)
    """Most URLs to return; Firecrawl's default is 5000."""
    include_subdomains: bool = True
    """Include URLs on subdomains of the site."""
    ignore_query_parameters: bool = True
    """Treat URLs that differ only by query string as 1."""
    sitemap: Sitemap = "include"
    """`include` the sitemap, `skip` it, or use `only` the sitemap."""
    timeout_ms: int | None = Field(default=None, ge=1_000, le=300_000)
    """Give up after this long."""


class SearchRequest(ProviderField):
    """A web search, with optional scraping of each result; unknown fields get 422."""

    model_config = ConfigDict(extra="forbid")

    query: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=SEARCH_QUERY_MAX_LENGTH,
            pattern=NO_NUL_PATTERN,
        ),
    ] = Field(examples=["firecrawl self hosting"])
    """What to search for."""
    limit: int = Field(default=10, ge=1, le=100)
    """Most results per source."""
    sources: list[SearchSource] = Field(default=["web"], min_length=1)
    """Which results: `web`, `news`, `images`."""
    time_range: Literal["hour", "day", "week", "month", "year"] | None = None
    """Only results from the past hour, day, week, month, or year."""
    country: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")] | None = None
    """2 letter country code for the results, such as `US`."""
    location: NoNulStr | None = None
    """Place for the results, such as `San Francisco,California,United States`."""
    include_domains: list[NoNulStr] | None = None
    """Only results from these domains."""
    exclude_domains: list[NoNulStr] | None = None
    """No results from these domains."""
    formats: (
        list[Literal["markdown", "html", "raw_html", "links", "screenshot"]] | None
    ) = None
    """Scrape each web and news result into these formats; null scrapes nothing."""
    only_main_content: bool = True
    """With `formats`, drop headers, navigation, and footers."""
    timeout_ms: int | None = Field(default=None, ge=1_000, le=300_000)
    """Give up after this long."""

    @model_validator(mode="after")
    def _one_domain_filter(self):
        if self.include_domains and self.exclude_domains:
            raise ValueError("use include_domains or exclude_domains, not both")
        return self


class CrawlRequest(PageOptions, UrlField):
    """A site to crawl and what to read from each page."""

    limit: int = Field(default=CRAWL_DEFAULT_LIMIT, ge=1, le=10_000)
    """Most pages to crawl."""
    include_paths: list[NoNulStr] | None = None
    """Only URL paths matching these regular expressions."""
    exclude_paths: list[NoNulStr] | None = None
    """Skip URL paths matching these regular expressions."""
    max_discovery_depth: int | None = Field(default=None, ge=0)
    """How many links deep to follow; the start page and sitemap pages are 0."""
    sitemap: CrawlSitemap = "include"
    """`include` the sitemap pages as start points, or `skip` the sitemap."""
    crawl_entire_domain: bool = False
    """Follow links outside the start URL's path, on the same domain."""
    allow_subdomains: bool = False
    """Follow links to subdomains."""
    allow_external_links: bool = False
    """Follow links to other domains."""
    ignore_query_parameters: bool = False
    """Treat URLs that differ only by query string as 1."""


class PageMetadata(DocModel):
    """Facts about a scraped page."""

    title: str | None
    """The page title."""
    description: str | None
    """The page's meta description."""
    language: str | None
    """The page language, such as `en`."""
    source_url: str | None
    """The URL requested."""
    url: str | None
    """The URL after redirects."""
    status_code: int | None
    """The HTTP status the page answered with; a 404 page still scrapes."""
    content_type: str | None
    """The page's content type."""


class Page(DocModel):
    """1 scraped page; a format not requested is null."""

    markdown: str | None
    """The page as Markdown."""
    html: str | None
    """Cleaned HTML."""
    raw_html: str | None
    """HTML as the page served it."""
    links: list[Any] | None
    """Links found on the page."""
    screenshot: str | None
    """URL of a screenshot of the page."""
    json_result: Any = Field(alias="json")
    """The extracted JSON, shaped by `json_schema` or `json_prompt`."""
    warning: str | None
    """A note from the scraper, such as a partial result."""
    metadata: PageMetadata
    """Facts about the page."""


class MapLink(DocModel):
    """1 URL found on the site."""

    url: str
    """The URL."""
    title: str | None
    """The page title, when known."""
    description: str | None
    """The page description, when known."""


class MapData(DocModel):
    """The URLs found."""

    links: list[MapLink]
    """Every URL found, most relevant first with `search`."""


class WebResult(DocModel):
    """1 web search result."""

    url: str | None
    """The result URL."""
    title: str | None
    """The result title."""
    description: str | None
    """The result snippet."""
    page: Page | None
    """The scraped page; null without `formats`."""


class NewsResult(DocModel):
    """1 news search result."""

    url: str | None
    """The article URL."""
    title: str | None
    """The headline."""
    snippet: str | None
    """The result snippet."""
    date: str | None
    """When the article ran, as the search engine shows it."""
    image_url: str | None
    """The article image."""
    position: int | None
    """Rank in the results, from 1."""
    page: Page | None
    """The scraped article; null without `formats`."""


class ImageResult(DocModel):
    """1 image search result."""

    url: str | None
    """The page the image is on."""
    title: str | None
    """The image title."""
    image_url: str | None
    """The image itself."""
    image_width: int | None
    """Width in pixels."""
    image_height: int | None
    """Height in pixels."""
    position: int | None
    """Rank in the results, from 1."""


class SearchData(DocModel):
    """Search results per source; a source not requested is null."""

    web: list[WebResult] | None
    """Web results."""
    news: list[NewsResult] | None
    """News results."""
    images: list[ImageResult] | None
    """Image results."""
    warning: str | None
    """A note from the search, such as fewer results than asked."""


class CrawlJob(DocModel):
    """A crawl job and its status."""

    job_id: uuid.UUID
    """Poll `GET /crawl/{job_id}` with it."""
    status: str
    """`scraping` at the start; `cancelled` after a cancel."""


class CrawlStatus(DocModel):
    """A crawl's progress and the pages read so far."""

    job_id: uuid.UUID
    """The crawl's id."""
    status: str
    """`scraping`, `completed`, `failed`, or `cancelled`."""
    total: int | None
    """Pages found so far."""
    completed: int | None
    """Pages read so far."""
    credits_used: int | None
    """Firecrawl credits spent so far."""
    expires_at: str | None
    """When Firecrawl deletes the results."""
    next_skip: int | None
    """More pages wait: send it as `skip`. Null once every page is in."""
    pages: list[Page]
    """The pages in this part of the results."""


class ScrapeResult(DocModel):
    """A finished scrape."""

    success: bool = True
    """Always true."""
    call_id: int | None
    """The call log id; null when the log write failed."""
    provider: Provider
    """The scraper that ran it: `firecrawl` or `crawl4ai`."""
    served_by: WorkerServedBy
    """`worker`, `self_hosted`, or `firecrawl_api`; `crawl4ai` is always `worker`."""
    data: Page
    """The scraped page."""


class MapResult(DocModel):
    """A finished map."""

    success: bool = True
    """Always true."""
    call_id: int | None
    """The call log id; null when the log write failed."""
    provider: Provider
    """Always `firecrawl`."""
    served_by: WorkerServedBy
    """`worker`, `self_hosted`, or `firecrawl_api`."""
    data: MapData
    """The URLs found."""


class SearchResult(DocModel):
    """A finished search."""

    success: bool = True
    """Always true."""
    call_id: int | None
    """The call log id; null when the log write failed."""
    provider: Provider
    """Always `firecrawl`."""
    served_by: ServedBy
    """`self_hosted` or `firecrawl_api`."""
    data: SearchData
    """The results."""


class CrawlStarted(DocModel):
    """A crawl that started; poll its job id."""

    success: bool = True
    """Always true."""
    call_id: int | None
    """The call log id; null when the log write failed."""
    provider: Provider
    """Always `firecrawl`."""
    served_by: ServedBy
    """`self_hosted` or `firecrawl_api`; every poll goes to the same one."""
    data: CrawlJob
    """The job to poll."""


class CrawlStatusResult(DocModel):
    """A crawl's status."""

    success: bool = True
    """Always true."""
    served_by: ServedBy
    """`self_hosted` or `firecrawl_api`, whichever runs the crawl."""
    data: CrawlStatus
    """Progress and pages."""


class CrawlCancelled(DocModel):
    """A cancelled crawl."""

    success: bool = True
    """Always true."""
    served_by: ServedBy
    """`self_hosted` or `firecrawl_api`, whichever ran the crawl."""
    data: CrawlJob
    """The job, with status `cancelled`."""


class ErrorDetail(DocModel):
    """What went wrong."""

    code: str
    """A stable error code, such as `no_pool_key`; branch on this."""
    message: str
    """Readable detail; it can change."""


class ErrorReply(DocModel):
    """A failed request."""

    success: bool = False
    """Always false."""
    call_id: int | None
    """The call log id; null for a bad client key, a crawl poll, or a failed log write."""
    error: ErrorDetail
    """What went wrong."""


class ValidationIssue(DocModel):
    """1 problem with the request."""

    loc: list[str | int]
    """Where it is: `body`, `query`, or `path`, then the field."""
    msg: str
    """What is wrong."""
    type: str
    """Pydantic's error type, such as `missing` or `string_too_short`."""


class ValidationErrorOut(DocModel):
    """The reply of a request whose fields fail validation."""

    detail: list[ValidationIssue]
    """Every problem found."""


class Health(DocModel):
    """Server and database state."""

    status: str
    """`ok`, or `error` when Postgres does not answer."""
    database: str
    """`ok` or `unreachable`."""


class LoginRequest(DocModel):
    """A dashboard user's credentials."""

    username: NoNulStr = Field(examples=["admin"])
    """The username from `python main.py --create-user`."""
    password: NoNulStr = Field(examples=["<password>"])
    """The user's password."""


class UserOut(DocModel):
    """The signed in dashboard user."""

    username: str
    """The user's name."""


class ClientOut(DocModel):
    """The access key behind the request."""

    name: str
    """The key's name."""
    kind: str
    """`client`."""


class ApiKeyCreate(DocModel):
    """A new access key; the server picks the key itself."""

    name: KeyName = Field(examples=["scraping worker access key"])
    """Any name, 1 to 100 characters, to tell keys apart."""
    kind: Literal["client", "worker"] = Field(examples=["client"])
    """`client` sends scrapes; `worker` is a self-hosted scraper worker."""


class ApiKeyUpdate(DocModel):
    """A change to an access key."""

    enabled: bool = Field(examples=[False])
    """False refuses the key with 401 until it is enabled again."""


class ApiKeyOut(DocModel):
    """An access key without the full key."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    """The key's id."""
    name: str
    """The key's name."""
    kind: str
    """`client` or `worker`."""
    key_prefix: str
    """The first 10 characters of the key."""
    has_key: bool
    """False for keys made before full keys were stored; only the prefix shows."""
    enabled: bool
    """False when the key is refused."""
    created_at: datetime
    """When the key was made."""
    last_used_at: datetime | None
    """When a request last sent the key; null before the first."""


class ApiKeyCreated(ApiKeyOut):
    """A new access key with the full key."""

    key: str
    """The full key: `sc_` (client) or `sf_` (worker) plus 43 random url-safe characters."""


class FullKey(DocModel):
    """A full key."""

    key: str
    """The whole key, as clients send it."""


class FirecrawlKeyCreate(DocModel):
    """A Firecrawl API key for the pool."""

    name: KeyName = Field(examples=["backup"])
    """Any name, 1 to 100 characters, to tell keys apart."""
    api_key: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=FIRECRAWL_KEY_MAX_LENGTH,
            pattern=NO_NUL_PATTERN,
        ),
    ] = Field(examples=["fc-..."])
    """The Firecrawl API key."""


class FirecrawlKeyUpdate(DocModel):
    """A change to a pool key."""

    enabled: bool = Field(examples=[False])
    """False takes the key out of the pool; an env key comes back at the next start."""


class FirecrawlKeyOut(DocModel):
    """A pool key with its stats, without the full key."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    """The key's id."""
    name: str
    """The key's name; env keys show as `env ...<last 4>`."""
    key_hint: str
    """The last 4 characters of the key."""
    enabled: bool
    """False when the pool skips the key."""
    from_env: bool
    """True when `FIRECRAWL_API_KEYS` lists the key."""
    sleep_until: datetime | None
    """Rate limited until this time; null when awake."""
    spent_until: datetime | None
    """Out of credits until this time; the key gets 1 more try after it."""
    calls: int
    """Scrapes the key was taken for."""
    failures: int
    """Replies that counted against the key: 402, 429, 5xx, 401, 403, or no reply."""
    last_error: str | None
    """The latest failure's text."""
    last_used_at: datetime | None
    """When the pool last took the key."""
    credits_remaining: int | None
    """Credits left at the last good check; per Firecrawl team, not per key.
    Null before the first good check."""
    plan_credits: int | None
    """Credits of the plan, without coupon or pay-as-you-go credits."""
    billing_period_end: datetime | None
    """When the billing period ends and the plan credits reset."""
    credits_checked_at: datetime | None
    """When the last credit check ran, good or failed."""
    credits_error: str | None
    """Why the last credit check failed; null when it worked."""
    created_at: datetime
    """When the key was added."""

    @classmethod
    def from_row(cls, row) -> "FirecrawlKeyOut":
        return cls.model_validate(
            {
                **{f: getattr(row, f) for f in cls.model_fields if f != "key_hint"},
                "key_hint": row.api_key[-4:],
            }
        )


class KeyAttemptOut(DocModel):
    """1 pool key a scrape tried."""

    name: str
    """The key's name."""
    key_hint: str
    """The last 4 characters of the key."""
    outcome: str
    """`replied`, `out_of_credits`, `rate_limited`, or `error`."""


class WorkerAttemptOut(DocModel):
    """1 worker a call tried."""

    name: str
    """The worker's name."""
    outcome: Literal["ok", "rejected", "failed", "timeout", "disconnected"]
    """How the try ended."""
    error: str | None
    """Why it failed; null on `ok`."""
    queued_ms: int
    """Wait in the queue before this worker got the call."""
    run_ms: int
    """Time from send to reply, as the server saw it."""
    worker_ms: int | None
    """`duration_ms` the worker reported; null when it sent none."""


# Where a call is: waiting for a worker, running, or ended
CallStatus = Literal["queued", "running", "completed", "failed"]
# Who served an ended call; none: nobody replied
CallServedBy = Literal["worker", "self_hosted", "firecrawl_api", "none"]
CallOperation = Literal["scrape", "search", "map", "crawl"]


class CallOut(DocModel):
    """1 request a client sent, without its payload."""

    id: int
    """The call's id; also the `job_id` its workers get."""
    status: CallStatus
    """`queued`: waits for a free worker. `running`: on a worker, the
    self-hosted Firecrawl, or the key pool. `completed`: replied below 400.
    `failed`: replied 400 or above, or the server stopped first."""
    stage: str | None
    """Where it runs now or ran last: `worker`, `self_hosted`, or `firecrawl_api`."""
    operation: str
    """`scrape`, `search`, `map`, or `crawl`."""
    provider: str
    """The scraper it runs on: `firecrawl` or `crawl4ai`."""
    client: str
    """Name of the client access key that sent it."""
    client_key: str
    """First 10 characters of that key."""
    firecrawl_keys: list[KeyAttemptOut]
    """Every pool key tried, in order."""
    url: str | None
    """The `url` from the request body, or the `query` of a search."""
    firecrawl_key: str | None
    """Name of the last pool key used; null when a worker or self-hosted served it."""
    attempts: int
    """Pool keys tried."""
    served_by: str | None
    """`worker`, `self_hosted`, or `firecrawl_api`; null when none replied."""
    worker: str | None
    """Name of the last worker the call went to; null when no worker was tried."""
    worker_error: str | None
    """Errors of the workers that failed it, in order; null when none failed."""
    worker_attempts: list[WorkerAttemptOut]
    """Every worker tried, in order; empty for calls logged before it was stored."""
    failed_workers: list[str]
    """Names of the workers that failed it, in order."""
    queued_ms: int
    """Total wait in the worker queue so far."""
    retries: int
    """Tries after the first so far: workers, self-hosted, and pool keys."""
    self_hosted_error: str | None
    """Why the self-hosted Firecrawl failed, when the call fell back to the pool."""
    status_code: int | None
    """The status the client got; null until it ends."""
    duration_ms: int | None
    """Time from request to reply; null until it ends."""
    elapsed_seconds: int
    """Seconds since the request came in, up to its end."""
    error: str | None
    """Error text when the status was 400 or above."""
    started_at: datetime
    """When the request came in."""
    finished_at: datetime | None
    """When the reply went out; null until it ends."""
    updated_at: datetime
    """Last write of the row; an unfinished call gets one at least every
    `CALL_UPDATE_SECONDS`."""
    created_at: datetime
    """When the call log row was written."""


class CallPage(DocModel):
    """1 page of the calls that match the filters."""

    total: int
    """Calls that match the filters, on every page."""
    offset: int
    """Matching calls skipped before this page."""
    limit: int
    """Most calls on this page."""
    calls: list[CallOut]
    """This page's calls, last updated first."""


class WorkerOut(DocModel):
    """A self-hosted worker with its job counts."""

    id: uuid.UUID
    """The worker's id."""
    name: str
    """The `worker_id` the worker sends in hello."""
    key: str
    """Name of the worker access key it connects with."""
    status: Literal["ready", "busy", "cooldown", "unhealthy", "disabled", "offline"]
    """`ready`: takes jobs. `busy`: every slot is in use. `cooldown`: sits out
    after too many failed jobs in a row. `unhealthy`: its latest heartbeat got
    no reply or found every provider API down. `disabled`: an admin turned it
    off. `offline`: not connected."""
    enabled: bool
    """False: the server sends it no jobs."""
    online: bool
    """True while its websocket is open."""
    pending: int
    """Jobs it runs now, including timed out ones it has not answered."""
    failures_in_row: int
    """Failed jobs since its last success or cooldown."""
    cooldown_seconds: int
    """Seconds left in its cooldown; 0 when none."""
    providers: list[str]
    """Providers it runs, from its latest hello."""
    providers_down: list[str]
    """Providers whose API its latest heartbeat found down; they get no new jobs."""
    health_error: str | None
    """Why its latest heartbeat failed, or which provider APIs are down; null when
    all is well."""
    checked_at: datetime | None
    """When its latest heartbeat ended; null before the first one."""
    status_report: dict | None
    """Its latest `worker_status_result`: checks, queue, Docker, providers,
    and system state. See docs/websocket_protocol.md."""
    concurrency: int
    """Jobs it runs at once, from the latest hello."""
    jobs_completed: int
    """Jobs it completed."""
    jobs_failed: int
    """Jobs that failed, timed out, or lost the connection."""
    jobs_rejected: int
    """Jobs it refused with `fetch_rejected` or `map_rejected`."""
    last_error: str | None
    """The latest failure's text."""
    connected_at: datetime | None
    """When its latest websocket opened."""
    last_seen_at: datetime | None
    """When it last connected, disconnected, or finished a job."""
    created_at: datetime
    """When it first connected."""


class WorkerUpdate(DocModel):
    """A change to a worker."""

    enabled: bool = Field(examples=[False])
    """False: no new jobs; running jobs finish."""


class WorkerJobSend(DocModel):
    """The worker to run a queued job on."""

    worker_id: uuid.UUID
    """`id` from List workers."""


class WorkerJobOut(DocModel):
    """A request running on a worker or waiting in the queue for one."""

    id: str
    """The job's id; the `job_id` its worker gets."""
    status: Literal["running", "queued"]
    """`running` on a worker, or `queued` until a worker is free."""
    operation: str
    """The operation, such as `scrape`."""
    provider: str
    """The scraper it runs on: `firecrawl` or `crawl4ai`."""
    target: str
    """The URL, or the query of a search."""
    client: str
    """Name of the client key that sent it."""
    worker: str | None
    """The worker running it; null while queued."""
    sent_to: str | None
    """The worker an admin sent it to; null otherwise."""
    failed_workers: int
    """Workers that failed it before; it moves on to the others."""
    failed_worker_names: list[str]
    """Names of those workers, in order."""
    attempt: int
    """Which try this is: 1 for the first worker."""
    age_seconds: int
    """Seconds since the client sent it."""
    queued_seconds: int
    """Seconds it waited in the queue, across every try."""
    started_at: datetime | None
    """When its current worker got it; null while queued."""
    running_seconds: int | None
    """Seconds since its worker got it; null while queued."""


class ServedCounts(DocModel):
    """Passed and failed calls of 1 server."""

    passed: int
    """Calls with a status below 400."""
    failed: int
    """Calls with a status of 400 or above."""


class ServedByStats(DocModel):
    """Calls by who served them."""

    worker: ServedCounts
    """A self-hosted worker served it."""
    self_hosted: ServedCounts
    """The self-hosted Firecrawl URL served it."""
    firecrawl_api: ServedCounts
    """The Firecrawl API key pool served it."""
    none: ServedCounts
    """Nobody gave a reply."""


class StatsBucket(DocModel):
    """Calls that started in 1 time bucket."""

    start: datetime
    """Start of the bucket."""
    passed: int
    """Calls with a status below 400."""
    failed: int
    """Calls with a status of 400 or above."""
    worker: int
    """Calls a worker served."""
    self_hosted: int
    """Calls the self-hosted Firecrawl URL served."""
    firecrawl_api: int
    """Calls the key pool served."""
    none: int
    """Calls nobody served."""
    queued_ms_avg: int
    """Average wait in the worker queue; 0 with no calls."""
    process_ms_avg: int
    """Average run time after the queue: duration minus queue wait."""


class WorkerStats(DocModel):
    """Tries of 1 worker in the window."""

    name: str
    """The worker's name."""
    passed: int
    """Tries that ended `ok`."""
    failed: int
    """Tries that ended any other way."""
    rejected: int = 0
    """Tries it answered with `<type>_rejected`."""
    timeout: int = 0
    """Tries with no reply in time."""
    disconnected: int = 0
    """Tries lost to a closed connection."""


class StatusCounts(DocModel):
    """Calls by status; queued and running are counts right now."""

    queued: int
    """Calls waiting for a free worker now."""
    running: int
    """Calls running now."""
    completed: int
    """Calls that ended below 400."""
    failed: int
    """Calls that ended 400 or above, or that a restart cut off."""
    total: int
    """The 4 counts summed."""


class ClientCallCounts(StatusCounts):
    """Calls of 1 client key."""

    id: uuid.UUID
    """The client key's id."""
    name: str
    """The client key's name."""


class ServerCallCounts(StatusCounts):
    """Calls by the last server they ran on."""

    kind: Literal["worker", "self_hosted", "firecrawl_api", "waiting", "none"]
    """`worker`: 1 worker. `self_hosted`, `firecrawl_api`: that server.
    `waiting`: queued for a worker. `none`: old rows with no stage."""
    id: uuid.UUID | None
    """The worker's id; null outside `worker`."""
    name: str | None
    """The worker's name; null outside `worker`."""


class FirecrawlKeyCallCounts(StatusCounts):
    """Calls that ran on 1 pool key, by the last key each one took."""

    id: uuid.UUID
    """The pool key's id."""
    name: str
    """The pool key's name."""


class CallCountsOut(DocModel):
    """Calls by status, per client key, per server, and per pool key."""

    clients: list[ClientCallCounts]
    """Client keys with calls, by name."""
    servers: list[ServerCallCounts]
    """Workers by name, then self-hosted, the Firecrawl API, waiting, none."""
    firecrawl_keys: list[FirecrawlKeyCallCounts]
    """Pool keys with calls, by name."""


class StatsOut(DocModel):
    """Call counts and times over a window, plus calls in flight."""

    minutes: int
    """Window length."""
    since: datetime
    """Start of the window."""
    bucket_minutes: int
    """Length of each bucket in `series`."""
    running: int
    """Calls in flight now, outside the queue."""
    queued: int
    """Calls waiting for a free worker now."""
    processed: int
    """Calls that finished in the window."""
    passed: int
    """Finished calls with a status below 400."""
    failed: int
    """Finished calls with a status of 400 or above."""
    retries: int
    """Tries after the first, summed over every call."""
    retried_calls: int
    """Calls with at least 1 retry."""
    queued_ms_avg: int
    """Average wait in the worker queue."""
    queued_ms_p95: int
    """95th percentile wait in the worker queue."""
    duration_ms_avg: int
    """Average time from request to reply."""
    duration_ms_p95: int
    """95th percentile time from request to reply."""
    served_by: ServedByStats
    """Calls by who served them."""
    series: list[StatsBucket]
    """Calls per bucket, oldest first."""
    workers: list[WorkerStats]
    """Tries per worker."""
    counts: CallCountsOut
    """Calls by status per client, server, and pool key; completed and failed
    in the window."""


class CallDetail(CallOut):
    """1 request with its request body and reply."""

    request: dict | None
    """The body the client sent; null once retention deleted it."""
    response: Any
    """The body the client got; null while the call runs, once retention deleted
    it, or when it was empty."""
