"""TinyFish API calls: https://docs.tinyfish.ai; TinyFetch, TinySearch, wallet."""

import json
import os
from datetime import UTC, datetime, timedelta

from core.enums import Operation
from providers.credits import CreditCheckError, CreditUsage
from providers.http import (
    CREDIT_CHECK_TIMEOUT_SECONDS,
    ProviderReply,
    ProviderRequestError,
    error_text,
    retry_after_seconds,
    send,
)
from providers.key_pool import KeyRateLimitError, KeySpentError

# TinyFish API roots; a test server can stand in for them
TINYFISH_FETCH_URL = (
    os.getenv("TINYFISH_FETCH_URL", "").strip() or "https://api.fetch.tinyfish.ai"
)
TINYFISH_SEARCH_URL = (
    os.getenv("TINYFISH_SEARCH_URL", "").strip() or "https://api.search.tinyfish.ai"
)
TINYFISH_WALLET_URL = (
    os.getenv("TINYFISH_WALLET_URL", "").strip()
    or "https://agent.tinyfish.ai/v1/wallet"
)


def send_with_key(operation: Operation, body: dict, api_key: str) -> ProviderReply:
    """Run the operation on TinyFish; spent and rate limited keys raise for the pool."""
    body = dict(body)
    timeout = body.pop("http_timeout")
    if operation == Operation.SEARCH:
        reply = send(
            "TinyFish",
            "GET",
            TINYFISH_SEARCH_URL,
            _auth(api_key),
            timeout,
            params=body,
        )
    else:
        reply = send(
            "TinyFish", "POST", TINYFISH_FETCH_URL, _auth(api_key), timeout, body
        )
    if reply.status_code == 402:
        raise KeySpentError(f"TinyFish {operation}: {error_text(reply.content)}")
    if reply.status_code == 429:
        if _daily_allowance_used(reply.content):
            raise KeySpentError(
                f"TinyFish {operation}: daily free allowance used",
                rest_seconds=_seconds_to_midnight(),
            )
        raise KeyRateLimitError(
            f"TinyFish {operation}: rate limited",
            retry_after_seconds(reply.retry_after),
        )
    return reply


def get_credit_usage(api_key: str) -> CreditUsage:
    """The wallet balance in dollars; raises CreditCheckError."""
    try:
        reply = send(
            "TinyFish",
            "GET",
            TINYFISH_WALLET_URL,
            _auth(api_key),
            CREDIT_CHECK_TIMEOUT_SECONDS,
        )
    except ProviderRequestError as e:
        raise CreditCheckError(str(e)) from e
    if reply.status_code != 200:
        raise CreditCheckError(f"HTTP {reply.status_code}: {error_text(reply.content)}")
    try:
        balance = float(json.loads(reply.content)["available_balance"])
    except (ValueError, KeyError, TypeError) as e:
        raise CreditCheckError(f"Unreadable wallet reply: {e}") from e
    return CreditUsage(remaining=balance, plan=None, period_end=None)


def _auth(api_key: str) -> dict:
    return {"X-API-Key": api_key}


def _daily_allowance_used(content: bytes) -> bool:
    """True for the 429 of a used up daily allowance, which carries no Retry-After."""
    try:
        details = json.loads(content)["error"]["details"]
        return details["reason"] == "free_allowance_exhausted"
    except (ValueError, KeyError, TypeError):
        return False


def _seconds_to_midnight() -> float:
    """Seconds until 00:00 UTC, when the allowance resets."""
    now = datetime.now(UTC)
    midnight = (now + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return (midnight - now).total_seconds()
