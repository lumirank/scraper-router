"""Access key routes; admin session required."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from controllers import access_keys
from core.deps import CurrentUser, DbSession
from routes.responses import errors
from schemas import ApiKeyCreate, ApiKeyCreated, ApiKeyOut, ApiKeyUpdate, FullKey

router = APIRouter()

# The key lists' q filter: text in a key's name or full key, any case
KeySearch = Annotated[
    str | None,
    Query(max_length=200, description="Text in the name or the full key, any case."),
]


@router.post(
    "/admin/api-keys",
    response_model=ApiKeyCreated,
    status_code=status.HTTP_201_CREATED,
    tags=["Access keys"],
    responses=errors(401),
)
def admin_create_api_key(body: ApiKeyCreate, db: DbSession, user: CurrentUser):
    """Create an access key.

    The server picks a random unique key and returns it in full."""
    return access_keys.create(db, body)


@router.get(
    "/admin/api-keys",
    response_model=list[ApiKeyOut],
    tags=["Access keys"],
    responses=errors(401),
)
def admin_list_api_keys(db: DbSession, user: CurrentUser, q: KeySearch = None):
    """List access keys.

    Oldest first, without the full keys. `q` also matches the key prefix."""
    return access_keys.list_keys(db, q)


@router.get(
    "/admin/api-keys/{key_id}/key",
    response_model=FullKey,
    tags=["Access keys"],
    responses=errors(
        401, 404, texts={404: "No such id, or only the key's prefix is stored."}
    ),
)
def admin_show_api_key(
    key_id: uuid.UUID, response: Response, db: DbSession, user: CurrentUser
):
    """Show an access key.

    The full key, sent with `Cache-Control: no-store`."""
    return access_keys.show(db, key_id, response)


@router.patch(
    "/admin/api-keys/{key_id}",
    response_model=ApiKeyOut,
    tags=["Access keys"],
    responses=errors(401, 404),
)
def admin_update_api_key(
    key_id: uuid.UUID, body: ApiKeyUpdate, db: DbSession, user: CurrentUser
):
    """Enable or disable an access key."""
    return access_keys.set_enabled(db, key_id, body.enabled)


@router.delete(
    "/admin/api-keys/{key_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Access keys"],
    responses=errors(401, 404),
)
def admin_delete_api_key(key_id: uuid.UUID, db: DbSession, user: CurrentUser):
    """Delete an access key.

    It stops working at once and cannot come back. A worker key disconnects its
    workers; their running jobs move on. Calls keep the key's name."""
    access_keys.delete(db, key_id)
