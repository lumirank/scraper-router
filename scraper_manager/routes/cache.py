"""Response cache routes; admin session required."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query

from controllers import cache
from core.deps import CurrentUser, DbSession
from core.enums import Operation, Provider
from routes.responses import errors
from schemas import (
    NO_NUL_PATTERN,
    CacheEntryDetail,
    CacheEntryPage,
    CacheInvalidated,
    CacheOut,
    CacheSettingsUpdate,
)

router = APIRouter()


@router.get(
    "/admin/cache", response_model=CacheOut, tags=["Cache"], responses=errors(401)
)
def admin_get_cache(user: CurrentUser, db: DbSession):
    """Get cache settings and stats.

    The TTL, the stored entries and their size, and the hits and misses of the last
    `stats_hours`, in total and per operation."""
    return cache.show(db)


@router.patch(
    "/admin/cache", response_model=CacheOut, tags=["Cache"], responses=errors(401)
)
def admin_update_cache(body: CacheSettingsUpdate, user: CurrentUser, db: DbSession):
    """Set the cache TTL.

    Applies to stored entries at once. 0 turns the cache off; null goes back to
    `CACHE_TTL_SECONDS`."""
    return cache.set_ttl(db, body.ttl_seconds)


@router.delete(
    "/admin/cache",
    response_model=CacheInvalidated,
    tags=["Cache"],
    responses=errors(401),
)
def admin_invalidate_cache(
    user: CurrentUser,
    db: DbSession,
    operation: Annotated[
        Operation | None, Query(description="Only entries of this operation.")
    ] = None,
    provider: Annotated[
        Provider | None, Query(description="Only entries this provider ran.")
    ] = None,
    q: Annotated[
        str | None,
        Query(
            min_length=1,
            pattern=NO_NUL_PATTERN,
            description="Only entries whose URL or search query contains this text, "
            "any case.",
        ),
    ] = None,
    expired: Annotated[
        bool | None,
        Query(description="True: only expired entries. False: only fresh ones."),
    ] = None,
):
    """Invalidate cached replies.

    Deletes the entries that match every filter. With no filter, deletes every
    entry."""
    return cache.invalidate(
        db, operation=operation, provider=provider, text=q, expired=expired
    )


@router.get(
    "/admin/cache/entries",
    response_model=CacheEntryPage,
    tags=["Cache"],
    responses=errors(401),
)
def admin_list_cache_entries(
    user: CurrentUser,
    db: DbSession,
    limit: Annotated[
        int, Query(ge=1, le=500, description="Most entries per page.")
    ] = 50,
    offset: Annotated[
        int, Query(ge=0, description="Matching entries to skip: the page start.")
    ] = 0,
    operation: Annotated[
        Operation | None, Query(description="Only entries of this operation.")
    ] = None,
    provider: Annotated[
        Provider | None, Query(description="Only entries this provider ran.")
    ] = None,
    q: Annotated[
        str | None,
        Query(
            pattern=NO_NUL_PATTERN,
            description="Only entries whose URL or search query contains this text, "
            "any case.",
        ),
    ] = None,
    expired: Annotated[
        bool | None,
        Query(description="True: only expired entries. False: only fresh ones."),
    ] = None,
):
    """List cached replies.

    1 page of the entries that match every filter, newest first, without their
    data."""
    return cache.list_page(
        db,
        limit,
        offset,
        operation=operation,
        provider=provider,
        text=q,
        expired=expired,
    )


@router.get(
    "/admin/cache/entries/{entry_id}",
    response_model=CacheEntryDetail,
    tags=["Cache"],
    responses=errors(401, 404),
)
def admin_get_cache_entry(entry_id: uuid.UUID, user: CurrentUser, db: DbSession):
    """Get a cached reply.

    The entry with the data a cached reply carries."""
    return cache.detail(db, entry_id)


@router.delete(
    "/admin/cache/entries/{entry_id}",
    response_model=CacheInvalidated,
    tags=["Cache"],
    responses=errors(401, 404),
)
def admin_invalidate_cache_entry(entry_id: uuid.UUID, user: CurrentUser, db: DbSession):
    """Invalidate a cached reply.

    Deletes 1 entry; the next request for it runs on a provider again."""
    return cache.invalidate_entry(db, entry_id)
