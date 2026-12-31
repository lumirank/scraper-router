import uuid
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from db.models import ApiKey, Worker


def create_api_key(
    session: Session,
    name: str,
    kind: str,
    key_hash: str,
    key_prefix: str,
    key: str | None = None,
) -> ApiKey:
    api_key = ApiKey(
        name=name, kind=kind, key_hash=key_hash, key_prefix=key_prefix, key=key
    )
    session.add(api_key)
    session.commit()
    return api_key


def list_api_keys(session: Session, text: str | None = None) -> list[ApiKey]:
    """Oldest first; text keeps keys whose name, full key, or prefix holds it, any case."""
    query = (
        select(ApiKey).where(ApiKey.deleted_at.is_(None)).order_by(ApiKey.created_at)
    )
    if text:
        query = query.where(
            ApiKey.name.icontains(text, autoescape=True)
            | ApiKey.key.icontains(text, autoescape=True)
            | ApiKey.key_prefix.icontains(text, autoescape=True)
        )
    return list(session.scalars(query))


def get_api_key(session: Session, key_id: uuid.UUID) -> ApiKey | None:
    """The key; None for an unknown or deleted one."""
    api_key = session.get(ApiKey, key_id)
    return api_key if api_key and api_key.deleted_at is None else None


def get_api_key_by_name(session: Session, name: str, kind: str) -> ApiKey | None:
    """The oldest key of this kind with this name, enabled or not."""
    return session.scalar(
        select(ApiKey)
        .where(ApiKey.name == name, ApiKey.kind == kind, ApiKey.deleted_at.is_(None))
        .order_by(ApiKey.created_at)
        .limit(1)
    )


def set_api_key_enabled(
    session: Session, key_id: uuid.UUID, enabled: bool
) -> ApiKey | None:
    """The updated key, or None when the id is unknown."""
    api_key = get_api_key(session, key_id)
    if api_key is None:
        return None
    api_key.enabled = enabled
    session.commit()
    return api_key


def delete_api_key(session: Session, key_id: uuid.UUID) -> list[uuid.UUID] | None:
    """Erase the key's secret and hide it; returns its workers, None when not found.

    The row stays: calls, crawls, and workers point at it."""
    api_key = get_api_key(session, key_id)
    if api_key is None:
        return None
    api_key.enabled = False
    api_key.key = None
    # Unique, and no key hashes to it
    api_key.key_hash = f"deleted:{key_id.hex}"
    api_key.deleted_at = datetime.now(UTC)
    worker_ids = list(
        session.scalars(select(Worker.id).where(Worker.api_key_id == key_id))
    )
    # Its workers leave the lists too, so no proxy counts them
    session.execute(
        update(Worker)
        .where(Worker.api_key_id == key_id)
        .values(proxy_id=None, proxy_state=None, proxy_error=None)
    )
    session.commit()
    return worker_ids


def use_api_key(session: Session, key_hash: str, kind: str) -> ApiKey | None:
    """The enabled key of this kind with this hash, stamped as used; else None."""
    api_key = session.scalar(
        select(ApiKey).where(
            ApiKey.key_hash == key_hash, ApiKey.kind == kind, ApiKey.enabled
        )
    )
    if api_key is None:
        return None
    api_key.last_used_at = datetime.now(UTC)
    session.commit()
    return api_key
