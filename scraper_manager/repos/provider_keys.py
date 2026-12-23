import uuid
from datetime import datetime

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from db.models import ProviderKey


def create_provider_key(
    session: Session, provider: str, name: str, api_key: str
) -> ProviderKey:
    """Insert a key; raises IntegrityError when the provider has it already."""
    provider_key = ProviderKey(provider=provider, name=name, api_key=api_key)
    session.add(provider_key)
    session.commit()
    return provider_key


def record_key_credits(
    session: Session,
    key_id: uuid.UUID,
    remaining: int,
    plan: int | None,
    period_end: datetime | None,
    checked_at: datetime,
):
    """Store a good credit check; clears the last check error."""
    session.execute(
        update(ProviderKey)
        .where(ProviderKey.id == key_id)
        .values(
            credits_remaining=remaining,
            plan_credits=plan,
            billing_period_end=period_end,
            credits_checked_at=checked_at,
            credits_error=None,
        )
    )
    session.commit()


def record_key_credit_error(
    session: Session, key_id: uuid.UUID, error: str, checked_at: datetime
):
    """Store a failed credit check; the last good numbers stay."""
    session.execute(
        update(ProviderKey)
        .where(ProviderKey.id == key_id)
        .values(credits_checked_at=checked_at, credits_error=error.replace("\x00", ""))
    )
    session.commit()


def list_provider_keys(
    session: Session, text: str | None = None, provider: str | None = None
) -> list[ProviderKey]:
    """Oldest first; text keeps keys whose name or full key holds it, any case."""
    query = select(ProviderKey).order_by(ProviderKey.created_at)
    if provider:
        query = query.where(ProviderKey.provider == provider)
    if text:
        query = query.where(
            ProviderKey.name.icontains(text, autoescape=True)
            | ProviderKey.api_key.icontains(text, autoescape=True)
        )
    return list(session.scalars(query))


def get_provider_key(session: Session, key_id: uuid.UUID) -> ProviderKey | None:
    return session.get(ProviderKey, key_id)


def get_provider_key_by_value(
    session: Session, provider: str, api_key: str
) -> ProviderKey | None:
    return session.scalar(
        select(ProviderKey).where(
            ProviderKey.provider == provider, ProviderKey.api_key == api_key
        )
    )


def set_provider_key_enabled(
    session: Session, key_id: uuid.UUID, enabled: bool
) -> ProviderKey | None:
    """The updated key, or None when the id is unknown."""
    provider_key = session.get(ProviderKey, key_id)
    if provider_key is None:
        return None
    provider_key.enabled = enabled
    session.commit()
    return provider_key


def take_provider_key(
    session: Session, provider: str, now: datetime
) -> tuple[uuid.UUID, str, str] | None:
    """Id, name, and key of the provider's free key used longest ago, stamped as used.

    The row lock lasts until the stamp commits, so 2 picks at once get different keys."""
    provider_key = session.scalar(
        select(ProviderKey)
        .where(
            ProviderKey.provider == provider,
            ProviderKey.enabled,
            or_(ProviderKey.sleep_until.is_(None), ProviderKey.sleep_until <= now),
            or_(ProviderKey.spent_until.is_(None), ProviderKey.spent_until <= now),
        )
        .order_by(ProviderKey.last_used_at.asc().nulls_first(), ProviderKey.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if provider_key is None:
        session.rollback()
        return None
    provider_key.last_used_at = now
    provider_key.calls += 1
    session.commit()
    return provider_key.id, provider_key.name, provider_key.api_key


def provider_pool_state(
    session: Session, provider: str, now: datetime
) -> tuple[int, int, datetime | None]:
    """The provider's enabled keys, spent keys among them, and the earliest wake of a sleeping key."""
    spent = ProviderKey.spent_until > now
    enabled_count, spent_count = session.execute(
        select(
            func.count(),
            func.count().filter(spent),
        ).where(ProviderKey.provider == provider, ProviderKey.enabled)
    ).one()
    next_wake = session.scalar(
        select(func.min(ProviderKey.sleep_until)).where(
            ProviderKey.provider == provider,
            ProviderKey.enabled,
            ProviderKey.sleep_until > now,
            or_(ProviderKey.spent_until.is_(None), ~spent),
        )
    )
    return enabled_count, spent_count, next_wake


def sleep_provider_key(
    session: Session, key_id: uuid.UUID, until: datetime, error: str
):
    _mark_failed(session, key_id, error, sleep_until=until)


def spend_provider_key(
    session: Session, key_id: uuid.UUID, until: datetime, error: str
):
    _mark_failed(session, key_id, error, spent_until=until)


def record_provider_key_failure(session: Session, key_id: uuid.UUID, error: str):
    _mark_failed(session, key_id, error)


def _mark_failed(session: Session, key_id: uuid.UUID, error: str, **values):
    session.execute(
        update(ProviderKey)
        .where(ProviderKey.id == key_id)
        .values(failures=ProviderKey.failures + 1, last_error=error, **values)
    )
    session.commit()
