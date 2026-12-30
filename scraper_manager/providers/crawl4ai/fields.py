"""Our fields to Crawl4AI's: scrape to a /crawl body, map to a DomainMapper job.

A Crawl4AI scrape result goes back to our page here."""

from urllib.parse import urlsplit

# Formats a Crawl4AI result fills
CRAWL4AI_FORMATS = ("markdown", "html", "raw_html", "links", "screenshot")
# Tags only_main_content drops: headers, navigation, footers, sidebars
MAIN_CONTENT_EXCLUDED_TAGS = ["header", "nav", "footer", "aside"]
# First base64 characters of every PNG
PNG_BASE64_PREFIX = "iVBORw0KGgo"
# First base64 characters of every JPEG
JPEG_BASE64_PREFIX = "/9j/"
# Browser window: Firecrawl's desktop size, so pages and screenshots get the desktop layout
VIEWPORT = {"viewport_width": 1920, "viewport_height": 1080}
# Seconds a screenshot waits after load without `wait_for_ms`; hero media and intro animations end by then
SCREENSHOT_WAIT_SECONDS = 5
# DomainMapper sources of each `sitemap` value
MAP_SOURCES = {
    "include": "sitemap+homepage+probe",
    "skip": "homepage+probe",
    "only": "sitemap",
}
# Longest 1 DomainMapper source may take, in seconds
MAP_SOURCE_TIMEOUT_SECONDS = 30


def unsupported_reason(fields: dict) -> str | None:
    """Why Crawl4AI cannot run these scrape fields; None when it can."""
    formats = [f for f in fields["formats"] if f not in CRAWL4AI_FORMATS]
    if formats:
        return f"crawl4ai does not run format {', '.join(formats)}"
    if fields.get("headers"):
        # The Crawl4AI server refuses headers from a request
        return "crawl4ai does not take headers"
    return None


def map_unsupported_reason(fields: dict) -> str | None:
    """Why Crawl4AI cannot map this URL; None when it can."""
    if urlsplit(fields["url"]).port not in (None, 80, 443):
        # DomainMapper takes a host name alone
        return "crawl4ai does not map a URL with a port"
    return None


def map_body(fields: dict) -> dict:
    """Our map fields as the job of the worker's DomainMapper script."""
    source = MAP_SOURCES[fields["sitemap"]]
    if fields["include_subdomains"]:
        # Certificate logs and common names find the subdomains
        source += "+crt"
    config: dict = {
        "source": source,
        "include_subdomains": fields["include_subdomains"],
        "source_timeout": MAP_SOURCE_TIMEOUT_SECONDS,
        "force": True,
        # A search ranks by title, so it reads every page; else only returned URLs
        "extract_head": bool(fields.get("search")),
    }
    if fields.get("search"):
        config["query"] = fields["search"]
    body = {
        "url": fields["url"],
        "mapper_config": config,
        "limit": fields["limit"],
        "ignore_query_parameters": fields["ignore_query_parameters"],
    }
    if fields.get("timeout_ms"):
        seconds = fields["timeout_ms"] / 1000
        body["timeout_seconds"] = seconds
        # A slow source ends before the whole map does
        config["source_timeout"] = min(MAP_SOURCE_TIMEOUT_SECONDS, seconds / 3)
    return body


def scrape_body(fields: dict) -> dict:
    """Our scrape fields as the Crawl4AI POST /crawl body.

    `screenshot_quality` rides along for the worker, which makes the JPEG."""
    screenshot = fields.get("screenshot_options") or {}
    params: dict = {"cache_mode": "bypass"}
    if "screenshot" in fields["formats"]:
        params["screenshot"] = True
        # Removes cookie consent windows, which cover the page
        params["remove_consent_popups"] = True
        if screenshot.get("full_page"):
            # Scrolls the page, then captures its full height
            params["scan_full_page"] = True
    if fields.get("include_tags"):
        params["css_selector"] = ", ".join(fields["include_tags"])
    if fields.get("exclude_tags"):
        params["excluded_selector"] = ", ".join(fields["exclude_tags"])
    if fields["only_main_content"]:
        params["excluded_tags"] = MAIN_CONTENT_EXCLUDED_TAGS
    wait_ms = fields.get("wait_for_ms")
    if wait_ms is None and "screenshot" in fields["formats"]:
        params["delay_before_return_html"] = SCREENSHOT_WAIT_SECONDS
    elif wait_ms:
        params["delay_before_return_html"] = wait_ms / 1000
    if fields.get("timeout_ms"):
        params["page_timeout"] = fields["timeout_ms"]
    body = {
        "urls": [fields["url"]],
        "browser_config": {"type": "BrowserConfig", "params": VIEWPORT},
        "crawler_config": {"type": "CrawlerRunConfig", "params": params},
    }
    if screenshot.get("quality") is not None:
        body["screenshot_quality"] = screenshot["quality"]
    return body


def read_scrape(result: dict, fields: dict) -> dict | None:
    """Our page from 1 Crawl4AI result; None when a requested format is missing."""
    formats = fields["formats"]
    quality = (fields.get("screenshot_options") or {}).get("quality")
    content = {
        "markdown": _markdown(result.get("markdown")),
        "html": result.get("cleaned_html"),
        "raw_html": result.get("html"),
        "links": _links(result.get("links")),
        "screenshot": _screenshot(result.get("screenshot"), quality is not None),
    }
    if any(content[name] is None for name in formats):
        return None
    metadata = result.get("metadata") or {}
    headers = result.get("response_headers") or {}
    return {
        # Firecrawl leaves formats it was not asked for out; so does this
        **{name: content[name] if name in formats else None for name in content},
        "json": None,
        "warning": None,
        "metadata": {
            "title": metadata.get("title"),
            "description": metadata.get("description"),
            "language": None,
            "source_url": result.get("url"),
            "url": result.get("redirected_url") or result.get("url"),
            "status_code": result.get("status_code"),
            "content_type": headers.get("content-type"),
        },
    }


def _markdown(value) -> str | None:
    """Crawl4AI sends markdown as an object; raw_markdown is the full page."""
    if isinstance(value, dict):
        return value.get("raw_markdown")
    return value if isinstance(value, str) else None


def _links(value) -> list[str] | None:
    """Internal then external hrefs, repeats dropped, as Firecrawl's URL list."""
    if not isinstance(value, dict):
        return None
    hrefs = []
    for group in ("internal", "external"):
        for link in value.get(group) or []:
            href = link.get("href") if isinstance(link, dict) else None
            if href and href not in hrefs:
                hrefs.append(href)
    return hrefs


def _screenshot(value, jpeg_asked: bool) -> str | None:
    """A base64 image as a data URL; None when the capture failed."""
    if not isinstance(value, str):
        return None
    if value.startswith(PNG_BASE64_PREFIX):
        return f"data:image/png;base64,{value}"
    # Without a quality, a JPEG is Crawl4AI's drawing of a capture error
    if jpeg_asked and value.startswith(JPEG_BASE64_PREFIX):
        return f"data:image/jpeg;base64,{value}"
    return None
