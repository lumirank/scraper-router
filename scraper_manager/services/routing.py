"""Pick the provider that runs a request from its routing key, once, before it runs."""

import os
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from core.enums import Operation, Provider, RoutingKey
from core.errors import ErrorCode, Failure
from providers import PROVIDER_SPECS, unsupported_reason
from providers.firecrawl import client as firecrawl_client
from repos import firecrawl_pool_state
from services.operations import OPERATIONS, ProviderOperation
from services.worker_hub import worker_hub
from utils.logger import get_logger

logger = get_logger(__name__)


def _provider_order(raw: str) -> tuple[Provider, ...]:
    """Providers in the listed order; unknown names skipped, unlisted ones last."""
    listed = []
    for name in (n.strip() for n in raw.split(",")):
        if not name:
            continue
        if name not in {p.value for p in Provider}:
            logger.warning(f"PROVIDER_ORDER: unknown provider {name!r} skipped")
            continue
        if Provider(name) not in listed:
            listed.append(Provider(name))
    return (*listed, *(p for p in Provider if p not in listed))


# Order auto routing tries providers in, and the fallback order after a preference
PROVIDER_ORDER = _provider_order(os.getenv("PROVIDER_ORDER") or "firecrawl,crawl4ai")


def candidates(key: RoutingKey | None) -> tuple[Provider, ...]:
    """Providers to try, in order: the preferred one first, or only the strict one."""
    if key is None:
        return PROVIDER_ORDER
    if key.strict:
        return (key.provider,)
    return (key.provider, *(p for p in PROVIDER_ORDER if p != key.provider))


def unavailable_reason(
    db: Session, provider: Provider, operation: ProviderOperation, fields: dict
) -> str | None:
    """Why the provider cannot take the request now; None when it can."""
    if PROVIDER_SPECS[provider].workers_only:
        if worker_hub.serves(provider):
            return None
        return f"no usable worker runs {provider}"
    skip = firecrawl_client.self_hosted_skip_reason(
        operation.operation, operation.formats(fields)
    )
    if skip is None and operation.worker_message and worker_hub.serves(provider):
        return None
    if skip is None and firecrawl_client.SELF_HOSTED_FIRECRAWL_URL:
        return None
    enabled, spent, _ = firecrawl_pool_state(db, datetime.now(UTC))
    if enabled > spent:
        return None
    return "no usable worker, no self-hosted Firecrawl, and no pool key with credits"


def choose(
    db: Session, operation: Operation, fields: dict, key: RoutingKey | None
) -> ProviderOperation | Failure:
    """The provider operation to run, or the failure when none can run it.

    A strict key skips the availability check of a provider with a fallback chain;
    its chain reports its own error."""
    strict = key is not None and key.strict
    skipped = []
    for provider in candidates(key):
        reason = unsupported_reason(provider, operation, fields)
        if reason is not None:
            if strict:
                return Failure(400, ErrorCode.PROVIDER_UNSUPPORTED, reason)
            skipped.append(reason)
            continue
        run = OPERATIONS[(provider, operation)]
        if strict and not PROVIDER_SPECS[provider].workers_only:
            return run
        reason = unavailable_reason(db, provider, run, fields)
        if reason is None:
            return run
        if strict:
            return Failure(503, ErrorCode.NO_PROVIDER_WORKER, reason)
        skipped.append(f"{provider}: {reason}")
    return Failure(
        503,
        ErrorCode.NO_PROVIDER_AVAILABLE,
        "No provider can run this request now: " + "; ".join(skipped),
    )
