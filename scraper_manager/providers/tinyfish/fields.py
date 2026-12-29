"""Our API fields to TinyFish's requests, and TinyFish's replies back to ours."""

from core.enums import Operation
from providers.http import CLOUD_TIMEOUT_MARGIN_SECONDS, cloud_timeout_seconds
from providers.pages import page, page_problem, search_data, search_problem

# Page formats a TinyFetch result fills
TINYFISH_FORMATS = ("markdown", "html", "links")
# Results of 1 TinySearch page
MAX_RESULTS = 10
# Most CSS selectors TinyFetch takes per list
MAX_SELECTORS = 20
# Longest per page timeout TinyFetch accepts, in ms
MAX_PAGE_TIMEOUT_MS = 110_000
# Longest domain list TinySearch takes, in characters
MAX_DOMAIN_CHARACTERS = 1000
# Our search time ranges as minutes
TIME_RANGE_MINUTES = {
    "hour": 60,
    "day": 1_440,
    "week": 10_080,
    "month": 43_200,
    "year": 525_600,
}


def unsupported_reason(operation: Operation, fields: dict) -> str | None:
    """Why TinyFish cannot run this operation with these fields; None when it can."""
    formats = fields.get("formats") or []
    if operation == Operation.SEARCH:
        if formats:
            return "tinyfish_cloud does not scrape search results"
        domains = fields.get("include_domains") or fields.get("exclude_domains") or []
        if len(",".join(domains)) > MAX_DOMAIN_CHARACTERS:
            return f"tinyfish_cloud takes {MAX_DOMAIN_CHARACTERS} characters of domains"
        return search_problem("tinyfish_cloud", fields, MAX_RESULTS)
    if "markdown" in formats and "html" in formats:
        return "tinyfish_cloud returns markdown or html, not both"
    if not fields.get("only_main_content", True):
        return "tinyfish_cloud returns the main content only"
    for name in ("include_tags", "exclude_tags"):
        if len(fields.get(name) or []) > MAX_SELECTORS:
            return f"tinyfish_cloud takes at most {MAX_SELECTORS} {name}"
    return page_problem("tinyfish_cloud", fields, TINYFISH_FORMATS, tags=True)


def scrape_body(fields: dict) -> dict:
    """Our scrape fields as the TinyFetch body; pages are read live.

    `http_timeout` rides along in every body; the client takes it out."""
    timeout_ms = fields.get("timeout_ms")
    body = {
        "urls": [fields["url"]],
        "format": "html" if "html" in fields["formats"] else "markdown",
        "links": "links" in fields["formats"],
        "ttl": 0,
        "http_timeout": cloud_timeout_seconds(timeout_ms, CLOUD_TIMEOUT_MARGIN_SECONDS),
    }
    if timeout_ms:
        body["per_url_timeout_ms"] = min(timeout_ms, MAX_PAGE_TIMEOUT_MS)
    if fields.get("include_tags"):
        body["include_selectors"] = fields["include_tags"]
    if fields.get("exclude_tags"):
        body["exclude_selectors"] = fields["exclude_tags"]
    return body


def search_body(fields: dict) -> dict:
    """Our search fields as TinySearch's query parameters."""
    params = {
        "query": fields["query"],
        "domain_type": "news" if fields["sources"] == ["news"] else "web",
        "http_timeout": cloud_timeout_seconds(fields.get("timeout_ms")),
    }
    if fields.get("country"):
        params["location"] = fields["country"]
    if fields.get("time_range"):
        params["recency_minutes"] = TIME_RANGE_MINUTES[fields["time_range"]]
    for name in ("include_domains", "exclude_domains"):
        if fields.get(name):
            params[name] = ",".join(fields[name])
    return params


def read_scrape(reply: dict, fields: dict) -> dict | None:
    """Our page from a TinyFetch reply; None when it could not read the URL."""
    results = reply.get("results")
    if not results:
        return None
    item = results[0]
    text = item.get("text")
    return page(
        fields,
        {"markdown": text, "html": text, "links": item.get("links")},
        fields["url"],
        item.get("final_url"),
        title=item.get("title"),
        description=item.get("description"),
        language=item.get("language"),
    )


def read_search(reply: dict, fields: dict) -> dict | None:
    """Our search data from a TinySearch reply; None when it has no results."""
    results = reply.get("results")
    if not isinstance(results, list):
        return None
    return search_data(
        fields,
        [
            {
                "url": item.get("url"),
                "title": item.get("title"),
                "text": item.get("snippet"),
                "date": item.get("date"),
            }
            for item in results
        ],
    )


def timed_out(reply: dict) -> bool:
    """True when TinyFetch gave up on the page for its timeout."""
    return any(e.get("error") == "timeout" for e in reply.get("errors") or [])
