"""Access keys clients and workers send."""

import uuid

from fastapi import HTTPException, Response, status
from sqlalchemy.orm import Session

from controllers.common import NO_STORE
from repos import (
    create_api_key,
    delete_api_key,
    get_api_key,
    list_api_keys,
    set_api_key_enabled,
)
from schemas import ApiKeyCreate, ApiKeyCreated, ApiKeyOut, FullKey
from services.worker_hub import worker_hub
from utils import hash_token, new_api_key


def create(db: Session, body: ApiKeyCreate) -> ApiKeyCreated:
    key, key_prefix = new_api_key(body.kind)
    api_key = create_api_key(
        db, body.name, body.kind, hash_token(key), key_prefix, key=key
    )
    return ApiKeyCreated(**ApiKeyOut.model_validate(api_key).model_dump(), key=key)


def list_keys(db: Session, q: str | None):
    return list_api_keys(db, q)


def show(db: Session, key_id: uuid.UUID, response: Response) -> FullKey:
    api_key = get_api_key(db, key_id)
    if api_key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "API key not found")
    if api_key.key is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Only the prefix is stored for this key"
        )
    response.headers.update(NO_STORE)
    return FullKey(key=api_key.key)


def set_enabled(db: Session, key_id: uuid.UUID, enabled: bool):
    api_key = set_api_key_enabled(db, key_id, enabled)
    if api_key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "API key not found")
    return api_key


def delete(db: Session, key_id: uuid.UUID):
    """Delete the key; its connected workers are cut off now."""
    worker_ids = delete_api_key(db, key_id)
    if worker_ids is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "API key not found")
    if worker_ids and worker_hub.loop is not None:
        worker_hub.call(worker_hub.disconnect, worker_ids)
