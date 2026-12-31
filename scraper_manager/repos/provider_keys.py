import uuid
from datetime import UTC, datetime

from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.orm import Session

from core.enums import LimitPeriod
from db.models import ProviderKey


def month_start(now: datetime) -> datetime:
    """The first of now's month, 00:00 UTC, when monthly limits start again."""
    return now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _period_over(now: datetime):
    """SQL: the key's spending is from an earlier month, so it no longer counts."""
    return and_(
        ProviderKey.limit_period == LimitPeriod.MONTHLY.value,
        ProviderKey.credits_used_since < month_start(now),
    )


def _at_limit(now: datetime):
    """SQL: the key reached its credit limit in the current period; never null."""
    return and_(
        ProviderKey.credit_limit.is_not(None),
        ProviderKey.credits_used >= func.coalesce(ProviderKey.credit_limit, 0),
        ~_period_over(now),
    )


def _spend(amount, now: datetime) -> dict:
    """Column values that add amount to the key's spending; a new month starts at 0."""
    over = _period_over(now)
    return {
        "credits_used": case((over, 0), else_=ProviderKey.credits_used) + amount,
        "credits_used_since": case(
            (over, month_start(now)), else_=ProviderKey.credits_used_since
        ),
    }


def create_provider_key(
    session: Session,
    provider: str,
    name: str,
    api_key: str,
    credit_limit: float | None = None,
    limit_period: str = LimitPeriod.MONTHLY.value,
) -> ProviderKey:
    """Insert a key; raises IntegrityError when the provider has it already."""
    provider_key = ProviderKey(
        provider=provider,
        name=name,
        api_key=api_key,
        credit_limit=credit_limit,
        limit_period=limit_period,
    )
    session.add(provider_key)
    session.commit()
    return provider_key


def record_key_credits(
    session: Session,
    key_id: uuid.UUID,
    remaining: float,
    plan: float | None,
    period_end: datetime | None,
    checked_at: datetime,
    count_drop: bool,
):
    """Store a good credit check; clears the last check error.

    count_drop: a lower balance than at the last check counts as spending."""
    spending = {}
    if count_drop:
        drop = func.greatest(
            func.coalesce(ProviderKey.credits_remaining, remaining) - remaining, 0
        )
        spending = _spend(drop, checked_at)
    session.execute(
        update(ProviderKey)
        .where(ProviderKey.id == key_id)
        .values(
            credits_remaining=remaining,
            plan_credits=plan,
            billing_period_end=period_end,
            credits_checked_at=checked_at,
            credits_error=None,
            **spending,
        )
    )
    session.commit()


def record_key_spend(session: Session, key_id: uuid.UUID, amount: float, now: datetime):
    """Add what 1 call cost to the key's spending."""
    session.execute(
        update(ProviderKey)
        .where(ProviderKey.id == key_id)
        .values(**_spend(amount, now))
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
    query = (
        select(ProviderKey)
        .where(ProviderKey.deleted_at.is_(None))
        .order_by(ProviderKey.created_at)
    )
    if provider:
        query = query.where(ProviderKey.provider == provider)
    if text:
        query = query.where(
            ProviderKey.name.icontains(text, autoescape=True)
            | ProviderKey.api_key.icontains(text, autoescape=True)
        )
    return list(session.scalars(query))


def get_provider_key(session: Session, key_id: uuid.UUID) -> ProviderKey | None:
    """The key; None for an unknown or deleted one."""
    provider_key = session.get(ProviderKey, key_id)
    return provider_key if provider_key and provider_key.deleted_at is None else None


def get_provider_key_by_value(
    session: Session, provider: str, api_key: str
) -> ProviderKey | None:
    return session.scalar(
        select(ProviderKey).where(
            ProviderKey.provider == provider, ProviderKey.api_key == api_key
        )
    )


def update_provider_key(
    session: Session, key_id: uuid.UUID, changes: dict
) -> ProviderKey | None:
    """The updated key, or None when the id is unknown."""
    provider_key = get_provider_key(session, key_id)
    if provider_key is None:
        return None
    for name, value in changes.items():
        setattr(provider_key, name, value)
    session.commit()
    return provider_key


def delete_provider_key(session: Session, key_id: uuid.UUID) -> bool:
    """Erase the key's secret and hide it; False when not found.

    The row stays: a call that runs on the key now still writes its id."""
    provider_key = get_provider_key(session, key_id)
    if provider_key is None:
        return False
    provider_key.enabled = False
    # Unique per provider; the same key can join the pool again
    provider_key.api_key = f"deleted:{key_id.hex}"
    provider_key.deleted_at = datetime.now(UTC)
    session.commit()
    return True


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
            ~_at_limit(now),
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
    """The provider's enabled keys, those spent or at their limit, and the earliest
    wake of a sleeping key."""
    resting = and_(ProviderKey.spent_until.is_not(None), ProviderKey.spent_until > now)
    spent = or_(resting, _at_limit(now))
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
            ~spent,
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
