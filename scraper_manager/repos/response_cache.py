import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, defer

from core.enums import CacheStatus
from db.models import CALL_URL_MAX_LENGTH, CachedResponse, Call
from repos.jsonb import jsonb_safe


def get_cached_response(
    session: Session, cache_key: str, providers: list[str], created_after: datetime
) -> CachedResponse | None:
    """The newest entry of the key that one of these providers ran after this time."""
    return session.scalar(
        select(CachedResponse)
        .where(
            CachedResponse.cache_key == cache_key,
            CachedResponse.provider.in_(providers),
            CachedResponse.created_at > created_after,
        )
        .order_by(CachedResponse.created_at.desc())
        .limit(1)
    )


def save_cached_response(
    session: Session,
    cache_key: str,
    provider: str,
    operation: str,
    url: str,
    data: dict,
):
    """Store the data, over the older entry of the same key and provider."""
    fields = {"data": jsonb_safe(data), "created_at": datetime.now(UTC)}
    session.execute(
        insert(CachedResponse)
        .values(
            cache_key=cache_key,
            provider=provider,
            operation=operation,
            url=url[:CALL_URL_MAX_LENGTH],
            **fields,
        )
        .on_conflict_do_update(
            constraint="uq_response_cache_cache_key_provider", set_=fields
        )
    )
    session.commit()


def _matching(
    fresh_after: datetime,
    operation: str | None,
    provider: str | None,
    text: str | None,
    expired: bool | None,
) -> list:
    """SQL conditions of the filters; the list and the delete share them.

    expired: True for expired entries only, False for fresh ones only."""
    conditions = []
    if operation:
        conditions.append(CachedResponse.operation == operation)
    if provider:
        conditions.append(CachedResponse.provider == provider)
    if text:
        conditions.append(CachedResponse.url.icontains(text, autoescape=True))
    if expired is True:
        conditions.append(CachedResponse.created_at <= fresh_after)
    elif expired is False:
        conditions.append(CachedResponse.created_at > fresh_after)
    return conditions


def delete_cached_responses(
    session: Session,
    fresh_after: datetime,
    operation: str | None = None,
    provider: str | None = None,
    text: str | None = None,
    expired: bool | None = None,
) -> int:
    """Delete the entries that match every filter; no filter deletes them all."""
    conditions = _matching(fresh_after, operation, provider, text, expired)
    result = session.execute(delete(CachedResponse).where(*conditions))
    session.commit()
    return result.rowcount


def list_cached_responses(
    session: Session,
    limit: int,
    offset: int,
    fresh_after: datetime,
    operation: str | None = None,
    provider: str | None = None,
    text: str | None = None,
    expired: bool | None = None,
) -> tuple[int, list[tuple[CachedResponse, int]]]:
    """The match count, and 1 page of entries with their stored bytes, newest first."""
    conditions = _matching(fresh_after, operation, provider, text, expired)
    total = session.scalar(
        select(func.count()).select_from(CachedResponse).where(*conditions)
    )
    rows = session.execute(
        select(CachedResponse, func.pg_column_size(CachedResponse.data))
        # The data can be large; a page of entries reads without it
        .options(defer(CachedResponse.data))
        .where(*conditions)
        .order_by(CachedResponse.created_at.desc(), CachedResponse.id)
        .offset(offset)
        .limit(limit)
    )
    return total, [tuple(row) for row in rows]


def get_cache_entry(
    session: Session, entry_id: uuid.UUID
) -> tuple[CachedResponse, int] | None:
    """1 entry with its data and stored bytes."""
    row = session.execute(
        select(CachedResponse, func.pg_column_size(CachedResponse.data)).where(
            CachedResponse.id == entry_id
        )
    ).first()
    return tuple(row) if row else None


def delete_cache_entry(session: Session, entry_id: uuid.UUID) -> bool:
    """Delete 1 entry; False when it is gone."""
    result = session.execute(
        delete(CachedResponse).where(CachedResponse.id == entry_id)
    )
    session.commit()
    return result.rowcount > 0


def cache_entry_stats(session: Session, fresh_after: datetime) -> dict[str, dict]:
    """Entries, expired entries, and stored bytes per operation."""
    rows = session.execute(
        select(
            CachedResponse.operation,
            func.count(),
            func.count().filter(CachedResponse.created_at <= fresh_after),
            func.sum(func.pg_column_size(CachedResponse.data)),
        ).group_by(CachedResponse.operation)
    )
    return {
        operation: {"entries": entries, "expired": expired, "size_bytes": int(size)}
        for operation, entries, expired, size in rows
    }


def cache_call_counts(session: Session, since: datetime) -> dict[str, dict]:
    """Hits, misses, and ignored lookups per operation, of calls started since."""
    rows = session.execute(
        select(
            Call.operation,
            *(
                func.count().filter(Call.cache_status == status.value)
                for status in (CacheStatus.HIT, CacheStatus.MISS, CacheStatus.IGNORED)
            ),
        )
        .where(Call.started_at >= since, Call.cache_status.is_not(None))
        .group_by(Call.operation)
    )
    return {
        operation: {"hits": hits, "misses": misses, "ignored": ignored}
        for operation, hits, misses, ignored in rows
    }
