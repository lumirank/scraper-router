"""How each provider runs each operation: body, reply reader, worker message."""

from collections.abc import Callable
from dataclasses import dataclass

from core.enums import Operation, Provider
from providers.crawl4ai import fields as crawl4ai_fields
from providers.exa import fields as exa_fields
from providers.firecrawl import fields as firecrawl_fields
from providers.firecrawl.client import missing_formats
from providers.tavily import fields as tavily_fields
from providers.tinyfish import fields as tinyfish_fields
from services.worker_hub import (
    crawl4ai_map_message,
    crawl4ai_scrape_message,
    map_message,
    scrape_message,
)


@dataclass(frozen=True)
class ProviderOperation:
    """1 operation on 1 provider."""

    operation: Operation
    provider: Provider
    # Our request fields to the provider body
    build: Callable[[dict], dict]
    # Our data from a self-hosted Firecrawl reply; None when the reply lacks it
    read: Callable[[dict], dict | None] | None = None
    # Builds the worker message from the provider body; None: workers skip it
    worker_message: Callable[[dict], dict] | None = None
    # Our data from a worker result's data, given our fields and the provider body
    read_worker: Callable[[dict, dict, dict], dict | None] | None = None
    # Our data from a cloud API reply, given our fields; None when the reply lacks it
    read_cloud: Callable[[dict, dict], dict | None] | None = None


def _firecrawl_worker_read(wrap: Callable[[dict], dict], read: Callable):
    """A Firecrawl worker result read like a Firecrawl reply."""

    def read_worker(data: dict, fields: dict, body: dict) -> dict | None:
        reply = wrap(data)
        if missing_formats(body, reply):
            return None
        return read(reply)

    return read_worker


def _cloud(provider: Provider, operation: Operation, build: Callable, read: Callable):
    """The OPERATIONS entry of 1 operation on a cloud API."""
    run = ProviderOperation(operation, provider, build, read_cloud=read)
    return (provider, operation), run


def _firecrawl_cloud(operation: Operation, build: Callable, read: Callable):
    """The self-hosted body plus the cache-off fields, on the Firecrawl API."""
    return _cloud(
        Provider.FIRECRAWL_CLOUD,
        operation,
        lambda fields: build(fields, cloud=True),
        lambda reply, fields: read(reply),
    )


OPERATIONS = {
    (Provider.FIRECRAWL, Operation.SCRAPE): ProviderOperation(
        Operation.SCRAPE,
        Provider.FIRECRAWL,
        firecrawl_fields.scrape_body,
        firecrawl_fields.read_scrape,
        scrape_message,
        # A scrape result's data is Firecrawl's `data`
        _firecrawl_worker_read(
            lambda data: {"data": data}, firecrawl_fields.read_scrape
        ),
    ),
    (Provider.FIRECRAWL, Operation.MAP): ProviderOperation(
        Operation.MAP,
        Provider.FIRECRAWL,
        firecrawl_fields.map_body,
        firecrawl_fields.read_map,
        map_message,
        # A map result's data is Firecrawl's reply: {"links": [...]}
        _firecrawl_worker_read(lambda data: data, firecrawl_fields.read_map),
    ),
    (Provider.FIRECRAWL, Operation.SEARCH): ProviderOperation(
        Operation.SEARCH,
        Provider.FIRECRAWL,
        firecrawl_fields.search_body,
        firecrawl_fields.read_search,
    ),
    (Provider.FIRECRAWL, Operation.CRAWL): ProviderOperation(
        Operation.CRAWL,
        Provider.FIRECRAWL,
        firecrawl_fields.crawl_body,
        firecrawl_fields.read_crawl_started,
    ),
    **dict(
        [
            _firecrawl_cloud(
                Operation.SCRAPE,
                firecrawl_fields.scrape_body,
                firecrawl_fields.read_scrape,
            ),
            _firecrawl_cloud(
                Operation.MAP, firecrawl_fields.map_body, firecrawl_fields.read_map
            ),
            _firecrawl_cloud(
                Operation.SEARCH,
                firecrawl_fields.search_body,
                firecrawl_fields.read_search,
            ),
            _firecrawl_cloud(
                Operation.CRAWL,
                firecrawl_fields.crawl_body,
                firecrawl_fields.read_crawl_started,
            ),
            _cloud(
                Provider.TAVILY_CLOUD,
                Operation.SCRAPE,
                tavily_fields.scrape_body,
                tavily_fields.read_scrape,
            ),
            _cloud(
                Provider.TAVILY_CLOUD,
                Operation.MAP,
                tavily_fields.map_body,
                tavily_fields.read_map,
            ),
            _cloud(
                Provider.TAVILY_CLOUD,
                Operation.SEARCH,
                tavily_fields.search_body,
                tavily_fields.read_search,
            ),
            _cloud(
                Provider.EXA_CLOUD,
                Operation.SCRAPE,
                exa_fields.scrape_body,
                exa_fields.read_scrape,
            ),
            _cloud(
                Provider.EXA_CLOUD,
                Operation.SEARCH,
                exa_fields.search_body,
                exa_fields.read_search,
            ),
            _cloud(
                Provider.TINYFISH_CLOUD,
                Operation.SCRAPE,
                tinyfish_fields.scrape_body,
                tinyfish_fields.read_scrape,
            ),
            _cloud(
                Provider.TINYFISH_CLOUD,
                Operation.SEARCH,
                tinyfish_fields.search_body,
                tinyfish_fields.read_search,
            ),
        ]
    ),
    # Crawl4AI runs on workers only; a result's data is 1 Crawl4AI result
    (Provider.CRAWL4AI, Operation.SCRAPE): ProviderOperation(
        Operation.SCRAPE,
        Provider.CRAWL4AI,
        crawl4ai_fields.scrape_body,
        worker_message=crawl4ai_scrape_message,
        read_worker=lambda data, fields, body: crawl4ai_fields.read_scrape(
            data, fields
        ),
    ),
    (Provider.CRAWL4AI, Operation.MAP): ProviderOperation(
        Operation.MAP,
        Provider.CRAWL4AI,
        crawl4ai_fields.map_body,
        worker_message=crawl4ai_map_message,
        # The worker sends {"links": [...]}, the shape of Firecrawl's reply
        read_worker=lambda data, fields, body: firecrawl_fields.read_map(data),
    ),
}
