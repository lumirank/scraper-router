"""Our API fields to Tavily's bodies, and Tavily's replies back to ours."""

import re
from urllib.parse import urlsplit

from core.enums import Operation
from providers.http import CLOUD_TIMEOUT_MARGIN_SECONDS, cloud_timeout_seconds
from providers.pages import page, page_problem, search_data, search_problem

# Most results 1 Tavily search returns
MAX_RESULTS = 20
# Seconds /extract accepts as its timeout
EXTRACT_TIMEOUT_RANGE = (1, 60)
# Seconds /map accepts as its timeout
MAP_TIMEOUT_RANGE = (10, 150)
# How many links deep a map follows; Tavily's own default is 1
MAP_DEPTH = 3
# Links a map follows per page: at least Tavily's default, at most its limit
MAP_BREADTH_RANGE = (20, 500)


def unsupported_reason(operation: Operation, fields: dict) -> str | None:
    """Why Tavily cannot run this operation with these fields; None when it can."""
    if operation == Operation.MAP:
        if fields.get("search"):
            return "tavily_cloud does not order a map by search"
        if fields.get("sitemap") == "only":
            return "tavily_cloud does not map a sitemap alone"
        return None
    if fields.get("formats") and not fields.get("only_main_content", True):
        return "tavily_cloud returns the main content only"
    reason = page_problem("tavily_cloud", fields, ("markdown",))
    if reason or operation == Operation.SCRAPE:
        return reason
    if fields.get("country"):
        return "tavily_cloud does not take country"
    if fields.get("time_range") == "hour":
        return "tavily_cloud does not run time_range hour"
    return search_problem("tavily_cloud", fields, MAX_RESULTS)


def scrape_body(fields: dict) -> dict:
    """Our scrape fields as Tavily's /extract body.

    `http_timeout` rides along in every body; the client takes it out."""
    return {
        "urls": [fields["url"]],
        "format": "markdown",
        "include_usage": True,
        **_timeouts(fields, EXTRACT_TIMEOUT_RANGE),
    }


def map_body(fields: dict) -> dict:
    """Our map fields as Tavily's /map body."""
    host = re.escape(_site(fields["url"]))
    prefix = r"(.*\.)?" if fields["include_subdomains"] else r"(www\.)?"
    low, high = MAP_BREADTH_RANGE
    return {
        "url": fields["url"],
        "limit": fields["limit"],
        "max_depth": MAP_DEPTH,
        "max_breadth": min(max(fields["limit"], low), high),
        "select_domains": [f"^{prefix}{host}$"],
        "allow_external": False,
        "include_usage": True,
        **_timeouts(fields, MAP_TIMEOUT_RANGE),
    }


def search_body(fields: dict) -> dict:
    """Our search fields as Tavily's /search body."""
    body = {
        "query": fields["query"],
        "topic": "news" if fields["sources"] == ["news"] else "general",
        "max_results": fields["limit"],
        "include_usage": True,
        "http_timeout": cloud_timeout_seconds(fields.get("timeout_ms")),
    }
    if fields.get("time_range"):
        body["time_range"] = fields["time_range"]
        body["filter_by_published_date"] = True
    for name in ("include_domains", "exclude_domains"):
        if fields.get(name):
            body[name] = fields[name]
    if fields.get("formats"):
        body["include_raw_content"] = "markdown"
    return body


def read_scrape(reply: dict, fields: dict) -> dict | None:
    """Our page from an /extract reply; None when Tavily could not read the URL."""
    results = reply.get("results")
    if not results:
        return None
    item = results[0]
    return page(
        fields,
        {"markdown": item.get("raw_content")},
        fields["url"],
        item.get("url"),
        title=item.get("title"),
    )


def read_map(reply: dict, fields: dict) -> dict | None:
    """Our map data from a /map reply; None when it has no results."""
    results = reply.get("results")
    if not isinstance(results, list):
        return None
    seen, links = set(), []
    for url in results:
        if fields["ignore_query_parameters"]:
            url = url.split("?", 1)[0]
        if url not in seen:
            seen.add(url)
            links.append({"url": url, "title": None, "description": None})
    return {"links": links[: fields["limit"]]}


def read_search(reply: dict, fields: dict) -> dict | None:
    """Our search data from a /search reply; None when it has no results."""
    results = reply.get("results")
    if not isinstance(results, list):
        return None
    return search_data(
        fields,
        [
            {
                "url": item.get("url"),
                "title": item.get("title"),
                "text": item.get("content"),
                "date": item.get("published_date"),
                "page": page(
                    fields,
                    {"markdown": item.get("raw_content")},
                    item.get("url"),
                    title=item.get("title"),
                )
                if fields.get("formats")
                else None,
            }
            for item in results
        ],
    )


def _site(url: str) -> str:
    """The URL's host without `www.`."""
    return (urlsplit(url).hostname or "").removeprefix("www.")


def _timeouts(fields: dict, allowed: tuple[int, int]) -> dict:
    """Tavily's timeout inside its allowed range, and our longer HTTP timeout."""
    timeout_ms = fields.get("timeout_ms")
    if not timeout_ms:
        return {"http_timeout": cloud_timeout_seconds(None)}
    low, high = allowed
    seconds = min(max(timeout_ms / 1000, low), high)
    return {"timeout": seconds, "http_timeout": seconds + CLOUD_TIMEOUT_MARGIN_SECONDS}
