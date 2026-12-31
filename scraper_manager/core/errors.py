"""Scraper route errors: the stable codes, the failure value, and the reply body."""

from dataclasses import dataclass
from enum import StrEnum

from fastapi.responses import JSONResponse


class ErrorCode(StrEnum):
    """A scraper route error code, with the HTTP status it comes with.

    - `provider_rejected` (400): the provider refused a value in the request.
    - `provider_unsupported` (400): no provider in the list runs this operation or these fields.
    - `proxy_not_found` (400): no saved proxy has this `proxy_id`.
    - `invalid_key` (401): missing, wrong, or disabled client key.
    - `pool_out_of_credits` (402): no pool key has credits left under its limit, at the last provider tried or at every listed one.
    - `job_not_found` (404): no crawl with this id for this client key.
    - `pool_rate_limited` (429): every pool key stayed rate limited past `PROXY_KEY_WAIT_SECONDS`.
    - `provider_unreachable` (502): the server could not connect to the provider.
    - `provider_failed` (502): the provider replied with an error, or every worker failed the job.
    - `job_key_gone` (502): the pool key that started the crawl is gone.
    - `no_pool_key` (503): the last enabled pool key was disabled while the request ran.
    - `job_cancelled` (503): an admin cancelled the request while it waited for a worker.
    - `no_provider_available` (503): a listed provider runs the request, but none can take it now.
    - `provider_timeout` (504): the provider took too long: longer than `timeout_ms`, or than its own limit."""

    PROVIDER_REJECTED = "provider_rejected"
    PROVIDER_UNSUPPORTED = "provider_unsupported"
    PROXY_NOT_FOUND = "proxy_not_found"
    INVALID_KEY = "invalid_key"
    POOL_OUT_OF_CREDITS = "pool_out_of_credits"
    JOB_NOT_FOUND = "job_not_found"
    POOL_RATE_LIMITED = "pool_rate_limited"
    PROVIDER_UNREACHABLE = "provider_unreachable"
    PROVIDER_FAILED = "provider_failed"
    JOB_KEY_GONE = "job_key_gone"
    NO_POOL_KEY = "no_pool_key"
    JOB_CANCELLED = "job_cancelled"
    NO_PROVIDER_AVAILABLE = "no_provider_available"
    PROVIDER_TIMEOUT = "provider_timeout"


@dataclass(frozen=True)
class Failure:
    """A request that ended without data: our status, error code, and message."""

    status_code: int
    code: ErrorCode
    message: str
    retry_after: int | None = None


INVALID_KEY = Failure(
    401, ErrorCode.INVALID_KEY, "Missing, wrong, or disabled client key"
)


def error_body(failure: Failure) -> dict:
    """Our error reply body; call_id is set later when the call is logged."""
    return {
        "success": False,
        "call_id": None,
        "error": {"code": failure.code.value, "message": failure.message},
    }


def error_response(failure: Failure, content: dict | None = None) -> JSONResponse:
    """The failure as a JSON reply, with Retry-After when it has one."""
    headers = None
    if failure.retry_after is not None:
        headers = {"Retry-After": str(failure.retry_after)}
    return JSONResponse(
        content or error_body(failure), failure.status_code, headers=headers
    )
