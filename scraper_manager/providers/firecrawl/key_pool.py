import os
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TypeVar

from db import FIRECRAWL_KEY_MAX_LENGTH, SessionLocal
from repos import (
    firecrawl_pool_state,
    record_firecrawl_key_failure,
    sleep_firecrawl_key,
    spend_firecrawl_key,
    sync_env_firecrawl_keys,
    take_firecrawl_key,
)
from utils.logger import get_logger

logger = get_logger(__name__)

KEY_POOL_MAX_WAIT_SECONDS = 300
# Used when a rate limit reply gives no Retry-After
KEY_POOL_DEFAULT_SLEEP_SECONDS = 60
# Floor for Retry-After, so a 0 reply cannot cause a tight retry loop
KEY_POOL_MIN_SLEEP_SECONDS = 1
# A key out of credits rests this long, then gets one more try in case of a top up
KEY_POOL_SPENT_SLEEP_SECONDS = 900
# Pool keys from .env, separated by commas; the server syncs them at start
FIRECRAWL_API_KEYS = os.getenv("FIRECRAWL_API_KEYS", "")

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
    """The key has no credits left; the pool rests it and moves to the next key."""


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
    request: Callable[[str], T],
    max_wait_seconds: float = KEY_POOL_MAX_WAIT_SECONDS,
    attempts: list[KeyAttempt] | None = None,
    on_take: Callable[[KeyAttempt], None] | None = None,
) -> T:
    """Run request(key) with the pool's next free Firecrawl key; a rate limited key sleeps.

    attempts gets 1 KeyAttempt per key taken, in order, with its outcome.
    on_take runs in this thread as each key is taken, before its request."""
    attempts = attempts if attempts is not None else []
    deadline = time.monotonic() + max_wait_seconds
    while True:
        with SessionLocal() as session:
            taken = take_firecrawl_key(session, datetime.now(UTC))
        if taken is None:
            time.sleep(_wait_for_key(deadline, max_wait_seconds))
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
            until = datetime.now(UTC) + timedelta(seconds=KEY_POOL_SPENT_SLEEP_SECONDS)
            with SessionLocal() as session:
                spend_firecrawl_key(session, key_id, until, str(e))
            logger.warning(f"Firecrawl key {key_name} is out of credits")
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
                sleep_firecrawl_key(session, key_id, until, str(e))
            logger.warning(
                f"Firecrawl key {key_name} rate limited, sleeping {sleep_seconds:.0f}s"
            )
        except Exception as e:
            attempt.outcome = "error"
            with SessionLocal() as session:
                record_firecrawl_key_failure(
                    session, key_id, f"{type(e).__name__}: {e}"
                )
            raise


def _wait_for_key(deadline: float, max_wait_seconds: float) -> float:
    """Seconds to wait for a key to wake; raises when none will in time."""
    now = datetime.now(UTC)
    with SessionLocal() as session:
        enabled, spent, next_wake = firecrawl_pool_state(session, now)

    if enabled == 0:
        raise KeyPoolExhaustedError("No enabled Firecrawl keys")
    if spent == enabled:
        raise KeyPoolExhaustedError(
            f"All {enabled} Firecrawl keys are out of credits", spent=True
        )
    # No wake time means free keys are locked by other workers for a moment
    wake_in = (next_wake - now).total_seconds() if next_wake else 0
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise KeyPoolExhaustedError(
            f"All {enabled} Firecrawl keys rate limited "
            f"for over {max_wait_seconds:.0f}s",
            retry_after_seconds=max(wake_in, KEY_POOL_MIN_SLEEP_SECONDS),
        )
    return min(max(wake_in, KEY_POOL_MIN_SLEEP_SECONDS), remaining)


def load_env_firecrawl_keys() -> list[str]:
    """Read FIRECRAWL_API_KEYS as a comma list, skipping blanks and repeats."""
    keys = [key.strip() for key in FIRECRAWL_API_KEYS.split(",") if key.strip()]
    too_long = [key for key in keys if len(key) > FIRECRAWL_KEY_MAX_LENGTH]
    if too_long:
        logger.error(
            f"Skipped {len(too_long)} FIRECRAWL_API_KEYS entries "
            f"over {FIRECRAWL_KEY_MAX_LENGTH} characters"
        )
    return list(dict.fromkeys(key for key in keys if key not in too_long))


def sync_firecrawl_keys_from_env():
    """Store FIRECRAWL_API_KEYS in the pool; env keys no longer listed get disabled."""
    keys = load_env_firecrawl_keys()
    with SessionLocal() as session:
        added, disabled = sync_env_firecrawl_keys(session, keys)
    logger.info(
        f"FIRECRAWL_API_KEYS: {len(keys)} keys, {added} added, {disabled} disabled"
    )
