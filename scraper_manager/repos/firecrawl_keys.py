import uuid
from datetime import datetime

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from db.models import FirecrawlKey


def create_firecrawl_key(session: Session, name: str, api_key: str) -> FirecrawlKey:
    """Insert a key; raises IntegrityError when the key exists."""
    firecrawl_key = FirecrawlKey(name=name, api_key=api_key)
    session.add(firecrawl_key)
    session.commit()
    return firecrawl_key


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
        update(FirecrawlKey)
        .where(FirecrawlKey.id == key_id)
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
        update(FirecrawlKey)
        .where(FirecrawlKey.id == key_id)
        .values(credits_checked_at=checked_at, credits_error=error.replace("\x00", ""))
    )
    session.commit()


def list_firecrawl_keys(
    session: Session, text: str | None = None
) -> list[FirecrawlKey]:
    """Oldest first; text keeps keys whose name or full key holds it, any case."""
    query = select(FirecrawlKey).order_by(FirecrawlKey.created_at)
    if text:
        query = query.where(
            FirecrawlKey.name.icontains(text, autoescape=True)
            | FirecrawlKey.api_key.icontains(text, autoescape=True)
        )
    return list(session.scalars(query))


def get_firecrawl_key(session: Session, key_id: uuid.UUID) -> FirecrawlKey | None:
    return session.get(FirecrawlKey, key_id)


def get_firecrawl_key_by_value(session: Session, api_key: str) -> FirecrawlKey | None:
    return session.scalar(select(FirecrawlKey).where(FirecrawlKey.api_key == api_key))


def set_firecrawl_key_enabled(
    session: Session, key_id: uuid.UUID, enabled: bool
) -> FirecrawlKey | None:
    """The updated key, or None when the id is unknown."""
    firecrawl_key = session.get(FirecrawlKey, key_id)
    if firecrawl_key is None:
        return None
    firecrawl_key.enabled = enabled
    session.commit()
    return firecrawl_key


def take_firecrawl_key(
    session: Session, now: datetime
) -> tuple[uuid.UUID, str, str] | None:
    """Id, name, and key of the free key used longest ago, stamped as used.

    The row lock lasts until the stamp commits, so 2 picks at once get different keys."""
    firecrawl_key = session.scalar(
        select(FirecrawlKey)
        .where(
            FirecrawlKey.enabled,
            or_(FirecrawlKey.sleep_until.is_(None), FirecrawlKey.sleep_until <= now),
            or_(FirecrawlKey.spent_until.is_(None), FirecrawlKey.spent_until <= now),
        )
        .order_by(
            FirecrawlKey.last_used_at.asc().nulls_first(), FirecrawlKey.created_at
        )
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if firecrawl_key is None:
        session.rollback()
        return None
    firecrawl_key.last_used_at = now
    firecrawl_key.calls += 1
    session.commit()
    return firecrawl_key.id, firecrawl_key.name, firecrawl_key.api_key


def firecrawl_pool_state(
    session: Session, now: datetime
) -> tuple[int, int, datetime | None]:
    """Enabled keys, spent keys among them, and the earliest wake of a sleeping key."""
    spent = FirecrawlKey.spent_until > now
    enabled_count, spent_count = session.execute(
        select(
            func.count(),
            func.count().filter(spent),
        ).where(FirecrawlKey.enabled)
    ).one()
    next_wake = session.scalar(
        select(func.min(FirecrawlKey.sleep_until)).where(
            FirecrawlKey.enabled,
            FirecrawlKey.sleep_until > now,
            or_(FirecrawlKey.spent_until.is_(None), ~spent),
        )
    )
    return enabled_count, spent_count, next_wake


def sleep_firecrawl_key(
    session: Session, key_id: uuid.UUID, until: datetime, error: str
):
    _mark_failed(session, key_id, error, sleep_until=until)


def spend_firecrawl_key(
    session: Session, key_id: uuid.UUID, until: datetime, error: str
):
    _mark_failed(session, key_id, error, spent_until=until)


def record_firecrawl_key_failure(session: Session, key_id: uuid.UUID, error: str):
    _mark_failed(session, key_id, error)


def _mark_failed(session: Session, key_id: uuid.UUID, error: str, **values):
    session.execute(
        update(FirecrawlKey)
        .where(FirecrawlKey.id == key_id)
        .values(failures=FirecrawlKey.failures + 1, last_error=error, **values)
    )
    session.commit()


def sync_env_firecrawl_keys(session: Session, keys: list[str]) -> tuple[int, int]:
    """Make the env list the enabled env keys; returns (added, disabled).

    Listed keys are enabled, new ones added; env keys no longer listed are disabled."""
    existing = {
        row.api_key: row
        for row in session.scalars(
            select(FirecrawlKey).where(
                or_(FirecrawlKey.api_key.in_(keys), FirecrawlKey.from_env)
            )
        )
    }
    added = 0
    for key in keys:
        row = existing.get(key)
        if row is None:
            session.add(
                FirecrawlKey(name=f"env ...{key[-4:]}", api_key=key, from_env=True)
            )
            added += 1
        else:
            row.from_env = True
            row.enabled = True
    disabled = 0
    for key, row in existing.items():
        if row.from_env and key not in keys and row.enabled:
            row.enabled = False
            disabled += 1
    session.commit()
    return added, disabled
