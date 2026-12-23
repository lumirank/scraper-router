"""Provider registry: the operations and fields each provider runs, and where."""

from collections.abc import Callable
from dataclasses import dataclass

from core.enums import Operation, Provider
from providers.crawl4ai.fields import unsupported_reason as crawl4ai_unsupported
from providers.firecrawl import client as firecrawl_client


def request_formats(operation: Operation, fields: dict) -> list[str]:
    """The formats a request asks for; map asks for none."""
    if operation == Operation.MAP:
        return []
    return fields.get("formats") or []


def _firecrawl_check(operation: Operation, fields: dict) -> str | None:
    """Self-hosted Firecrawl skips what SELF_HOSTED_UNSUPPORTED lists."""
    return firecrawl_client.self_hosted_skip_reason(
        operation, request_formats(operation, fields)
    )


def _crawl4ai_check(operation: Operation, fields: dict) -> str | None:
    return crawl4ai_unsupported(fields)


@dataclass(frozen=True)
class ProviderSpec:
    """What 1 provider runs, and where."""

    name: Provider
    operations: frozenset[Operation]
    # Why the provider cannot run this operation with these fields; None when it can
    field_check: Callable[[Operation, dict], str | None]
    # Operations its workers run; empty: no workers
    worker_operations: frozenset[Operation]
    # True: tries the self-hosted Firecrawl URL after its workers
    self_hosted: bool = False
    # True: runs on the Firecrawl API key pool
    pool: bool = False


PROVIDER_SPECS = {
    Provider.FIRECRAWL: ProviderSpec(
        Provider.FIRECRAWL,
        frozenset(Operation),
        _firecrawl_check,
        frozenset({Operation.SCRAPE, Operation.MAP}),
        self_hosted=True,
    ),
    Provider.CRAWL4AI: ProviderSpec(
        Provider.CRAWL4AI,
        frozenset({Operation.SCRAPE}),
        _crawl4ai_check,
        frozenset({Operation.SCRAPE}),
    ),
    Provider.FIRECRAWL_CLOUD: ProviderSpec(
        Provider.FIRECRAWL_CLOUD,
        frozenset(Operation),
        lambda operation, fields: None,
        frozenset(),
        pool=True,
    ),
}


def unsupported_reason(
    provider: Provider, operation: Operation, fields: dict
) -> str | None:
    """Why the provider cannot run this operation with these fields; None when it can."""
    spec = PROVIDER_SPECS[provider]
    if operation not in spec.operations:
        return f"{provider} does not run {operation}"
    return spec.field_check(operation, fields)


__all__ = ["PROVIDER_SPECS", "ProviderSpec", "request_formats", "unsupported_reason"]
