import json
import os
from collections.abc import Callable
from datetime import datetime

from core.enums import Operation
from providers.credits import CreditCheckError, CreditUsage
from providers.firecrawl.fields import firecrawl_format_key
from providers.http import (
    CREDIT_CHECK_TIMEOUT_SECONDS,
    ProviderReply,
    ProviderRequestError,
    error_text,
    retry_after_seconds,
    send,
)
from providers.key_pool import KeyRateLimitError, KeySpentError

# Firecrawl API root; a test server can stand in for it
FIRECRAWL_BASE_URL = os.getenv("FIRECRAWL_BASE_URL", "https://api.firecrawl.dev/v2")
# Self-hosted Firecrawl API root, e.g. http://firecrawl-host:3002/v2; empty skips it
SELF_HOSTED_FIRECRAWL_URL = (
    os.getenv("SELF_HOSTED_FIRECRAWL_URL", "").strip().rstrip("/")
)
# Bearer key the self-hosted Firecrawl expects; empty when its auth is off
SELF_HOSTED_FIRECRAWL_API_KEY = os.getenv("SELF_HOSTED_FIRECRAWL_API_KEY", "").strip()
# Operations and formats that skip the self-hosted Firecrawl, comma separated;
# a request with any of them goes to the Firecrawl API
SELF_HOSTED_UNSUPPORTED = {
    name.strip()
    for name in os.getenv("SELF_HOSTED_UNSUPPORTED", "json,screenshot,search").split(
        ","
    )
    if name.strip()
}
# Firecrawl's longest timeout_ms, in seconds
FIRECRAWL_MAX_TIMEOUT_SECONDS = 300
# Our HTTP timeout outlasts the body's timeout by this margin,
# so Firecrawl's own timeout reply reaches the client
FIRECRAWL_TIMEOUT_MARGIN_SECONDS = float(
    os.getenv("FIRECRAWL_TIMEOUT_MARGIN_SECONDS") or 15
)
# HTTP timeout when the request body sets no timeout; default: Firecrawl's longest
# timeout plus the margin
FIRECRAWL_DEFAULT_TIMEOUT_SECONDS = float(
    os.getenv("FIRECRAWL_DEFAULT_TIMEOUT_SECONDS")
    or FIRECRAWL_MAX_TIMEOUT_SECONDS + FIRECRAWL_TIMEOUT_MARGIN_SECONDS
)


class SelfHostedError(Exception):
    """The self-hosted Firecrawl gave no usable reply; the call moves to the key pool."""


def self_hosted_skip_reason(operation: str, formats: list[str]) -> str | None:
    """Why the self-hosted Firecrawl cannot run this request; None when it can."""
    unsupported = [
        name for name in [operation, *formats] if name in SELF_HOSTED_UNSUPPORTED
    ]
    if not unsupported:
        return None
    return f"SELF_HOSTED_UNSUPPORTED lists {', '.join(unsupported)}"


def post_self_hosted(
    path: str, body: dict, read: Callable[[dict], dict | None]
) -> dict:
    """POST body to the self-hosted Firecrawl; our data from its reply through read.

    Raises SelfHostedError on a connect error, timeout, 4xx, 5xx, non-JSON reply,
    success false, no data, or a requested format missing from the data."""
    try:
        reply = _request(
            "POST",
            f"{SELF_HOSTED_FIRECRAWL_URL}/{path}",
            SELF_HOSTED_FIRECRAWL_API_KEY,
            body=body,
        )
    except ProviderRequestError as e:
        raise SelfHostedError(f"Self-hosted Firecrawl request failed: {e}") from e

    if reply.status_code >= 400:
        raise SelfHostedError(
            f"Self-hosted Firecrawl HTTP {reply.status_code}: {error_text(reply.content)}"
        )
    try:
        parsed = json.loads(reply.content)
    except ValueError:
        raise SelfHostedError("Self-hosted Firecrawl reply is not JSON") from None
    if not isinstance(parsed, dict) or parsed.get("success") is False:
        raise SelfHostedError(
            f"Self-hosted Firecrawl failed: {error_text(reply.content)}"
        )
    data = read(parsed)
    if data is None:
        raise SelfHostedError("Self-hosted Firecrawl reply has no data")
    missing = missing_formats(body, parsed)
    if missing:
        raise SelfHostedError(
            f"Self-hosted Firecrawl reply misses {', '.join(missing)}"
        )
    return data


