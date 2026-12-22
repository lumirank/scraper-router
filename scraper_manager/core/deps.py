"""FastAPI dependencies: database session, signed in user, client key."""

from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from db import ApiKey, User, get_session
from services import auth

# Cookie that carries the session token
AUTH_SESSION_COOKIE = "scraper_manager_session"

DbSession = Annotated[Session, Depends(get_session)]
SessionCookie = Annotated[str | None, Cookie(alias=AUTH_SESSION_COOKIE)]
# Shows Authorize buttons for X-API-Key and Bearer in /docs
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)
ApiKeyValue = Annotated[str | None, Depends(api_key_header)]
bearer_header = HTTPBearer(auto_error=False)
BearerValue = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_header)]


def require_user(db: DbSession, session_token: SessionCookie = None) -> User:
    """The signed in user, else 401."""
    user = auth.session_user(db, session_token)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    return user


CurrentUser = Annotated[User, Depends(require_user)]


def client_key_or_none(
    db: DbSession,
    key: ApiKeyValue,
    bearer: BearerValue,
    session_token: SessionCookie = None,
) -> ApiKey | None:
    """The enabled client key from X-API-Key or Bearer, else the signed in admin's."""
    return auth.client_key(
        db, key or (bearer.credentials if bearer else None), session_token
    )


def require_client_key(
    api_key: Annotated[ApiKey | None, Depends(client_key_or_none)],
) -> ApiKey:
    """The enabled client key, else 401."""
    if api_key is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid API key")
    return api_key


ClientKey = Annotated[ApiKey, Depends(require_client_key)]
# The scraper routes answer a bad key themselves, in their own error shape
ClientKeyOrNone = Annotated[ApiKey | None, Depends(client_key_or_none)]
