"""Dashboard sessions and client key lookup."""

import os
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from core.enums import ApiKeyKind
from db import ApiKey, User
from repos import (
    create_api_key,
    create_auth_session,
    delete_auth_session,
    get_api_key_by_name,
    get_auth_session_user,
    get_user_by_username,
    use_api_key,
)
from utils import (
    hash_token,
    new_api_key,
    new_session_token,
    verify_dummy_password,
    verify_password,
)

# Hours a login lasts before the dashboard asks for the password again
AUTH_SESSION_TTL_HOURS = int(os.getenv("AUTH_SESSION_TTL_HOURS", 168))
# Name of the client key a signed in admin's API calls run under, before the username
ADMIN_KEY_NAME_PREFIX = "admin "


def login(db: Session, username: str, password: str) -> tuple[User, str] | None:
    """The user and a new session token; None for a bad username or password.

    An unknown username costs 1 bcrypt check too."""
    user = get_user_by_username(db, username)
    if user is None:
        verify_dummy_password(password)
        return None
    if not verify_password(password, user.password_hash):
        return None
    token = new_session_token()
    expires = datetime.now(UTC) + session_ttl()
    create_auth_session(db, user.id, hash_token(token), expires)
    return user, token


def session_ttl() -> timedelta:
    return timedelta(hours=AUTH_SESSION_TTL_HOURS)


def logout(db: Session, token: str):
    delete_auth_session(db, hash_token(token))


def session_user(db: Session, token: str | None) -> User | None:
    """The user of a live session token; None without one."""
    if not token:
        return None
    return get_auth_session_user(db, hash_token(token), datetime.now(UTC))


def client_key(
    db: Session, key: str | None, session_token: str | None
) -> ApiKey | None:
    """The enabled client key sent, else the signed in admin's own client key."""
    if key:
        return use_api_key(db, hash_token(key), ApiKeyKind.CLIENT)
    user = session_user(db, session_token)
    return admin_client_key(db, user) if user else None


def admin_client_key(db: Session, user: User) -> ApiKey | None:
    """The admin's own client key, made on first use; None when disabled."""
    name = f"{ADMIN_KEY_NAME_PREFIX}{user.username}"
    api_key = get_api_key_by_name(db, name, ApiKeyKind.CLIENT)
    if api_key is None:
        key, key_prefix = new_api_key(ApiKeyKind.CLIENT)
        api_key = create_api_key(
            db, name, ApiKeyKind.CLIENT, hash_token(key), key_prefix, key=key
        )
    return use_api_key(db, api_key.key_hash, ApiKeyKind.CLIENT)
