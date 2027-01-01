"""Our API fields to Firecrawl's v2 bodies, and Firecrawl's replies back to ours."""

from urllib.parse import parse_qs, urlparse

# Our format names and Firecrawl's; json becomes an object with its schema and prompt
FORMAT_NAMES = {
    "markdown": "markdown",
    "html": "html",
    "raw_html": "rawHtml",
    "links": "links",
    "screenshot": "screenshot",
    "json": "json",
}
# Our page options and the Firecrawl scrape options they fill
PAGE_OPTION_NAMES = {
    "wait_for_ms": "waitFor",
    "timeout_ms": "timeout",
    "include_tags": "includeTags",
    "exclude_tags": "excludeTags",
    "headers": "headers",
}
# Our map fields and Firecrawl's
MAP_FIELD_NAMES = {
    "search": "search",
    "limit": "limit",
    "include_subdomains": "includeSubdomains",
    "ignore_query_parameters": "ignoreQueryParameters",
    "sitemap": "sitemap",
    "timeout_ms": "timeout",
}
# Our search fields and Firecrawl's
SEARCH_FIELD_NAMES = {
    "limit": "limit",
    "country": "country",
    "location": "location",
    "include_domains": "includeDomains",
    "exclude_domains": "excludeDomains",
    "timeout_ms": "timeout",
}
# Our search time ranges as Firecrawl's tbs values
TIME_RANGES = {
    "hour": "qdr:h",
    "day": "qdr:d",
    "week": "qdr:w",
    "month": "qdr:m",
    "year": "qdr:y",
}
# Our crawl fields and Firecrawl's
CRAWL_FIELD_NAMES = {
    "limit": "limit",
    "include_paths": "includePaths",
    "exclude_paths": "excludePaths",
    "max_discovery_depth": "maxDiscoveryDepth",
    "sitemap": "sitemap",
    "crawl_entire_domain": "crawlEntireDomain",
    "allow_subdomains": "allowSubdomains",
    "allow_external_links": "allowExternalLinks",
    "ignore_query_parameters": "ignoreQueryParameters",
}


# Every body builder takes `cloud`: True for the Firecrawl API, False for a
# self-hosted Firecrawl or a worker. Only the Firecrawl API stores results, and
# only it knows the fields that turn its cache off: a self-hosted Firecrawl
# answers 400 "Unrecognized key in body" to them.


def scrape_body(fields: dict, cloud: bool = False) -> dict:
    """Our scrape fields as Firecrawl's /scrape body."""
    return {"url": fields["url"], **scrape_options(fields, cloud)}


def map_body(fields: dict, cloud: bool = False) -> dict:
    """Our map fields as Firecrawl's /map body."""
    body = {"url": fields["url"], **_renamed(fields, MAP_FIELD_NAMES)}
    if cloud:
        # The Firecrawl API keeps sitemaps up to 7 days; only our cache reuses results
        body["ignoreCache"] = True
    return body


def search_body(fields: dict, cloud: bool = False) -> dict:
    """Our search fields as Firecrawl's /search body."""
    body = {
        "query": fields["query"],
        "sources": [{"type": s} for s in fields["sources"]],
    }
    body.update(_renamed(fields, SEARCH_FIELD_NAMES))
    if fields.get("time_range"):
        body["tbs"] = TIME_RANGES[fields["time_range"]]
    if fields.get("formats"):
        # Only the formats: timeout_ms applies to the search itself
        body["scrapeOptions"] = scrape_options(
            {
                "formats": fields["formats"],
                "only_main_content": fields["only_main_content"],
                "screenshot_options": fields.get("screenshot_options"),
            },
            cloud,
        )
    return body


def crawl_body(fields: dict, cloud: bool = False) -> dict:
    """Our crawl fields as Firecrawl's /crawl body."""
    return {
        "url": fields["url"],
        **_renamed(fields, CRAWL_FIELD_NAMES),
        "scrapeOptions": scrape_options(fields, cloud),
    }


def scrape_options(fields: dict, cloud: bool = False) -> dict:
    """Our page fields as Firecrawl scrape options: formats and page options."""
    formats = []
    for name in fields["formats"]:
        if name == "screenshot":
            formats.append(_screenshot_format(fields.get("screenshot_options") or {}))
            continue
        if name != "json":
            formats.append(FORMAT_NAMES[name])
            continue
        json_format = {"type": "json"}
        if fields.get("json_schema") is not None:
            json_format["schema"] = fields["json_schema"]
        if fields.get("json_prompt"):
            json_format["prompt"] = fields["json_prompt"]
        formats.append(json_format)
    options = {
        "formats": formats,
        "onlyMainContent": fields["only_main_content"],
    }
    if cloud:
        # The Firecrawl API reuses pages up to 2 days old by default; only our cache does
        options["maxAge"] = 0
    options.update(_renamed(fields, PAGE_OPTION_NAMES))
    return options


