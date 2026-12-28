from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from db.models import Setting


def get_setting(session: Session, name: str):
    """The value an admin set; None when none did."""
    return session.scalar(select(Setting.value).where(Setting.name == name))


def set_setting(session: Session, name: str, value):
    """Store a value; None deletes it, so the env default applies again."""
    if value is None:
        session.execute(delete(Setting).where(Setting.name == name))
    else:
        now = datetime.now(UTC)
        session.execute(
            insert(Setting)
            .values(name=name, value=value, updated_at=now)
            .on_conflict_do_update(
                constraint="uq_settings_name",
                set_={"value": value, "updated_at": now},
            )
        )
    session.commit()
