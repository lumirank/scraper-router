"""Which providers may run a request, in order, from its `providers` list."""

import os
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from core.enums import Operation, Provider, parse_providers
from core.errors import ErrorCode, Failure
from providers import PROVIDER_SPECS, unsupported_reason
from providers.firecrawl import client as firecrawl_client
from repos import provider_pool_state
from services.operations import OPERATIONS, ProviderOperation
from services.worker_hub import worker_hub
from utils.logger import get_logger

logger = get_logger(__name__)

# Provider list of a request without `providers`, when DEFAULT_PROVIDERS is unset or bad
BUILT_IN_DEFAULT = "firecrawl,crawl4ai,firecrawl_cloud"


def _default_providers(raw: str | None) -> tuple[Provider, ...]:
    try:
        return tuple(parse_providers(raw or BUILT_IN_DEFAULT))
    except ValueError as e:
        logger.warning(f"DEFAULT_PROVIDERS ignored, {e}; using {BUILT_IN_DEFAULT}")
        return tuple(parse_providers(BUILT_IN_DEFAULT))


# Providers a request without `providers` may run on, in order
DEFAULT_PROVIDERS = _default_providers(os.getenv("DEFAULT_PROVIDERS"))


def candidates(
    providers: list[Provider] | None, fallback: bool = False
) -> tuple[Provider, ...]:
    """The request's list, or DEFAULT_PROVIDERS when it sent none.

    With fallback, every other provider follows: DEFAULT_PROVIDERS, then the rest."""
    listed = tuple(providers) if providers else DEFAULT_PROVIDERS
    if not fallback:
        return listed
    # dict keeps the first place of each name
    return tuple(dict.fromkeys((*listed, *DEFAULT_PROVIDERS, *PROVIDER_SPECS)))


def supported(
    operation: Operation,
    fields: dict,
    providers: list[Provider] | None,
    fallback: bool = False,
) -> list[ProviderOperation] | Failure:
    """The candidate providers that run this operation and fields, in order.

    None does: 400 provider_unsupported, with the reason of each."""
    runs, reasons = [], []
    for provider in candidates(providers, fallback):
        reason = unsupported_reason(provider, operation, fields)
        if reason is None:
            runs.append(OPERATIONS[(provider, operation)])
        else:
            reasons.append(f"{provider}: {reason}")
    if runs:
        return runs
    return Failure(
        400,
        ErrorCode.PROVIDER_UNSUPPORTED,
        f"No {'' if fallback else 'listed '}provider runs this request: "
        + "; ".join(reasons),
    )


def uses_workers(run: ProviderOperation) -> bool:
    """A usable worker runs this provider and operation now."""
    spec = PROVIDER_SPECS[run.provider]
    return run.operation in spec.worker_operations and worker_hub.serves(run.provider)


def unavailable_reason(db: Session, run: ProviderOperation) -> str | None:
    """Why the provider cannot take the request now; None when it can."""
    spec = PROVIDER_SPECS[run.provider]
    if uses_workers(run):
        return None
    if spec.self_hosted and firecrawl_client.SELF_HOSTED_FIRECRAWL_URL:
        return None
    if spec.pool:
        enabled, spent, _ = provider_pool_state(db, run.provider, datetime.now(UTC))
        if enabled > spent:
            return None
        return "no enabled pool key with credits left under its limit"
    if spec.self_hosted:
        return "no usable worker runs it, and SELF_HOSTED_FIRECRAWL_URL is not set"
    return f"no usable worker runs {run.provider}"


def out_of_credits(db: Session, runs: list[ProviderOperation]) -> bool:
    """True when every run is a cloud provider whose enabled keys are all spent."""
    now = datetime.now(UTC)
    for run in runs:
        if not PROVIDER_SPECS[run.provider].pool:
            return False
        enabled, spent, _ = provider_pool_state(db, run.provider, now)
        if enabled == 0 or enabled > spent:
            return False
    return True


def next_available(
    db: Session, runs: list[ProviderOperation]
) -> tuple[ProviderOperation | None, list[str]]:
    """The first run that can take the request now, and the reasons of those skipped."""
    skipped = []
    for run in runs:
        reason = unavailable_reason(db, run)
        if reason is None:
            return run, skipped
        skipped.append(f"{run.provider}: {reason}")
    return None, skipped
