"""Our API fields to Exa's bodies, and Exa's replies back to ours."""

from datetime import UTC, datetime, timedelta

from core.enums import Operation
from providers.http import CLOUD_TIMEOUT_MARGIN_SECONDS, cloud_timeout_seconds
from providers.pages import page, page_problem, search_data, search_problem

# Page formats an Exa result fills
EXA_FORMATS = ("markdown", "links")
# Most results 1 Exa search returns
MAX_RESULTS = 100
# Most links Exa returns per page
MAX_LINKS = 1000
# Longest live page read Exa accepts, in ms
MAX_LIVECRAWL_MS = 90_000
# Characters of page text a search result's description holds
SNIPPET_CHARACTERS = 500
# Exa's status tags of a page that took too long
TIMEOUT_TAGS = ("CRAWL_TIMEOUT", "CRAWL_LIVECRAWL_TIMEOUT")
# Our search time ranges as days
TIME_RANGE_DAYS = {"hour": 1 / 24, "day": 1, "week": 7, "month": 30, "year": 365}


def unsupported_reason(operation: Operation, fields: dict) -> str | None:
    """Why Exa cannot run this operation with these fields; None when it can."""
    reason = page_problem("exa_cloud", fields, EXA_FORMATS)
    if reason or operation == Operation.SCRAPE:
        return reason
    return search_problem("exa_cloud", fields, MAX_RESULTS)


def scrape_body(fields: dict) -> dict:
    """Our scrape fields as Exa's /contents body; pages are read live.

    `http_timeout` rides along in every body; the client takes it out."""
    timeout_ms = fields.get("timeout_ms")
    body = {
        "urls": [fields["url"]],
        **_contents(fields),
        "maxAgeHours": 0,
        "http_timeout": cloud_timeout_seconds(timeout_ms, CLOUD_TIMEOUT_MARGIN_SECONDS),
    }
    if timeout_ms:
        body["livecrawlTimeout"] = min(timeout_ms, MAX_LIVECRAWL_MS)
    return body


def search_body(fields: dict) -> dict:
    """Our search fields as Exa's /search body."""
    contents = {"highlights": {"maxCharacters": SNIPPET_CHARACTERS}}
    if fields.get("formats"):
        contents.update(_contents(fields))
    body = {
        "query": fields["query"],
        "numResults": fields["limit"],
        "contents": contents,
        "http_timeout": cloud_timeout_seconds(fields.get("timeout_ms")),
    }
    if fields["sources"] == ["news"]:
        body["category"] = "news"
    if fields.get("country"):
        body["userLocation"] = fields["country"]
    if fields.get("include_domains"):
        body["includeDomains"] = fields["include_domains"]
    if fields.get("exclude_domains"):
        body["excludeDomains"] = fields["exclude_domains"]
    if fields.get("time_range"):
        start = datetime.now(UTC) - timedelta(
            days=TIME_RANGE_DAYS[fields["time_range"]]
        )
        body["startPublishedDate"] = start.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return body


def read_scrape(reply: dict, fields: dict) -> dict | None:
    """Our page from a /contents reply; None when Exa could not read the URL."""
    results = reply.get("results")
    return _page(results[0], fields, fields["url"]) if results else None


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
                "text": " ".join(item.get("highlights") or []) or None,
                "date": item.get("publishedDate"),
                "image_url": item.get("image"),
                "page": _page(item, fields, item.get("url"))
                if fields.get("formats")
                else None,
            }
            for item in results
        ],
    )


def timed_out(reply: dict) -> bool:
    """True when Exa gave up on the page for its timeout."""
    tags = [(s.get("error") or {}).get("tag") for s in reply.get("statuses") or []]
    return any(tag in TIMEOUT_TAGS for tag in tags)


def _contents(fields: dict) -> dict:
    """What Exa returns per page: its text, and its links when asked."""
    contents: dict = {
        "text": {
            "linkStyle": "full",
            "verbosity": "compact" if fields["only_main_content"] else "full",
        }
    }
    if "links" in fields["formats"]:
        contents["extras"] = {"links": MAX_LINKS}
    return contents


def _page(item: dict, fields: dict, source_url: str | None) -> dict | None:
    return page(
        fields,
        {
            "markdown": item.get("text"),
            "links": (item.get("extras") or {}).get("links"),
        },
        source_url,
        item.get("url"),
        title=item.get("title"),
    )
