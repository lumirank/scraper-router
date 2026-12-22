"""Run a request on the Firecrawl API key pool, and read Firecrawl replies."""

import json
from collections.abc import Callable

from sqlalchemy.orm import Session

from core.enums import ServedBy
from core.errors import ErrorCode, Failure
from db import Crawl
from providers.firecrawl import client as firecrawl_client
from providers.firecrawl.client import (
    FirecrawlReply,
    FirecrawlRequestError,
    call_firecrawl,
    call_self_hosted,
    error_text,
    post_with_pool,
)
from providers.firecrawl.key_pool import KeyAttempt, KeyPoolExhaustedError
from repos import get_firecrawl_key, record_firecrawl_key_failure
from services.operations import ProviderOperation


def run_on_pool(
    db: Session,
    run: ProviderOperation,
    provider_body: dict,
    attempts: list[KeyAttempt],
    on_take: Callable[[KeyAttempt], None] | None = None,
) -> tuple[dict | Failure, bool]:
    """Run the operation on the Firecrawl API with pool keys.

    Returns our data or the failure, and whether Firecrawl itself replied."""
    try:
        reply = post_with_pool(
            run.operation, provider_body, attempts=attempts, on_take=on_take
        )
    except KeyPoolExhaustedError as e:
        if e.spent:
            return Failure(402, ErrorCode.POOL_OUT_OF_CREDITS, str(e)), False
        if e.retry_after_seconds is not None:
            retry_after = round(e.retry_after_seconds)
            failure = Failure(429, ErrorCode.POOL_RATE_LIMITED, str(e), retry_after)
            return failure, False
        return Failure(503, ErrorCode.NO_POOL_KEY, str(e)), False
    except FirecrawlRequestError as e:
        return Failure(502, ErrorCode.PROVIDER_UNREACHABLE, str(e)), False

    if reply.status_code >= 500 or reply.status_code in (401, 403):
        record_firecrawl_key_failure(
            db,
            attempts[-1].key_id,
            f"HTTP {reply.status_code}: {error_text(reply.content)}",
        )
    return read_reply(reply, run.read), True


def call_job(
    db: Session,
    job: Crawl,
    method: str,
    params: dict | None,
    read: Callable[[dict], dict | None],
) -> dict | Failure:
    """Call the Firecrawl that runs this crawl, with the key that started it."""
    path = f"crawl/{job.firecrawl_job_id}"
    try:
        if job.served_by == ServedBy.SELF_HOSTED:
            if not firecrawl_client.SELF_HOSTED_FIRECRAWL_URL:
                return Failure(
                    502,
                    ErrorCode.PROVIDER_UNREACHABLE,
                    "SELF_HOSTED_FIRECRAWL_URL is not set",
                )
            reply = call_self_hosted(method, path, params)
        else:
            pool_key = (
                get_firecrawl_key(db, job.firecrawl_key_id)
                if job.firecrawl_key_id
                else None
            )
            if pool_key is None:
                return Failure(
                    502,
                    ErrorCode.JOB_KEY_GONE,
                    "The pool key that started this crawl is gone",
                )
            reply = call_firecrawl(method, path, pool_key.api_key, params)
    except FirecrawlRequestError as e:
        return Failure(502, ErrorCode.PROVIDER_UNREACHABLE, str(e))
    if reply.status_code == 404:
        return Failure(
            404, ErrorCode.JOB_NOT_FOUND, "Firecrawl has no crawl with this id"
        )
    return read_reply(reply, read)


def read_reply(
    reply: FirecrawlReply, read: Callable[[dict], dict | None]
) -> dict | Failure:
    """Our data from a Firecrawl reply, or the failure it reports."""
    message = error_text(reply.content)
    if reply.status_code in (400, 422):
        return Failure(400, ErrorCode.PROVIDER_REJECTED, message)
    if reply.status_code == 402:
        return Failure(402, ErrorCode.POOL_OUT_OF_CREDITS, message)
    if reply.status_code == 408:
        return Failure(504, ErrorCode.PROVIDER_TIMEOUT, message)
    if reply.status_code == 429:
        retry_after = _retry_after(reply.retry_after)
        return Failure(429, ErrorCode.POOL_RATE_LIMITED, message, retry_after)
    if reply.status_code >= 400:
        return Failure(
            502,
            ErrorCode.PROVIDER_FAILED,
            f"Firecrawl HTTP {reply.status_code}: {message}",
        )
    try:
        parsed = json.loads(reply.content)
    except ValueError:
        return Failure(502, ErrorCode.PROVIDER_FAILED, "Firecrawl reply is not JSON")
    data = read(parsed) if isinstance(parsed, dict) else None
    if data is None or parsed.get("success") is False:
        return Failure(502, ErrorCode.PROVIDER_FAILED, f"Firecrawl failed: {message}")
    return data


def _retry_after(value: str | None) -> int | None:
    try:
        return max(round(float(value)), 0) if value else None
    except ValueError:
        return None
