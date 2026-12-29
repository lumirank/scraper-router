"""Documented error replies of each route, for the API reference."""

from schemas import ApiError, ErrorReply

# Documented text of each admin and auth error status
ERROR_TEXT = {
    401: "Not signed in: no valid session cookie.",
    404: "No such id.",
    409: "The key is already in the pool.",
}
# Errors the scraper routes answer with, by status, with the codes each carries
SCRAPER_ERROR_TEXT = {
    400: "`provider_rejected`: the provider refused a value in the request. "
    "`provider_unsupported`: no provider in `providers` runs this operation or "
    "these fields.",
    401: "`invalid_key`: missing, wrong, or disabled client key.",
    402: "`pool_out_of_credits`: no pool key has credits left under its limit, at the "
    "last provider tried or at every listed one.",
    404: "`job_not_found`: no crawl with this id for this client key.",
    429: "`pool_rate_limited`: every pool key stayed rate limited past "
    "`PROXY_KEY_WAIT_SECONDS`; `Retry-After` says when the next one wakes.",
    502: "`provider_unreachable`: the server could not connect to the provider. `provider_failed`: "
    "the provider replied with an error, or every worker failed the job. "
    "`job_key_gone`: the pool key that started the crawl is gone.",
    503: "`no_provider_available`: a listed provider runs the request, but none "
    "can take it now. `no_pool_key`: the last enabled pool key was "
    "disabled while the request ran. `job_cancelled`: an admin cancelled "
    "the request while it waited for a worker.",
    504: "`provider_timeout`: the provider took too long: longer than "
    "`timeout_ms`, or than its own limit.",
}


def errors(*codes: int, texts: dict[int, str] | None = None) -> dict:
    """Documented error replies for an admin or auth route."""
    texts = {**ERROR_TEXT, **(texts or {})}
    return {code: {"model": ApiError, "description": texts[code]} for code in codes}


def scraper_errors(*codes: int) -> dict:
    """Documented error replies for a scraper route."""
    return {
        code: {"model": ErrorReply, "description": SCRAPER_ERROR_TEXT[code]}
        for code in codes
    }
