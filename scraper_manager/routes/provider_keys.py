"""Provider key pool routes; admin session required."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from controllers import provider_keys
from core.deps import CurrentUser, DbSession
from core.enums import Provider
from routes.access_keys import KeySearch
from routes.responses import errors
from schemas import (
    FullKey,
    KeyProviderOut,
    ProviderKeyCreate,
    ProviderKeyOut,
    ProviderKeyUpdate,
)

router = APIRouter()


@router.get(
    "/admin/key-providers",
    response_model=list[KeyProviderOut],
    tags=["Provider keys"],
    responses=errors(401),
)
def admin_list_key_providers(user: CurrentUser):
    """List key providers.

    The cloud providers that take keys."""
    return provider_keys.list_providers()


@router.post(
    "/admin/provider-keys",
    response_model=ProviderKeyOut,
    status_code=status.HTTP_201_CREATED,
    tags=["Provider keys"],
    responses=errors(401, 409),
)
def admin_create_provider_key(
    body: ProviderKeyCreate, db: DbSession, user: CurrentUser
):
    """Add a provider key.

    Adds a key to its provider's pool, then checks its credits; a failed check
    shows in `credits_error`."""
    return provider_keys.create(db, body)


@router.get(
    "/admin/provider-keys",
    response_model=list[ProviderKeyOut],
    tags=["Provider keys"],
    responses=errors(401),
)
def admin_list_provider_keys(
    db: DbSession,
    user: CurrentUser,
    q: KeySearch = None,
    provider: Annotated[
        Provider | None, Query(description="Only keys of this cloud provider.")
    ] = None,
):
    """List provider keys.

    Keys with their stats and the last 4 characters of each key; `provider`
    keeps the keys of 1 provider."""
    return provider_keys.list_keys(db, q, provider)


@router.post(
    "/admin/provider-keys/check-credits",
    response_model=list[ProviderKeyOut],
    tags=["Provider keys"],
    responses=errors(401),
)
def admin_check_credits(db: DbSession, user: CurrentUser):
    """Check credits.

    Asks each key's provider for its credits now, then lists the keys. A
    failed check keeps the last numbers and sets `credits_error`."""
    return provider_keys.check_credits(db)


@router.get(
    "/admin/provider-keys/{key_id}/key",
    response_model=FullKey,
    tags=["Provider keys"],
    responses=errors(401, 404),
)
def admin_show_provider_key(
    key_id: uuid.UUID, response: Response, db: DbSession, user: CurrentUser
):
    """Show a provider key.

    The full key, sent with `Cache-Control: no-store`."""
    return provider_keys.show(db, key_id, response)


@router.patch(
    "/admin/provider-keys/{key_id}",
    response_model=ProviderKeyOut,
    tags=["Provider keys"],
    responses=errors(401, 404),
)
def admin_update_provider_key(
    key_id: uuid.UUID, body: ProviderKeyUpdate, db: DbSession, user: CurrentUser
):
    """Update a provider key.

    Changes only the fields sent; a null `credit_limit` removes the limit."""
    return provider_keys.update(db, key_id, body)


@router.delete(
    "/admin/provider-keys/{key_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Provider keys"],
    responses=errors(401, 404),
)
def admin_delete_provider_key(key_id: uuid.UUID, db: DbSession, user: CurrentUser):
    """Delete a provider key.

    It leaves its pool at once; a call that runs on it now finishes. A crawl it
    started can no longer be polled or cancelled. Calls keep the key's name."""
    provider_keys.delete(db, key_id)
