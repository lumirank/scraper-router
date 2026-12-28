"""The response cache: its TTL, stats, entries, and invalidation."""

import uuid
from datetime import datetime

from pydantic import ConfigDict, Field

from core.enums import Operation, Provider
from schemas.common import DocModel

# Longest cache TTL: 30 days
CACHE_TTL_MAX_SECONDS = 30 * 24 * 3600


class CacheSettingsUpdate(DocModel):
    """The cache settings to store; unknown fields get 422."""

    model_config = ConfigDict(extra="forbid")

    ttl_seconds: int | None = Field(ge=0, le=CACHE_TTL_MAX_SECONDS, examples=[3600])
    """How long a cached reply stays fresh. 0 turns the cache off. Null goes back to
    `CACHE_TTL_SECONDS`. Applies to stored entries at once."""


class CacheCounts(DocModel):
    """What the cache holds, and how often calls used it."""

    entries: int
    """Stored replies, expired ones included."""
    expired: int
    """Entries older than the TTL; an hourly cleanup deletes them."""
    size_bytes: int
    """Bytes the entries' data takes in Postgres, compressed."""
    hits: int
    """Calls the cache answered in the last `stats_hours`."""
    misses: int
    """Calls with no fresh entry in the last `stats_hours`."""
    ignored: int
    """Calls with `ignore_cache` in the last `stats_hours`."""


class CacheOperationStats(CacheCounts):
    """The cache of 1 operation."""

    operation: Operation
    """`scrape`, `map`, or `search`."""


class CacheOut(CacheCounts):
    """The cache settings and stats."""

    ttl_seconds: int
    """How long a cached reply stays fresh; 0: the cache is off."""
    default_ttl_seconds: int
    """`CACHE_TTL_SECONDS`, the TTL until an admin sets one."""
    max_ttl_seconds: int
    """The longest TTL the server takes."""
    stats_hours: int
    """Window of `hits`, `misses`, and `ignored`."""
    operations: list[CacheOperationStats]
    """The same counts per operation."""


class CacheEntryOut(DocModel):
    """1 cached reply, without its data."""

    id: uuid.UUID
    """The entry's id."""
    operation: Operation
    """`scrape`, `map`, or `search`."""
    provider: Provider
    """The provider that ran it."""
    url: str
    """The `url` from the request body, or the `query` of a search."""
    size_bytes: int
    """Bytes its data takes in Postgres, compressed."""
    created_at: datetime
    """When the provider gave the data."""
    expires_at: datetime
    """When it stops being fresh, by the TTL now."""
    expired: bool
    """True once it is older than the TTL."""


class CacheEntryDetail(CacheEntryOut):
    """1 cached reply with its data."""

    data: dict
    """The `data` a cached reply carries."""


class CacheEntryPage(DocModel):
    """1 page of the cache entries that match the filters."""

    total: int
    """Entries that match the filters, on every page."""
    offset: int
    """Matching entries skipped before this page."""
    limit: int
    """Most entries on this page."""
    entries: list[CacheEntryOut]
    """This page's entries, newest first."""


class CacheInvalidated(DocModel):
    """The result of an invalidation."""

    deleted: int
    """Entries deleted."""
