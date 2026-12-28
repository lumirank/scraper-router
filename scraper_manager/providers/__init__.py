"""Provider registry: the operations and fields each provider runs, and where."""

from collections.abc import Callable
from dataclasses import dataclass

from core.enums import Operation, PageFormat, Provider
from providers.crawl4ai import fields as crawl4ai_fields
from providers.credits import CreditUsage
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
    if operation == Operation.MAP:
        return crawl4ai_fields.map_unsupported_reason(fields)
    return crawl4ai_fields.unsupported_reason(fields)


@dataclass(frozen=True)
class KeyPoolSpec:
    """How the dashboard shows a cloud provider's keys, and how to check them."""

    label: str
    # What a key looks like, for the add form
    key_example: str
    # Credits of 1 key; raises CreditCheckError. None: the provider has no check
    credit_usage: Callable[[str], CreditUsage] | None = None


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
    # Set: a cloud provider that runs on its own key pool
    pool: "KeyPoolSpec | None" = None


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
        frozenset({Operation.SCRAPE, Operation.MAP}),
        _crawl4ai_check,
        frozenset({Operation.SCRAPE, Operation.MAP}),
    ),
    Provider.FIRECRAWL_CLOUD: ProviderSpec(
        Provider.FIRECRAWL_CLOUD,
        frozenset(Operation),
        lambda operation, fields: None,
        frozenset(),
        pool=KeyPoolSpec(
            "Firecrawl Cloud", "fc-...", firecrawl_client.get_credit_usage
        ),
    ),
}


def key_pools() -> dict[Provider, KeyPoolSpec]:
    """The cloud providers that take keys, in registry order."""
    return {name: spec.pool for name, spec in PROVIDER_SPECS.items() if spec.pool}


def unsupported_reason(
    provider: Provider, operation: Operation, fields: dict
) -> str | None:
    """Why the provider cannot run this operation with these fields; None when it can."""
    spec = PROVIDER_SPECS[provider]
    if operation not in spec.operations:
        return f"{provider} does not run {operation}"
    return spec.field_check(operation, fields)


@dataclass(frozen=True)
class ProviderSupport:
    """The operations, page formats, and map URLs 1 provider takes."""

    provider: Provider
    operations: list[Operation]
    formats: list[PageFormat]
    map_ports: bool


def provider_support(provider: Provider) -> ProviderSupport:
    """What the provider can run, from the same checks that route a request."""

    def runs(operation: Operation, url="https://example.com", formats=()) -> bool:
        fields = {"url": url, "formats": list(formats)}
        return unsupported_reason(provider, operation, fields) is None

    return ProviderSupport(
        provider,
        [op for op in Operation if runs(op)],
        [f for f in PageFormat if runs(Operation.SCRAPE, formats=[f])],
        runs(Operation.MAP, url="https://example.com:8443"),
    )


__all__ = [
    "PROVIDER_SPECS",
    "KeyPoolSpec",
    "ProviderSpec",
    "ProviderSupport",
    "key_pools",
    "provider_support",
    "request_formats",
    "unsupported_reason",
]
