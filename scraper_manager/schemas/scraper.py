"""Scraper route requests and replies: scrape, map, search, crawl."""

import uuid
from typing import Annotated, Any

from pydantic import ConfigDict, Field, StringConstraints, model_validator

from core.enums import (
    CrawlSitemap,
    CrawlState,
    MapSitemap,
    PageFormat,
    Provider,
    RoutingKey,
    SearchFormat,
    SearchSource,
    ServedBy,
    TimeRange,
)
from schemas.common import NO_NUL_PATTERN, DocModel, NoNulStr, WebUrl

# Longest json_prompt a request accepts
JSON_PROMPT_MAX_LENGTH = 10_000
# Longest search query Firecrawl accepts
SEARCH_QUERY_MAX_LENGTH = 500
# Pages a crawl visits when the request sets no limit
CRAWL_DEFAULT_LIMIT = 100


class ProviderField(DocModel):
    """A request that names its routing key."""

    provider: RoutingKey | None = Field(default=None, examples=["firecrawl"])
    """Which provider runs the request; every value is in `RoutingKey`.
    Omitted or null: the first available provider in `PROVIDER_ORDER`.
    `firecrawl` or `crawl4ai`: that provider first, then the next available one.
    `firecrawl:strict` or `crawl4ai:strict`: that provider only, else an error."""


class UrlField(ProviderField):
    """A request for 1 site or page."""

    url: WebUrl = Field(examples=["https://example.com"])
    """The page or site, http or https."""


class PageOptions(DocModel):
    """What to read from each page and how; unknown fields get 422."""

    model_config = ConfigDict(extra="forbid")

    formats: list[PageFormat] = Field(
        default=[PageFormat.MARKDOWN], min_length=1, examples=[["markdown"]]
    )
    """What to return per page; every value is in `PageFormat`. `json` needs
    `json_schema` or `json_prompt`, and runs on Firecrawl only."""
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
    """HTTP headers sent to each page, such as a cookie or user agent; Firecrawl only."""

    @model_validator(mode="after")
    def _json_fields_match_format(self):
        wants_json = PageFormat.JSON in self.formats
        has_json_fields = self.json_schema is not None or bool(self.json_prompt)
        if wants_json and not has_json_fields:
            raise ValueError("format json needs json_schema or json_prompt")
        if has_json_fields and not wants_json:
            raise ValueError("json_schema and json_prompt need format json")
        return self


class ScrapeRequest(PageOptions, UrlField):
    """A page to scrape and what to return.

    `firecrawl` takes every field. `crawl4ai` takes every field except `headers`
    and format `json`; with either, routing skips it."""


class MapRequest(UrlField):
    """A site whose URLs to list; unknown fields get 422. Firecrawl only."""

    model_config = ConfigDict(extra="forbid")

    search: NoNulStr | None = None
    """Order the URLs by relevance to this text."""
    limit: int | None = Field(default=None, ge=1, le=100_000)
    """Most URLs to return; Firecrawl's default is 5000."""
    include_subdomains: bool = True
    """Include URLs on subdomains of the site."""
    ignore_query_parameters: bool = True
    """Treat URLs that differ only by query string as 1."""
    sitemap: MapSitemap = MapSitemap.INCLUDE
    """How to use the sitemap; every value is in `MapSitemap`."""
    timeout_ms: int | None = Field(default=None, ge=1_000, le=300_000)
    """Give up after this long."""