def _screenshot_format(options: dict) -> str | dict:
    """Firecrawl's screenshot format; an object when an option is set."""
    screenshot: dict = {"type": "screenshot"}
    if options.get("full_page"):
        screenshot["fullPage"] = True
    if options.get("quality") is not None:
        # Firecrawl outputs JPEG with a quality
        screenshot["quality"] = options["quality"]
    return screenshot if len(screenshot) > 1 else "screenshot"


def read_scrape(reply: dict) -> dict | None:
    """Our scrape data from Firecrawl's /scrape reply; None when it has no data."""
    data = reply.get("data")
    return page(data) if isinstance(data, dict) else None


def read_map(reply: dict) -> dict | None:
    """Our map data from Firecrawl's /map reply; None when it has no links."""
    links = reply.get("links")
    if not isinstance(links, list):
        return None
    found = []
    for link in links:
        if isinstance(link, str):
            link = {"url": link}
        if isinstance(link, dict) and isinstance(link.get("url"), str):
            found.append(
                {
                    "url": link["url"],
                    "title": link.get("title"),
                    "description": link.get("description"),
                }
            )
    return {"links": found}


def read_search(reply: dict) -> dict | None:
    """Our search data from Firecrawl's /search reply; None when it has no data."""
    data = reply.get("data")
    if not isinstance(data, dict):
        return None
    return {
        "web": _items(data.get("web"), _web_result),
        "news": _items(data.get("news"), _news_result),
        "images": _items(data.get("images"), _image_result),
        "warning": reply.get("warning"),
    }


def read_crawl_started(reply: dict) -> dict | None:
    """Firecrawl's crawl job id from its /crawl reply; None when it has none."""
    job_id = reply.get("id")
    return {"firecrawl_job_id": job_id} if isinstance(job_id, str) else None


def read_crawl_status(reply: dict) -> dict | None:
    """Our crawl status from Firecrawl's /crawl/{id} reply; None without a status."""
    status = reply.get("status")
    if not isinstance(status, str):
        return None
    pages = reply.get("data") or []
    return {
        "status": status,
        "total": reply.get("total"),
        "completed": reply.get("completed"),
        "credits_used": reply.get("creditsUsed"),
        "expires_at": reply.get("expiresAt"),
        "next_skip": next_skip(reply.get("next")),
        "pages": [page(p) for p in pages if isinstance(p, dict)],
    }


def page(data: dict) -> dict:
    """1 scraped page from Firecrawl, in our field names."""
    metadata = data.get("metadata") or {}
    content = {ours: data.get(theirs) for ours, theirs in FORMAT_NAMES.items()}
    return {
        **content,
        "warning": data.get("warning"),
        "metadata": {
            "title": _first(metadata.get("title")),
            "description": _first(metadata.get("description")),
            "language": _first(metadata.get("language")),
            "source_url": metadata.get("sourceURL"),
            "url": metadata.get("url"),
            "status_code": metadata.get("statusCode"),
            "content_type": metadata.get("contentType"),
        },
    }


def next_skip(next_url: str | None) -> int | None:
    """The skip value in Firecrawl's next URL; None when there is no next part."""
    if not next_url:
        return None
    values = parse_qs(urlparse(next_url).query).get("skip")
    try:
        return int(values[0]) if values else None
    except ValueError:
        return None


def firecrawl_format_key(firecrawl_format: str | dict) -> str:
    """The data key a Firecrawl format fills: a name, or the type of an object."""
    if isinstance(firecrawl_format, dict):
        return firecrawl_format["type"]
    return firecrawl_format


def _web_result(item: dict) -> dict:
    return {
        "url": item.get("url"),
        "title": item.get("title"),
        "description": item.get("description"),
        "page": _scraped(item),
    }


def _news_result(item: dict) -> dict:
    return {
        "url": item.get("url"),
        "title": item.get("title"),
        "snippet": item.get("snippet"),
        "date": item.get("date"),
        "image_url": item.get("imageUrl"),
        "position": item.get("position"),
        "page": _scraped(item),
    }


def _image_result(item: dict) -> dict:
    return {
        "url": item.get("url"),
        "title": item.get("title"),
        "image_url": item.get("imageUrl"),
        "image_width": item.get("imageWidth"),
        "image_height": item.get("imageHeight"),
        "position": item.get("position"),
    }


def _scraped(item: dict) -> dict | None:
    """A search result's scraped page, when the search asked for formats."""
    if not any(item.get(theirs) is not None for theirs in FORMAT_NAMES.values()):
        return None
    return page(item)


def _items(items, read) -> list[dict] | None:
    if not isinstance(items, list):
        return None
    return [read(item) for item in items if isinstance(item, dict)]


def _renamed(fields: dict, names: dict[str, str]) -> dict:
    """Fields that are set, under Firecrawl's names."""
    return {
        theirs: fields[ours]
        for ours, theirs in names.items()
        if fields.get(ours) is not None
    }


def _first(value):
    """Firecrawl metadata can hold a list where 1 value is expected; take the first."""
    if isinstance(value, list):
        return value[0] if value else None
    return value
