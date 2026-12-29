"""HTTP calls to the providers: 1 reply shape, 1 error, shared by every client."""

import json
from dataclasses import dataclass

import requests

# Our HTTP timeout outlasts the provider's own by this many seconds
CLOUD_TIMEOUT_MARGIN_SECONDS = 15
# HTTP timeout of a cloud call when the request sets no timeout_ms
CLOUD_DEFAULT_TIMEOUT_SECONDS = 165
# HTTP timeout of a credit check; it runs no scrape
CREDIT_CHECK_TIMEOUT_SECONDS = 15


@dataclass(frozen=True)
class ProviderReply:
    """A provider's HTTP reply."""

    status_code: int
    content: bytes
    content_type: str
    # Retry-After header, which the key pool reads on a 429
    retry_after: str | None = None


class ProviderRequestError(Exception):
    """The request failed before any reply: connect error or timeout."""


class ProviderTimeoutError(ProviderRequestError):
    """The provider took the request but gave no reply in time."""


def send(
    label: str,
    method: str,
    url: str,
    headers: dict,
    timeout: float,
    body: dict | None = None,
    params: dict | None = None,
) -> ProviderReply:
    """1 HTTP call; raises ProviderRequestError or ProviderTimeoutError."""
    try:
        response = requests.request(
            method, url, json=body, params=params, headers=headers, timeout=timeout
        )
    except requests.ReadTimeout as e:
        raise ProviderTimeoutError(f"{label} gave no reply in {timeout:.0f}s") from e
    except requests.RequestException as e:
        raise ProviderRequestError(f"{label} request failed: {e}") from e
    return ProviderReply(
        status_code=response.status_code,
        content=response.content,
        content_type=response.headers.get("Content-Type", "application/json"),
        retry_after=response.headers.get("Retry-After"),
    )


def error_text(content: bytes) -> str:
    """The error a reply names, else the start of the body; no NULs.

    Reads `error` or `detail`, as text or as an object with `message` or `error`."""
    try:
        parsed = json.loads(content)
        error = parsed.get("error") or parsed.get("detail")
    except (ValueError, AttributeError):
        error = None
    if isinstance(error, dict):
        error = error.get("message") or error.get("error")
    text = str(error) if error else content[:500].decode(errors="replace")
    return text.replace("\x00", "")


def retry_after_seconds(value: str | None) -> float | None:
    """Retry-After in seconds; None when missing or given as an HTTP date."""
    try:
        return max(float(value), 0.0) if value else None
    except ValueError:
        return None


def cloud_timeout_seconds(timeout_ms: int | None, margin: float = 0) -> float:
    """HTTP timeout of a cloud call: timeout_ms plus the margin, or the default."""
    if timeout_ms:
        return timeout_ms / 1000 + margin
    return CLOUD_DEFAULT_TIMEOUT_SECONDS