class SearchRequest(ProviderField):
    """A web search, with optional scraping of each result; unknown fields get 422.
    Firecrawl only."""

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
    sources: list[SearchSource] = Field(default=[SearchSource.WEB], min_length=1)
    """Which results; every value is in `SearchSource`."""
    time_range: TimeRange | None = None
    """Only results from this past period; every value is in `TimeRange`."""
    country: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")] | None = None
    """2 letter country code for the results, such as `US`."""
    location: NoNulStr | None = None
    """Place for the results, such as `San Francisco,California,United States`."""
    include_domains: list[NoNulStr] | None = None
    """Only results from these domains."""
    exclude_domains: list[NoNulStr] | None = None
    """No results from these domains; not with `include_domains`."""
    formats: list[SearchFormat] | None = None
    """Scrape each web and news result into these formats; every value is in
    `SearchFormat`. Null scrapes nothing."""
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
    """A site to crawl and what to read from each page. Firecrawl only."""

    limit: int = Field(default=CRAWL_DEFAULT_LIMIT, ge=1, le=10_000)
    """Most pages to crawl."""
    include_paths: list[NoNulStr] | None = None
    """Only URL paths matching these regular expressions."""
    exclude_paths: list[NoNulStr] | None = None
    """Skip URL paths matching these regular expressions."""
    max_discovery_depth: int | None = Field(default=None, ge=0)
    """How many links deep to follow; the start page and sitemap pages are 0."""
    sitemap: CrawlSitemap = CrawlSitemap.INCLUDE
    """How to use the sitemap; every value is in `CrawlSitemap`."""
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
    """The page language, such as `en`; always null on Crawl4AI."""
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
    """The page as Markdown; null unless `formats` has `markdown`."""
    html: str | None
    """Cleaned HTML; null unless `formats` has `html`."""
    raw_html: str | None
    """HTML as the page served it; null unless `formats` has `raw_html`."""
    links: list[Any] | None
    """Links found on the page; null unless `formats` has `links`."""
    screenshot: str | None
    """A screenshot: a URL on Firecrawl, a `data:image/png;base64,` URL on Crawl4AI;
    null unless `formats` has `screenshot`."""
    json_result: Any = Field(alias="json")
    """The extracted JSON, shaped by `json_schema` or `json_prompt`; null unless
    `formats` has `json`. Firecrawl only."""
    warning: str | None
    """A note from the scraper, such as a partial result; null when all went well."""
    metadata: PageMetadata
    """Facts about the page; always present."""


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
    """A crawl job and its state."""

    job_id: uuid.UUID
    """Poll `GET /crawl/{job_id}` with it."""
    status: CrawlState
    """`scraping` from a crawl start; `cancelled` from a cancel."""


class CrawlStatus(DocModel):
    """A crawl's progress and the pages read so far."""

    job_id: uuid.UUID
    """The crawl's id."""
    status: CrawlState
    """The crawl's state; every value is in `CrawlState`."""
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
    """`firecrawl`: Firecrawl ran it. `crawl4ai`: a Crawl4AI worker ran it. Can differ
    from a non-strict routing key."""
    served_by: ServedBy
    """`worker`: a connected worker ran it; always the case for `crawl4ai`.
    `self_hosted`: the self-hosted Firecrawl. `firecrawl_api`: the Firecrawl API,
    with a pool key."""
    data: Page
    """The scraped page."""


class MapResult(DocModel):
    """A finished map."""

    success: bool = True
    """Always true."""
    call_id: int | None
    """The call log id; null when the log write failed."""
    provider: Provider
    """Always `firecrawl`: only Firecrawl runs this route."""
    served_by: ServedBy
    """`worker`: a connected worker ran it. `self_hosted`: the self-hosted Firecrawl.
    `firecrawl_api`: the Firecrawl API, with a pool key."""
    data: MapData
    """The URLs found."""


class SearchResult(DocModel):
    """A finished search."""

    success: bool = True
    """Always true."""
    call_id: int | None
    """The call log id; null when the log write failed."""
    provider: Provider
    """Always `firecrawl`: only Firecrawl runs this route."""
    served_by: ServedBy
    """`self_hosted`: the self-hosted Firecrawl. `firecrawl_api`: the Firecrawl API,
    with a pool key. Never `worker`."""
    data: SearchData
    """The results."""


class CrawlStarted(DocModel):
    """A crawl that started; poll its job id."""

    success: bool = True
    """Always true."""
    call_id: int | None
    """The call log id; null when the log write failed."""
    provider: Provider
    """Always `firecrawl`: only Firecrawl runs this route."""
    served_by: ServedBy
    """`self_hosted`: the self-hosted Firecrawl runs the crawl. `firecrawl_api`: the
    Firecrawl API runs it. Every poll and cancel goes to the same one."""
    data: CrawlJob
    """The job to poll."""


class CrawlStatusResult(DocModel):
    """A crawl's status."""

    success: bool = True
    """Always true."""
    provider: Provider
    """Always `firecrawl`: only Firecrawl runs this route."""
    served_by: ServedBy
    """`self_hosted` or `firecrawl_api`, whichever runs the crawl."""
    data: CrawlStatus
    """Progress and pages."""


class CrawlCancelled(DocModel):
    """A cancelled crawl."""

    success: bool = True
    """Always true."""
    provider: Provider
    """Always `firecrawl`: only Firecrawl runs this route."""
    served_by: ServedBy
    """`self_hosted` or `firecrawl_api`, whichever ran the crawl."""
    data: CrawlJob
    """The job, with status `cancelled`."""
