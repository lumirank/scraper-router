"""The Firecrawl API key pool."""

import uuid

from fastapi import HTTPException, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from controllers.common import NO_STORE
from repos import (
    create_firecrawl_key,
    get_firecrawl_key,
    get_firecrawl_key_by_value,
    list_firecrawl_keys,
    set_firecrawl_key_enabled,
)
from schemas import FirecrawlKeyCreate, FirecrawlKeyOut, FullKey
from services.credits import check_key_credits


def create(db: Session, body: FirecrawlKeyCreate) -> FirecrawlKeyOut:
    """Add the key, then check its credits; 409 when the pool holds it."""
    try:
        firecrawl_key = create_firecrawl_key(db, body.name, body.api_key)
    except IntegrityError:
        db.rollback()
        existing = get_firecrawl_key_by_value(db, body.api_key)
        name = f" as {existing.name}" if existing else ""
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Firecrawl key already added{name}"
        )
    check_key_credits(db, [firecrawl_key])
    db.refresh(firecrawl_key)
    return FirecrawlKeyOut.from_row(firecrawl_key)


def list_keys(db: Session, q: str | None) -> list[FirecrawlKeyOut]:
    return [FirecrawlKeyOut.from_row(row) for row in list_firecrawl_keys(db, q)]


def check_credits(db: Session) -> list[FirecrawlKeyOut]:
    keys = list_firecrawl_keys(db)
    check_key_credits(db, keys)
    for key in keys:
        db.refresh(key)
    return [FirecrawlKeyOut.from_row(key) for key in keys]


def show(db: Session, key_id: uuid.UUID, response: Response) -> FullKey:
    firecrawl_key = get_firecrawl_key(db, key_id)
    if firecrawl_key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Firecrawl key not found")
    response.headers.update(NO_STORE)
    return FullKey(key=firecrawl_key.api_key)


def set_enabled(db: Session, key_id: uuid.UUID, enabled: bool) -> FirecrawlKeyOut:
    firecrawl_key = set_firecrawl_key_enabled(db, key_id, enabled)
    if firecrawl_key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Firecrawl key not found")
    return FirecrawlKeyOut.from_row(firecrawl_key)
