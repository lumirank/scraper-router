"""Start-up sync and the background loops of the server."""

import os
import threading
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import SQLAlchemyError

from db import SessionLocal
from repos import (
    delete_expired_auth_sessions,
    delete_old_call_payloads,
    fail_unfinished_calls,
    set_all_workers_offline,
    touch_calls,
)
from services import credits, response_cache
from utils.active_calls import active_calls
from utils.logger import get_logger

logger = get_logger(__name__)

# Days a call's request and response stay before cleanup deletes them; 0 keeps them
RESPONSE_RETENTION_DAYS = int(os.getenv("RESPONSE_RETENTION_DAYS", 0))
# Seconds between cleanups of old payloads and expired sessions
CLEANUP_INTERVAL_SECONDS = 7 * 24 * 3600
# Seconds between cleanups of expired cache entries
CACHE_CLEANUP_SECONDS = 3600
# Most seconds between 2 writes of a queued or running call's row; unset or 0 or less: 5
CALL_UPDATE_SECONDS = max(float(os.getenv("CALL_UPDATE_SECONDS") or 0), 0) or 5
# Error of calls a server stop left unfinished
CALL_LOST_ERROR = "Server restarted before the call ended"


def startup_sync():
    """Set workers offline, fail calls a stop left open.

    A database error only logs."""
    try:
        with SessionLocal() as session:
            set_all_workers_offline(session)
            lost = fail_unfinished_calls(session, CALL_LOST_ERROR)
        if lost:
            logger.warning(f"Marked {lost} unfinished calls failed after a restart")
    except SQLAlchemyError as e:
        logger.error(f"Startup sync skipped, Postgres unreachable: {e}")


def start_loops() -> threading.Event:
    """Start every background loop; set the returned event to stop them."""
    stop = threading.Event()
    loops = (
        purge_old_rows,
        purge_expired_cache,
        touch_active_calls,
        credits.check_credits_loop,
    )
    for loop in loops:
        threading.Thread(target=loop, args=(stop,), daemon=True).start()
    return stop


def purge_old_rows(stop: threading.Event):
    """Delete old payloads and expired sessions now, then every interval."""
    while True:
        now = datetime.now(UTC)
        cutoff = now - timedelta(days=RESPONSE_RETENTION_DAYS)
        try:
            with SessionLocal() as session:
                payloads = 0
                if RESPONSE_RETENTION_DAYS > 0:
                    payloads = delete_old_call_payloads(session, cutoff)
                sessions = delete_expired_auth_sessions(session, now)
            if payloads:
                logger.info(f"Deleted {payloads} call payloads past retention")
            if sessions:
                logger.info(f"Deleted {sessions} expired dashboard sessions")
        except SQLAlchemyError as e:
            logger.error(f"Cleanup skipped, Postgres unreachable: {e}")
        if stop.wait(CLEANUP_INTERVAL_SECONDS):
            return


def purge_expired_cache(stop: threading.Event):
    """Delete expired cache entries now, then every CACHE_CLEANUP_SECONDS."""
    while True:
        try:
            with SessionLocal() as session:
                deleted = response_cache.invalidate(session, expired=True)
            if deleted:
                logger.info(f"Deleted {deleted} expired cache entries")
        except SQLAlchemyError as e:
            logger.error(f"Cache cleanup skipped, Postgres unreachable: {e}")
        if stop.wait(CACHE_CLEANUP_SECONDS):
            return


def touch_active_calls(stop: threading.Event):
    """Stamp updated_at on every call this server runs, each CALL_UPDATE_SECONDS."""
    while not stop.wait(CALL_UPDATE_SECONDS):
        call_ids = active_calls.ids()
        if not call_ids:
            continue
        try:
            with SessionLocal() as session:
                touch_calls(session, call_ids)
        except SQLAlchemyError as e:
            logger.error(f"Call update skipped, Postgres unreachable: {e}")
