"""Dashboard login routes."""

from fastapi import APIRouter, Response, status

from controllers import auth
from core.deps import CurrentUser, DbSession, SessionCookie
from routes.responses import errors
from schemas import LoginRequest, UserOut

router = APIRouter()


@router.post(
    "/auth/login",
    response_model=UserOut,
    tags=["Auth"],
    responses=errors(401, texts={401: "Wrong username or password."}),
)
def login(body: LoginRequest, response: Response, db: DbSession):
    """Sign in.

    Check the password and set the `scraper_manager_session` cookie, HttpOnly and
    `SameSite=lax`. The cookie lasts `AUTH_SESSION_TTL_HOURS`. An unknown username and
    a wrong password get the same reply."""
    return auth.login(body, response, db)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT, tags=["Auth"])
def logout(response: Response, db: DbSession, session_token: SessionCookie = None):
    """Sign out.

    Delete the session and clear its cookie. Answers 204 without a session too."""
    auth.logout(response, db, session_token)


@router.get("/admin/me", response_model=UserOut, tags=["Auth"], responses=errors(401))
def admin_me(user: CurrentUser):
    """Get the signed in user.

    The dashboard calls it to check its session."""
    return {"username": user.username}
