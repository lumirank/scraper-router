"""The response cache: stats, TTL, entries, and invalidation."""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from core.enums import Operation
from db import CachedResponse
from repos import delete_cache_entry, get_cache_entry
from schemas import (
    CacheEntryDetail,
    CacheEntryOut,
    CacheEntryPage,
    CacheInvalidated,
    CacheOut,
)
from services import response_cache


def show(db: Session) -> CacheOut:
    return CacheOut(**response_cache.stats(db))


def set_ttl(db: Session, seconds: int | None) -> CacheOut:
    response_cache.set_ttl(db, seconds)
    return show(db)


def invalidate(
    db: Session, operation: Operation | None, q: str | None, expired: bool
) -> CacheInvalidated:
    return CacheInvalidated(
        deleted=response_cache.invalidate(db, operation, q, expired)
    )


def list_page(db: Session, limit: int, offset: int, **filters) -> CacheEntryPage:
    ttl, total, rows = response_cache.list_entries(db, limit, offset, **filters)
    entries = [_entry_out(entry, size, ttl) for entry, size in rows]
    return CacheEntryPage(total=total, offset=offset, limit=limit, entries=entries)


def detail(db: Session, entry_id: uuid.UUID) -> CacheEntryDetail:
    row = get_cache_entry(db, entry_id)
    if row is None:
        raise _not_found()
    entry, size = row
    out = _entry_out(entry, size, response_cache.ttl_seconds(db))
    return CacheEntryDetail(**out.model_dump(), data=entry.data)


def invalidate_entry(db: Session, entry_id: uuid.UUID) -> CacheInvalidated:
    if not delete_cache_entry(db, entry_id):
        raise _not_found()
    return CacheInvalidated(deleted=1)


def _entry_out(entry: CachedResponse, size: int, ttl: int) -> CacheEntryOut:
    expires_at = entry.created_at + timedelta(seconds=ttl)
    return CacheEntryOut(
        id=entry.id,
        operation=entry.operation,
        provider=entry.provider,
        url=entry.url,
        size_bytes=size,
        created_at=entry.created_at,
        expires_at=expires_at,
        expired=expires_at <= datetime.now(UTC),
    )


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Cache entry not found")
