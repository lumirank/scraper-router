import uuid
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from db.models import AuthSession, User


def create_user(session: Session, username: str, password_hash: str) -> User:
    """Insert a user; raises IntegrityError when the username exists."""
    user = User(username=username, password_hash=password_hash)
    session.add(user)
    session.commit()
    return user


def get_user_by_username(session: Session, username: str) -> User | None:
    return session.scalar(select(User).where(User.username == username))


def create_auth_session(
    session: Session, user_id: uuid.UUID, token_hash: str, expires_at: datetime
):
    session.add(
        AuthSession(user_id=user_id, token_hash=token_hash, expires_at=expires_at)
    )
    session.commit()


def get_auth_session_user(
    session: Session, token_hash: str, now: datetime
) -> User | None:
    """The user behind an unexpired session, else None."""
    return session.scalar(
        select(User)
        .join(AuthSession, AuthSession.user_id == User.id)
        .where(AuthSession.token_hash == token_hash, AuthSession.expires_at > now)
    )


def delete_auth_session(session: Session, token_hash: str):
    session.execute(delete(AuthSession).where(AuthSession.token_hash == token_hash))
    session.commit()


def delete_expired_auth_sessions(session: Session, now: datetime) -> int:
    """Delete sessions past their expiry; returns how many."""
    result = session.execute(delete(AuthSession).where(AuthSession.expires_at <= now))
    session.commit()
    return result.rowcount
