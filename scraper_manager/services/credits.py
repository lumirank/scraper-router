"""Credit checks of the pool keys, through each key's provider."""

import os
import threading
from datetime import UTC, datetime

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from db import ProviderKey, SessionLocal
from providers import key_pools
from providers.credits import CreditCheckError
from repos import list_provider_keys, record_key_credit_error, record_key_credits
from utils.logger import get_logger

logger = get_logger(__name__)

# Seconds between credit checks of every cloud provider's keys; 0 or less turns them off
FIRECRAWL_CREDITS_CHECK_SECONDS = float(
    os.getenv("FIRECRAWL_CREDITS_CHECK_SECONDS", "").strip() or 900
)


def check_key_credits(session: Session, keys: list[ProviderKey]):
    """Ask each key's provider for its credits; a failure stores its error.

    Keys of a provider without a credit check stay as they are."""
    pools = key_pools()
    for key in keys:
        pool = pools.get(key.provider)
        if pool is None or pool.credit_usage is None:
            continue
        now = datetime.now(UTC)
        try:
            usage = pool.credit_usage(key.api_key)
        except CreditCheckError as e:
            logger.warning(f"Credit check of {key.provider} key {key.name} failed: {e}")
            record_key_credit_error(session, key.id, str(e), now)
            continue
        record_key_credits(
            session,
            key.id,
            usage.remaining,
            usage.plan,
            usage.period_end,
            now,
            count_drop=pool.reply_cost is None,
        )


def check_credits_loop(stop: threading.Event):
    """Check every pool key's credits now, then every FIRECRAWL_CREDITS_CHECK_SECONDS."""
    if FIRECRAWL_CREDITS_CHECK_SECONDS <= 0:
        return
    while True:
        try:
            with SessionLocal() as session:
                check_key_credits(session, list_provider_keys(session))
        except SQLAlchemyError as e:
            logger.error(f"Credit check skipped, Postgres unreachable: {e}")
        if stop.wait(FIRECRAWL_CREDITS_CHECK_SECONDS):
            return