def call_firecrawl(
    method: str, path: str, api_key: str, params: dict | None = None
) -> ProviderReply:
    """Call the Firecrawl API with 1 given key, such as the key that started a crawl."""
    return _request(method, f"{FIRECRAWL_BASE_URL}/{path}", api_key, params=params)


def call_self_hosted(
    method: str, path: str, params: dict | None = None
) -> ProviderReply:
    """Call the self-hosted Firecrawl, such as for a crawl it started."""
    return _request(
        method,
        f"{SELF_HOSTED_FIRECRAWL_URL}/{path}",
        SELF_HOSTED_FIRECRAWL_API_KEY,
        params=params,
    )


def get_credit_usage(api_key: str) -> CreditUsage:
    """GET team/credit-usage with 1 pool key; raises CreditCheckError."""
    try:
        reply = _request(
            "GET",
            f"{FIRECRAWL_BASE_URL}/team/credit-usage",
            api_key,
            timeout=CREDIT_CHECK_TIMEOUT_SECONDS,
        )
    except ProviderRequestError as e:
        raise CreditCheckError(str(e)) from e
    if reply.status_code != 200:
        raise CreditCheckError(f"HTTP {reply.status_code}: {error_text(reply.content)}")
    try:
        data = json.loads(reply.content)["data"]
        plan, end = data.get("planCredits"), data.get("billingPeriodEnd")
        return CreditUsage(
            remaining=round(data["remainingCredits"]),
            plan=round(plan) if plan is not None else None,
            period_end=datetime.fromisoformat(end) if end else None,
        )
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise CreditCheckError(f"Unreadable credit usage reply: {e}") from e


def send_with_key(operation: Operation, body: dict, api_key: str) -> ProviderReply:
    """POST the operation to the Firecrawl API; 402 and 429 raise for the key pool."""
    path = operation.value
    reply = _request("POST", f"{FIRECRAWL_BASE_URL}/{path}", api_key, body=body)
    if reply.status_code == 402:
        raise KeySpentError(f"Firecrawl {path}: key out of credits")
    if reply.status_code == 429:
        raise KeyRateLimitError(
            f"Firecrawl {path}: rate limited",
            retry_after_seconds(reply.retry_after),
        )
    return reply


def _request(
    method: str,
    url: str,
    api_key: str,
    body: dict | None = None,
    params: dict | None = None,
    timeout: float | None = None,
) -> ProviderReply:
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    return send(
        "Firecrawl",
        method,
        url,
        headers,
        timeout or http_timeout_seconds(body or {}),
        body=body,
        params=params,
    )


def missing_formats(body: dict, reply: dict) -> list[str]:
    """Requested scrape formats the reply data lacks; scrape bodies only."""
    data = reply.get("data")
    if "formats" not in body or not isinstance(data, dict):
        return []
    keys = [firecrawl_format_key(f) for f in body["formats"]]
    return [key for key in keys if data.get(key) is None]


def http_timeout_seconds(body: dict) -> float:
    """The body's timeout in seconds plus a margin; Firecrawl takes it in ms."""
    timeout_ms = body.get("timeout")
    if isinstance(timeout_ms, int | float) and timeout_ms > 0:
        return timeout_ms / 1000 + FIRECRAWL_TIMEOUT_MARGIN_SECONDS
    return FIRECRAWL_DEFAULT_TIMEOUT_SECONDS
