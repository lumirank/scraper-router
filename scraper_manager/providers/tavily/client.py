"""Tavily API calls: https://docs.tavily.com/documentation/api-reference."""

import json
import os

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

# Tavily API root; a test server can stand in for it
TAVILY_BASE_URL = os.getenv("TAVILY_BASE_URL", "").strip() or "https://api.tavily.com"
PATHS = {
    Operation.SCRAPE: "extract",
    Operation.MAP: "map",
    Operation.SEARCH: "search",
}
# Key or plan limit reached, and pay-as-you-go limit reached
SPENT_STATUSES = (402, 432, 433)


def send_with_key(operation: Operation, body: dict, api_key: str) -> ProviderReply:
    """POST the operation to Tavily; spent and rate limited keys raise for the pool."""
    body = dict(body)
    timeout = body.pop("http_timeout")
    path = PATHS[operation]
    reply = send(
        "Tavily", "POST", f"{TAVILY_BASE_URL}/{path}", _auth(api_key), timeout, body
    )
    if reply.status_code in SPENT_STATUSES:
        raise KeySpentError(f"Tavily {path}: {error_text(reply.content)}")
    if reply.status_code == 429:
        raise KeyRateLimitError(
            f"Tavily {path}: rate limited", retry_after_seconds(reply.retry_after)
        )
    return reply


def reply_cost(reply: dict) -> float:
    """Credits the reply says the call used."""
    return (reply.get("usage") or {}).get("credits") or 0


def get_credit_usage(api_key: str) -> CreditUsage:
    """Credits left on the plan and pay-as-you-go, capped by the key's own limit."""
    try:
        reply = send(
            "Tavily",
            "GET",
            f"{TAVILY_BASE_URL}/usage",
            _auth(api_key),
            CREDIT_CHECK_TIMEOUT_SECONDS,
        )
    except ProviderRequestError as e:
        raise CreditCheckError(str(e)) from e
    if reply.status_code != 200:
        raise CreditCheckError(f"HTTP {reply.status_code}: {error_text(reply.content)}")
    try:
        usage = json.loads(reply.content)
        account, key = usage.get("account") or {}, usage.get("key") or {}
        plan = account.get("plan_limit")
        left = []
        if plan is not None:
            paygo = (account.get("paygo_limit") or 0) - (
                account.get("paygo_usage") or 0
            )
            left.append(plan - (account.get("plan_usage") or 0) + max(paygo, 0))
        if key.get("limit") is not None:
            left.append(key["limit"] - (key.get("usage") or 0))
    except (ValueError, TypeError, AttributeError) as e:
        raise CreditCheckError(f"Unreadable usage reply: {e}") from e
    if not left:
        raise CreditCheckError("Tavily reports no plan or key limit")
    return CreditUsage(remaining=max(min(left), 0), plan=plan, period_end=None)


def _auth(api_key: str) -> dict:
    return {"Authorization": f"Bearer {api_key}"}
