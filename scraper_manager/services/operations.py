"""How each provider runs each operation: body, reply reader, worker message."""

from collections.abc import Callable
from dataclasses import dataclass

from core.enums import Operation, Provider
from providers.crawl4ai import fields as crawl4ai_fields
from providers.firecrawl import fields as firecrawl_fields
from providers.firecrawl.client import missing_formats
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
    # Our data from a Firecrawl reply; None when the reply lacks it
    read: Callable[[dict], dict | None]
    # Builds the worker message from the provider body; None: workers skip it
    worker_message: Callable[[dict], dict] | None = None
    # Our data from a worker result's data, given our fields and the provider body
    read_worker: Callable[[dict, dict, dict], dict | None] | None = None


def _firecrawl_worker_read(wrap: Callable[[dict], dict], read: Callable):
    """A Firecrawl worker result read like a Firecrawl reply."""

    def read_worker(data: dict, fields: dict, body: dict) -> dict | None:
        reply = wrap(data)
        if missing_formats(body, reply):
            return None
        return read(reply)

    return read_worker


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
    # firecrawl_cloud: the same bodies and readers on the Firecrawl API, no workers
    **{
        (Provider.FIRECRAWL_CLOUD, op): ProviderOperation(
            op, Provider.FIRECRAWL_CLOUD, build, read
        )
        for op, build, read in (
            (
                Operation.SCRAPE,
                firecrawl_fields.scrape_body,
                firecrawl_fields.read_scrape,
            ),
            (Operation.MAP, firecrawl_fields.map_body, firecrawl_fields.read_map),
            (
                Operation.SEARCH,
                firecrawl_fields.search_body,
                firecrawl_fields.read_search,
            ),
            (
                Operation.CRAWL,
                firecrawl_fields.crawl_body,
                firecrawl_fields.read_crawl_started,
            ),
        )
    },
    # Crawl4AI runs on workers only; a result's data is 1 Crawl4AI result
    (Provider.CRAWL4AI, Operation.SCRAPE): ProviderOperation(
        Operation.SCRAPE,
        Provider.CRAWL4AI,
        crawl4ai_fields.scrape_body,
        lambda data: data,
        crawl4ai_scrape_message,
        lambda data, fields, body: crawl4ai_fields.read_scrape(data, fields),
    ),
    (Provider.CRAWL4AI, Operation.MAP): ProviderOperation(
        Operation.MAP,
        Provider.CRAWL4AI,
        crawl4ai_fields.map_body,
        lambda data: data,
        crawl4ai_map_message,
        # The worker sends {"links": [...]}, the shape of Firecrawl's reply
        lambda data, fields, body: firecrawl_fields.read_map(data),
    ),
}
