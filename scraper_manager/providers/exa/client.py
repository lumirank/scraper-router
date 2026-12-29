"""Exa API calls: https://exa.ai/docs/reference."""

import os

from core.enums import Operation
from providers.http import (
    ProviderReply,
    error_text,
    retry_after_seconds,
    send,
)
from providers.key_pool import KeyRateLimitError, KeySpentError

# Exa API root; a test server can stand in for it
EXA_BASE_URL = os.getenv("EXA_BASE_URL", "").strip() or "https://api.exa.ai"
PATHS = {Operation.SCRAPE: "contents", Operation.SEARCH: "search"}


def send_with_key(operation: Operation, body: dict, api_key: str) -> ProviderReply:
    """POST the operation to Exa; 402 and 429 raise for the key pool."""
    body = dict(body)
    timeout = body.pop("http_timeout")
    path = PATHS[operation]
    reply = send(
        "Exa",
        "POST",
        f"{EXA_BASE_URL}/{path}",
        {"Authorization": f"Bearer {api_key}"},
        timeout,
        body,
    )
    if reply.status_code == 402:
        raise KeySpentError(f"Exa {path}: {error_text(reply.content)}")
    if reply.status_code == 429:
        raise KeyRateLimitError(
            f"Exa {path}: rate limited", retry_after_seconds(reply.retry_after)
        )
    return reply


def reply_cost(reply: dict) -> float:
    """Dollars the reply says the call cost."""
    return (reply.get("costDollars") or {}).get("total") or 0
