"""Key pools of the cloud providers: each provider takes only its own keys."""

import os
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TypeVar

from core.enums import Provider
from db import SessionLocal
from repos import (
    provider_pool_state,
    record_provider_key_failure,
    sleep_provider_key,
    spend_provider_key,
    take_provider_key,
)
from utils.logger import get_logger

logger = get_logger(__name__)

# Seconds a call waits for a rate limited pool key before answering 429
PROXY_KEY_WAIT_SECONDS = int(os.getenv("PROXY_KEY_WAIT_SECONDS", 30))
# Used when a rate limit reply gives no Retry-After
KEY_POOL_DEFAULT_SLEEP_SECONDS = 60
# Floor for Retry-After, so a 0 reply cannot cause a tight retry loop
KEY_POOL_MIN_SLEEP_SECONDS = 1
# A key out of credits rests this long, then gets one more try in case of a top up
KEY_POOL_SPENT_SLEEP_SECONDS = 900

T = TypeVar("T")


@dataclass
class KeyAttempt:
    """1 pool key a call tried, and what happened."""

    key_id: uuid.UUID
    key_name: str
    # Last 4 characters of the key
    key_hint: str
    # replied, out_of_credits, rate_limited, or error
    outcome: str = "pending"


class KeyRateLimitError(Exception):
    """A request hit a rate limit; retry_after_seconds is None when not given."""

    def __init__(self, message: str, retry_after_seconds: float | None):
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class KeySpentError(Exception):
    """The key has no credits left; the pool rests it and moves to the next key.

    rest_seconds: time until its credits come back; None when not known."""

    def __init__(self, message: str, rest_seconds: float | None = None):
        super().__init__(message)
        self.rest_seconds = rest_seconds


class KeyPoolExhaustedError(Exception):
    """No enabled key, every key asleep past the max wait, or every key spent.

    retry_after_seconds: time until the next key wakes, when keys are asleep."""

    def __init__(
        self,
        message: str,
        spent: bool = False,
        retry_after_seconds: float | None = None,
    ):
        super().__init__(message)
        self.spent = spent
        self.retry_after_seconds = retry_after_seconds


def call_with_key(
    provider: Provider,
    request: Callable[[str], T],
    max_wait_seconds: float | None = None,
    attempts: list[KeyAttempt] | None = None,
    on_take: Callable[[KeyAttempt], None] | None = None,
) -> T:
    """Run request(key) with the provider's next free key; a rate limited key sleeps.

    max_wait_seconds: None waits PROXY_KEY_WAIT_SECONDS.
    attempts gets 1 KeyAttempt per key taken, in order, with its outcome.
    on_take runs in this thread as each key is taken, before its request."""
    attempts = attempts if attempts is not None else []
    if max_wait_seconds is None:
        max_wait_seconds = PROXY_KEY_WAIT_SECONDS
    deadline = time.monotonic() + max_wait_seconds
    while True:
        with SessionLocal() as session:
            taken = take_provider_key(session, provider, datetime.now(UTC))
        if taken is None:
            time.sleep(_wait_for_key(provider, deadline, max_wait_seconds))
            continue

        key_id, key_name, api_key = taken
        attempt = KeyAttempt(key_id, key_name, api_key[-4:])
        attempts.append(attempt)
        if on_take is not None:
            on_take(attempt)
        try:
            result = request(api_key)
            attempt.outcome = "replied"
            return result
        except KeySpentError as e:
            attempt.outcome = "out_of_credits"
            rest_seconds = e.rest_seconds or KEY_POOL_SPENT_SLEEP_SECONDS
            until = datetime.now(UTC) + timedelta(seconds=rest_seconds)
            with SessionLocal() as session:
                spend_provider_key(session, key_id, until, str(e))
            logger.warning(f"{provider} key {key_name} is out of credits")
        except KeyRateLimitError as e:
            attempt.outcome = "rate_limited"
            sleep_seconds = max(
                KEY_POOL_MIN_SLEEP_SECONDS,
                e.retry_after_seconds
                if e.retry_after_seconds is not None
                else KEY_POOL_DEFAULT_SLEEP_SECONDS,
            )
            until = datetime.now(UTC) + timedelta(seconds=sleep_seconds)
            with SessionLocal() as session:
                sleep_provider_key(session, key_id, until, str(e))
            logger.warning(
                f"{provider} key {key_name} rate limited, sleeping {sleep_seconds:.0f}s"
            )
        except Exception as e:
            attempt.outcome = "error"
            with SessionLocal() as session:
                record_provider_key_failure(session, key_id, f"{type(e).__name__}: {e}")
            raise


def _wait_for_key(
    provider: Provider, deadline: float, max_wait_seconds: float
) -> float:
    """Seconds to wait for a key to wake; raises when none will in time."""
    now = datetime.now(UTC)
    with SessionLocal() as session:
        enabled, spent, next_wake = provider_pool_state(session, provider, now)

    if enabled == 0:
        raise KeyPoolExhaustedError(f"No enabled {provider} keys")
    if spent == enabled:
        raise KeyPoolExhaustedError(
            f"All {enabled} {provider} keys are out of credits or at their limit",
            spent=True,
        )
    # No wake time means free keys are locked by other workers for a moment
    wake_in = (next_wake - now).total_seconds() if next_wake else 0
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise KeyPoolExhaustedError(
            f"All {enabled} {provider} keys rate limited "
            f"for over {max_wait_seconds:.0f}s",
            retry_after_seconds=max(wake_in, KEY_POOL_MIN_SLEEP_SECONDS),
        )
    return min(max(wake_in, KEY_POOL_MIN_SLEEP_SECONDS), remaining)
