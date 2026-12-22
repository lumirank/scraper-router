"""Firecrawl credit checks of the pool keys."""

import os
import threading
from datetime import UTC, datetime

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from db import FirecrawlKey, SessionLocal
from providers.firecrawl.client import CreditCheckError, get_credit_usage
from repos import list_firecrawl_keys, record_key_credit_error, record_key_credits
from utils.logger import get_logger

logger = get_logger(__name__)

# Seconds between credit checks of every pool key; 0 or less turns them off
FIRECRAWL_CREDITS_CHECK_SECONDS = float(
    os.getenv("FIRECRAWL_CREDITS_CHECK_SECONDS", "").strip() or 900
)


def check_key_credits(session: Session, keys: list[FirecrawlKey]):
    """Ask Firecrawl for each key's credits; a failure stores its error."""
    for key in keys:
        now = datetime.now(UTC)
        try:
            usage = get_credit_usage(key.api_key)
        except CreditCheckError as e:
            logger.warning(f"Credit check of Firecrawl key {key.name} failed: {e}")
            record_key_credit_error(session, key.id, str(e), now)
            continue
        record_key_credits(
            session, key.id, usage.remaining, usage.plan, usage.period_end, now
        )


def check_credits_loop(stop: threading.Event):
    """Check every pool key's credits now, then every FIRECRAWL_CREDITS_CHECK_SECONDS."""
    if FIRECRAWL_CREDITS_CHECK_SECONDS <= 0:
        return
    while True:
        try:
            with SessionLocal() as session:
                check_key_credits(session, list_firecrawl_keys(session))
        except SQLAlchemyError as e:
            logger.error(f"Credit check skipped, Postgres unreachable: {e}")
        if stop.wait(FIRECRAWL_CREDITS_CHECK_SECONDS):
            return
