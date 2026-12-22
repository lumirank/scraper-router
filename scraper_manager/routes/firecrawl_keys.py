"""Firecrawl key pool routes; admin session required."""

import uuid

from fastapi import APIRouter, Response, status

from controllers import firecrawl_keys
from core.deps import CurrentUser, DbSession
from routes.access_keys import KeySearch
from routes.responses import errors
from schemas import FirecrawlKeyCreate, FirecrawlKeyOut, FirecrawlKeyUpdate, FullKey

router = APIRouter()


@router.post(
    "/admin/firecrawl-keys",
    response_model=FirecrawlKeyOut,
    status_code=status.HTTP_201_CREATED,
    tags=["Firecrawl keys"],
    responses=errors(401, 409),
)
def admin_create_firecrawl_key(
    body: FirecrawlKeyCreate, db: DbSession, user: CurrentUser
):
    """Add a Firecrawl key.

    Adds a key to the pool outside `FIRECRAWL_API_KEYS`, then checks its
    credits; a failed check shows in `credits_error`."""
    return firecrawl_keys.create(db, body)


@router.get(
    "/admin/firecrawl-keys",
    response_model=list[FirecrawlKeyOut],
    tags=["Firecrawl keys"],
    responses=errors(401),
)
def admin_list_firecrawl_keys(db: DbSession, user: CurrentUser, q: KeySearch = None):
    """List Firecrawl keys.

    Pool keys with their stats and the last 4 characters of each key."""
    return firecrawl_keys.list_keys(db, q)


@router.post(
    "/admin/firecrawl-keys/check-credits",
    response_model=list[FirecrawlKeyOut],
    tags=["Firecrawl keys"],
    responses=errors(401),
)
def admin_check_firecrawl_credits(db: DbSession, user: CurrentUser):
    """Check Firecrawl credits.

    Asks Firecrawl for every pool key's credits now, then lists the keys. A
    failed check keeps the last numbers and sets `credits_error`."""
    return firecrawl_keys.check_credits(db)


@router.get(
    "/admin/firecrawl-keys/{key_id}/key",
    response_model=FullKey,
    tags=["Firecrawl keys"],
    responses=errors(401, 404),
)
def admin_show_firecrawl_key(
    key_id: uuid.UUID, response: Response, db: DbSession, user: CurrentUser
):
    """Show a Firecrawl key.

    The full key, sent with `Cache-Control: no-store`."""
    return firecrawl_keys.show(db, key_id, response)


@router.patch(
    "/admin/firecrawl-keys/{key_id}",
    response_model=FirecrawlKeyOut,
    tags=["Firecrawl keys"],
    responses=errors(401, 404),
)
def admin_update_firecrawl_key(
    key_id: uuid.UUID, body: FirecrawlKeyUpdate, db: DbSession, user: CurrentUser
):
    """Enable or disable a Firecrawl key."""
    return firecrawl_keys.set_enabled(db, key_id, body.enabled)
