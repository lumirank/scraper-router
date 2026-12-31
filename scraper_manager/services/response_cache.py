"""The response cache: which requests it takes, its TTL, lookups, writes, and stats.

A database error only logs; the request then runs without the cache."""

import hashlib
import json
import os
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from core.enums import Operation
from db import CachedResponse
from repos import (
    cache_call_counts,
    cache_entry_stats,
    delete_cached_responses,
    get_cached_response,
    get_setting,
    list_cached_responses,
    save_cached_response,
    set_setting,
)
from schemas.cache import CACHE_TTL_MAX_SECONDS
from utils.logger import get_logger

logger = get_logger(__name__)

# TTL when CACHE_TTL_SECONDS is unset or invalid
BUILT_IN_TTL_SECONDS = 3600
# Setting that holds the TTL an admin set
TTL_SETTING = "cache_ttl_seconds"
# Operations the cache takes; a crawl start gives a job, not a result
CACHED_OPERATIONS = (Operation.SCRAPE, Operation.MAP, Operation.SEARCH)
# Fields that say where, how long, or whether to look, not what to return
UNKEYED_FIELDS = {"providers", "provider_fallback", "timeout_ms", "ignore_cache"}
# List fields whose order does not change the result
UNORDERED_FIELDS = ("formats", "sources")
# Window of the hit and miss counts
STATS_HOURS = 24


def _default_ttl(raw: str | None) -> int:
    if not (raw or "").strip():
        return BUILT_IN_TTL_SECONDS
    try:
        ttl = int(raw)
    except ValueError:
        ttl = -1
    if not 0 <= ttl <= CACHE_TTL_MAX_SECONDS:
        logger.warning(
            f"CACHE_TTL_SECONDS ignored, not 0 to {CACHE_TTL_MAX_SECONDS}: {raw}; "
            f"using {BUILT_IN_TTL_SECONDS}"
        )
        return BUILT_IN_TTL_SECONDS
    return ttl


# Seconds a cached reply stays fresh until an admin sets a TTL; 0 turns the cache off
CACHE_TTL_SECONDS = _default_ttl(os.getenv("CACHE_TTL_SECONDS"))


def ttl_seconds(db: Session) -> int:
    """The TTL an admin set, else CACHE_TTL_SECONDS."""
    ttl = get_setting(db, TTL_SETTING)
    return CACHE_TTL_SECONDS if ttl is None else ttl


def set_ttl(db: Session, seconds: int | None):
    """Store the TTL; None goes back to CACHE_TTL_SECONDS."""
    set_setting(db, TTL_SETTING, seconds)


def active_ttl(db: Session, operation: Operation) -> int:
    """The TTL for this operation; 0 when the cache does not take it."""
    if operation not in CACHED_OPERATIONS:
        return 0
    try:
        return ttl_seconds(db)
    except SQLAlchemyError as e:
        db.rollback()
        logger.error(f"Cache TTL read failed, the call runs without it: {e}")
        return 0


def cache_key(operation: Operation, fields: dict) -> str:
    """SHA-256 hex of the operation and every field that changes the result."""
    keyed = {k: v for k, v in fields.items() if k not in UNKEYED_FIELDS}
    if keyed.get("proxy"):
        # Another exit address can get another page; the password changes nothing
        keyed["proxy"] = [keyed["proxy"]["server"], keyed["proxy"]["username"]]
    for name in UNORDERED_FIELDS:
        if keyed.get(name):
            keyed[name] = sorted(set(keyed[name]))
    text = json.dumps([operation.value, keyed], sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


def lookup(
    db: Session, key: str, providers: list[str], ttl: int
) -> CachedResponse | None:
    """The newest fresh entry that one of these providers ran."""
    try:
        return get_cached_response(db, key, providers, _fresh_after(ttl))
    except SQLAlchemyError as e:
        db.rollback()
        logger.error(f"Cache lookup failed, the call still runs: {e}")
        return None


def store(
    db: Session, key: str, operation: Operation, url: str, provider: str, data: dict
):
    """Cache the data of a successful reply; an error page of the site stays out."""
    page_status = (data.get("metadata") or {}).get("status_code")
    if page_status is not None and page_status >= 400:
        return
    try:
        save_cached_response(db, key, provider, operation.value, url, data)
    except SQLAlchemyError as e:
        db.rollback()
        logger.error(f"Cache write failed, reply still sent: {e}")


def invalidate(
    db: Session,
    operation: Operation | None = None,
    text: str | None = None,
    expired: bool = False,
) -> int:
    """Delete matching entries; returns how many."""
    before = _fresh_after(ttl_seconds(db)) if expired else None
    return delete_cached_responses(
        db, operation.value if operation else None, text, before
    )


def list_entries(
    db: Session, limit: int, offset: int, **filters
) -> tuple[int, int, list[tuple[CachedResponse, int]]]:
    """The TTL, the match count, and 1 page of entries with their stored bytes."""
    ttl = ttl_seconds(db)
    total, rows = list_cached_responses(db, limit, offset, _fresh_after(ttl), **filters)
    return ttl, total, rows


def stats(db: Session) -> dict:
    """The TTL, what the cache holds, and its hits over the last STATS_HOURS."""
    ttl = ttl_seconds(db)
    held = cache_entry_stats(db, _fresh_after(ttl))
    calls = cache_call_counts(db, datetime.now(UTC) - timedelta(hours=STATS_HOURS))
    no_entries = {"entries": 0, "expired": 0, "size_bytes": 0}
    no_calls = {"hits": 0, "misses": 0, "ignored": 0}
    operations = [
        {
            "operation": op.value,
            **held.get(op.value, no_entries),
            **calls.get(op.value, no_calls),
        }
        for op in CACHED_OPERATIONS
    ]
    totals = {
        name: sum(row[name] for row in operations) for name in (*no_entries, *no_calls)
    }
    return {
        "ttl_seconds": ttl,
        "default_ttl_seconds": CACHE_TTL_SECONDS,
        "max_ttl_seconds": CACHE_TTL_MAX_SECONDS,
        "stats_hours": STATS_HOURS,
        **totals,
        "operations": operations,
    }


def _fresh_after(ttl: int) -> datetime:
    """Entries created after this time are fresh."""
    return datetime.now(UTC) - timedelta(seconds=ttl)
