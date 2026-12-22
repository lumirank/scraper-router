"""Dashboard sign in and sign out."""

import os

from fastapi import HTTPException, Response, status
from sqlalchemy.orm import Session

from core.deps import AUTH_SESSION_COOKIE
from schemas import LoginRequest
from services import auth

# true behind HTTPS, so the browser sends the cookie over TLS only
AUTH_COOKIE_SECURE = os.getenv("AUTH_COOKIE_SECURE", "false").lower() == "true"
# Same reply for an unknown username and a wrong password
AUTH_LOGIN_FAILED_DETAIL = "Wrong username or password"


def login(body: LoginRequest, response: Response, db: Session) -> dict:
    """Check the password, then set the session cookie."""
    signed_in = auth.login(db, body.username, body.password)
    if signed_in is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, AUTH_LOGIN_FAILED_DETAIL)
    user, token = signed_in
    response.set_cookie(
        AUTH_SESSION_COOKIE,
        token,
        max_age=int(auth.session_ttl().total_seconds()),
        httponly=True,
        samesite="lax",
        secure=AUTH_COOKIE_SECURE,
    )
    return {"username": user.username}


def logout(response: Response, db: Session, session_token: str | None):
    """Delete the session, if any, and clear its cookie."""
    if session_token:
        auth.logout(db, session_token)
    response.delete_cookie(AUTH_SESSION_COOKIE)
