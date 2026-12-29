"""Run a request on a cloud provider's key pool, and read its reply."""

import json
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from core.errors import ErrorCode, Failure
from providers import PROVIDER_SPECS
from providers.http import (
    ProviderReply,
    ProviderRequestError,
    ProviderTimeoutError,
    error_text,
    retry_after_seconds,
)
from providers.key_pool import KeyAttempt, KeyPoolExhaustedError, call_with_key
from repos import record_key_spend, record_provider_key_failure
from services.operations import ProviderOperation


def run_on_pool(
    db: Session,
    run: ProviderOperation,
    fields: dict,
    provider_body: dict,
    attempts: list[KeyAttempt],
    on_take: Callable[[KeyAttempt], None] | None = None,
) -> dict | Failure:
    """Our data from the provider's cloud API with its pool keys, or the failure."""
    pool = PROVIDER_SPECS[run.provider].pool
    try:
        reply = call_with_key(
            run.provider,
            lambda key: pool.send(run.operation, provider_body, key),
            attempts=attempts,
            on_take=on_take,
        )
    except KeyPoolExhaustedError as e:
        if e.spent:
            return Failure(402, ErrorCode.POOL_OUT_OF_CREDITS, str(e))
        if e.retry_after_seconds is not None:
            retry_after = round(e.retry_after_seconds)
            return Failure(429, ErrorCode.POOL_RATE_LIMITED, str(e), retry_after)
        return Failure(503, ErrorCode.NO_POOL_KEY, str(e))
    except ProviderTimeoutError as e:
        return Failure(504, ErrorCode.PROVIDER_TIMEOUT, str(e))
    except ProviderRequestError as e:
        return Failure(502, ErrorCode.PROVIDER_UNREACHABLE, str(e))

    key_id = attempts[-1].key_id
    if reply.status_code >= 500 or reply.status_code in (401, 403):
        record_provider_key_failure(
            db, key_id, f"HTTP {reply.status_code}: {error_text(reply.content)}"
        )

    def read(parsed: dict) -> dict | Failure | None:
        # A reply without usable data can still cost credits
        cost = pool.reply_cost(parsed) if pool.reply_cost else 0
        if cost:
            record_key_spend(db, key_id, cost, datetime.now(UTC))
        data = run.read_cloud(parsed, fields)
        if data is None and pool.timed_out and pool.timed_out(parsed):
            message = f"{pool.label} took too long to read the page"
            return Failure(504, ErrorCode.PROVIDER_TIMEOUT, message)
        return data

    return read_reply(pool.label, reply, read)


def read_reply(
    label: str, reply: ProviderReply, read: Callable[[dict], dict | Failure | None]
) -> dict | Failure:
    """Our data from a provider's reply, or the failure it reports."""
    message = error_text(reply.content)
    if reply.status_code in (400, 422):
        return Failure(400, ErrorCode.PROVIDER_REJECTED, message)
    if reply.status_code == 402:
        return Failure(402, ErrorCode.POOL_OUT_OF_CREDITS, message)
    if reply.status_code in (408, 504):
        return Failure(504, ErrorCode.PROVIDER_TIMEOUT, message)
    if reply.status_code == 429:
        seconds = retry_after_seconds(reply.retry_after)
        retry_after = round(seconds) if seconds is not None else None
        return Failure(429, ErrorCode.POOL_RATE_LIMITED, message, retry_after)
    if reply.status_code >= 400:
        return Failure(
            502,
            ErrorCode.PROVIDER_FAILED,
            f"{label} HTTP {reply.status_code}: {message}",
        )
    try:
        parsed = json.loads(reply.content)
    except ValueError:
        return Failure(502, ErrorCode.PROVIDER_FAILED, f"{label} reply is not JSON")
    data = read(parsed) if isinstance(parsed, dict) else None
    if data is None or parsed.get("success") is False:
        return Failure(502, ErrorCode.PROVIDER_FAILED, f"{label} failed: {message}")
    return data
