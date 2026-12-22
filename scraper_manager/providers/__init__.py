"""Provider registry: the operations and fields each provider runs."""

from collections.abc import Callable
from dataclasses import dataclass

from core.enums import Operation, Provider
from providers.crawl4ai.fields import unsupported_reason as crawl4ai_unsupported


@dataclass(frozen=True)
class ProviderSpec:
    """What 1 provider runs, and where."""

    name: Provider
    operations: frozenset[Operation]
    # Why the provider cannot run these request fields; None when it can
    field_check: Callable[[dict], str | None]
    # True: runs on workers only, with no self-hosted or API fallback
    workers_only: bool


PROVIDER_SPECS = {
    Provider.FIRECRAWL: ProviderSpec(
        Provider.FIRECRAWL,
        frozenset(Operation),
        lambda fields: None,
        workers_only=False,
    ),
    Provider.CRAWL4AI: ProviderSpec(
        Provider.CRAWL4AI,
        frozenset({Operation.SCRAPE}),
        crawl4ai_unsupported,
        workers_only=True,
    ),
}


def unsupported_reason(
    provider: Provider, operation: Operation, fields: dict
) -> str | None:
    """Why the provider cannot run this operation with these fields; None when it can."""
    spec = PROVIDER_SPECS[provider]
    if operation not in spec.operations:
        return f"{provider} does not run {operation}"
    return spec.field_check(fields)


__all__ = ["PROVIDER_SPECS", "ProviderSpec", "unsupported_reason"]
