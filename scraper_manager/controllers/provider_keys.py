"""Keys of the cloud providers."""

import uuid

from fastapi import HTTPException, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from controllers.common import NO_STORE
from core.enums import Provider
from providers import key_pools
from repos import (
    create_provider_key,
    delete_provider_key,
    get_provider_key,
    get_provider_key_by_value,
    list_provider_keys,
    update_provider_key,
)
from schemas import (
    FullKey,
    KeyProviderOut,
    ProviderKeyCreate,
    ProviderKeyOut,
    ProviderKeyUpdate,
)
from services.credits import check_key_credits


def create(db: Session, body: ProviderKeyCreate) -> ProviderKeyOut:
    """Add the key, then check its credits; 409 when the pool holds it."""
    try:
        provider_key = create_provider_key(
            db,
            body.provider,
            body.name,
            body.api_key,
            body.credit_limit,
            body.limit_period,
        )
    except IntegrityError:
        db.rollback()
        existing = get_provider_key_by_value(db, body.provider, body.api_key)
        name = f" as {existing.name}" if existing else ""
        raise HTTPException(status.HTTP_409_CONFLICT, f"Key already added{name}")
    check_key_credits(db, [provider_key])
    db.refresh(provider_key)
    return ProviderKeyOut.from_row(provider_key)


def list_providers() -> list[KeyProviderOut]:
    return [
        KeyProviderOut(
            provider=name,
            label=pool.label,
            key_example=pool.key_example,
            checks_credits=pool.credit_usage is not None,
            credit_unit=pool.credit_unit,
        )
        for name, pool in key_pools().items()
    ]


def list_keys(
    db: Session, q: str | None, provider: Provider | None
) -> list[ProviderKeyOut]:
    return [ProviderKeyOut.from_row(row) for row in list_provider_keys(db, q, provider)]


def check_credits(db: Session) -> list[ProviderKeyOut]:
    keys = list_provider_keys(db)
    check_key_credits(db, keys)
    for key in keys:
        db.refresh(key)
    return [ProviderKeyOut.from_row(key) for key in keys]


def show(db: Session, key_id: uuid.UUID, response: Response) -> FullKey:
    provider_key = get_provider_key(db, key_id)
    if provider_key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Provider key not found")
    response.headers.update(NO_STORE)
    return FullKey(key=provider_key.api_key)


def update(db: Session, key_id: uuid.UUID, body: ProviderKeyUpdate) -> ProviderKeyOut:
    """Change the fields the body sets; a null credit_limit removes the limit."""
    changes = body.model_dump(exclude_unset=True)
    provider_key = update_provider_key(db, key_id, changes)
    if provider_key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Provider key not found")
    return ProviderKeyOut.from_row(provider_key)


def delete(db: Session, key_id: uuid.UUID):
    if not delete_provider_key(db, key_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Provider key not found")
