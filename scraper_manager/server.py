import asyncio
import contextlib
import json
import os
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

from fastapi import (
    Cookie,
    Depends,
    FastAPI,
    HTTPException,
    Query,
    Response,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from api_docs import DOCS_DIR, build_openapi
from db import (
    KEY_NAME_MAX_LENGTH,
    WORKER_NAME_MAX_LENGTH,
    ApiKey,
    Crawl,
    FirecrawlKey,
    SessionLocal,
    User,
    call_counts,
    call_stats,
    create_api_key,
    create_auth_session,
    create_crawl_job,
    create_firecrawl_key,
    database_ready,
    delete_auth_session,
    delete_expired_auth_sessions,
    delete_old_call_payloads,
    fail_unfinished_calls,
    finish_call,
    get_api_key,
    get_api_key_by_name,
    get_auth_session_user,
    get_call,
    get_client_crawl_job,
    get_firecrawl_key,
    get_firecrawl_key_by_value,
    get_session,
    get_user_by_username,
    list_api_keys,
    list_calls,
    list_firecrawl_keys,
    list_workers,
    record_firecrawl_key_failure,
    record_key_credit_error,
    record_key_credits,
    record_worker_result,
    set_all_workers_offline,
    set_api_key_enabled,
    set_crawl_job_status,
    set_firecrawl_key_enabled,
    set_worker_enabled,
    set_worker_offline,
    set_worker_online,
    start_call,
    touch_calls,
    update_call,
    use_api_key,
)
from schemas import (
    ApiError,
    ApiKeyCreate,
    ApiKeyCreated,
    ApiKeyOut,
    ApiKeyUpdate,
    CallCountsOut,
    CallDetail,
    CallOperation,
    CallOut,
    CallPage,
    CallServedBy,
    CallStatus,
    ClientOut,
    CrawlCancelled,
    CrawlRequest,
    CrawlStarted,
    CrawlStatusResult,
    DocModel,
    ErrorReply,
    FirecrawlKeyCreate,
    FirecrawlKeyOut,
    FirecrawlKeyUpdate,
    FullKey,
    Health,
    KeyAttemptOut,
    LoginRequest,
    MapRequest,
    MapResult,
    Provider,
    ScrapeRequest,
    ScrapeResult,
    SearchRequest,
    SearchResult,
    StatsOut,
    UserOut,
    WorkerAttemptOut,
    WorkerJobOut,
    WorkerJobSend,
    WorkerOut,
    WorkerUpdate,
)
from utils import (
    firecrawl_client,
    get_logger,
    hash_token,
    new_api_key,
    new_session_token,
    verify_dummy_password,
    verify_password,
)
from utils.active_calls import active_calls
from utils.crawl4ai_fields import read_scrape as read_crawl4ai_scrape
from utils.crawl4ai_fields import scrape_body as crawl4ai_scrape_body
from utils.crawl4ai_fields import unsupported_reason as crawl4ai_unsupported_reason
from utils.firecrawl_client import (
    CreditCheckError,
    FirecrawlReply,
    FirecrawlRequestError,
    SelfHostedError,
    call_firecrawl,
    call_self_hosted,
    error_text,
    get_credit_usage,
    http_timeout_seconds,
    missing_formats,
    post_self_hosted,
    post_with_pool,
    self_hosted_skip_reason,
)
from utils.firecrawl_fields import (
    crawl_body,
    map_body,
    read_crawl_started,
    read_crawl_status,
    read_map,
    read_scrape,
    read_search,
    scrape_body,
    search_body,
)
from utils.key_pool import (
    KeyAttempt,
    KeyPoolExhaustedError,
    sync_firecrawl_keys_from_env,
)
from utils.worker_hub import (
    PROTOCOL_VERSION,
    Hello,
    HelloError,
    JobCancelledError,
    JobRun,
    WorkerConnection,
    WorkerResult,
    attempt_view,
    crawl4ai_scrape_message,
    map_message,
    parse_hello,
    scrape_message,
    worker_hub,
)

logger = get_logger(__name__)

# Days a call's request and response stay before cleanup deletes them; 0 keeps them
RESPONSE_RETENTION_DAYS = int(os.getenv("RESPONSE_RETENTION_DAYS", 0))
# Seconds between cleanups of old payloads and expired sessions
CLEANUP_INTERVAL_SECONDS = 7 * 24 * 3600
# Hours a login lasts before the dashboard asks for the password again
AUTH_SESSION_TTL_HOURS = int(os.getenv("AUTH_SESSION_TTL_HOURS", 168))
# Cookie that carries the session token
AUTH_SESSION_COOKIE = "scraper_manager_session"
# true behind HTTPS, so the browser sends the cookie over TLS only
AUTH_COOKIE_SECURE = os.getenv("AUTH_COOKIE_SECURE", "false").lower() == "true"
# Same reply for an unknown username and a wrong password
AUTH_LOGIN_FAILED_DETAIL = "Wrong username or password"
# Dashboard page, scripts, and styles
DASHBOARD_DIR = Path(__file__).parent / "dashboard"
# Browsers must not cache a full key
NO_STORE = {"Cache-Control": "no-store"}
# Name of the client key a signed in admin's API calls run under, before the username
ADMIN_KEY_NAME_PREFIX = "admin "
# Seconds a new worker websocket has to send hello
WORKER_HELLO_TIMEOUT_SECONDS = 10
# Websocket close code for a bad hello: policy violation
WS_POLICY_VIOLATION = 1008
# Websocket close code when a newer connection of the same worker takes over
WS_REPLACED = 4000
# Worker socket database calls; scrapes waiting for a worker hold the shared pool
WORKER_DB_EXECUTOR = ThreadPoolExecutor(4, thread_name_prefix="worker-db")
# Most seconds between 2 writes of a queued or running call's row; unset or 0 or less: 5
CALL_UPDATE_SECONDS = max(float(os.getenv("CALL_UPDATE_SECONDS") or 0), 0) or 5
# Error of calls a server stop left unfinished
CALL_LOST_ERROR = "Server restarted before the call ended"
# Seconds between credit checks of every pool key; 0 or less turns them off
FIRECRAWL_CREDITS_CHECK_SECONDS = float(
    os.getenv("FIRECRAWL_CREDITS_CHECK_SECONDS", "").strip() or 900
)


def purge_old_rows(stop: threading.Event):
    """Delete old payloads and expired sessions now, then every interval."""
    while True:
        now = datetime.now(UTC)
        cutoff = now - timedelta(days=RESPONSE_RETENTION_DAYS)
        try:
            with SessionLocal() as session:
                payloads = 0
                if RESPONSE_RETENTION_DAYS > 0:
                    payloads = delete_old_call_payloads(session, cutoff)
                sessions = delete_expired_auth_sessions(session, now)
            if payloads:
                logger.info(f"Deleted {payloads} call payloads past retention")
            if sessions:
                logger.info(f"Deleted {sessions} expired dashboard sessions")
        except SQLAlchemyError as e:
            logger.error(f"Cleanup skipped, Postgres unreachable: {e}")
        if stop.wait(CLEANUP_INTERVAL_SECONDS):
            return


def touch_active_calls(stop: threading.Event):
    """Stamp updated_at on every call this server runs, each CALL_UPDATE_SECONDS."""
    while not stop.wait(CALL_UPDATE_SECONDS):
        call_ids = active_calls.ids()
        if not call_ids:
            continue
        try:
            with SessionLocal() as session:
                touch_calls(session, call_ids)
        except SQLAlchemyError as e:
            logger.error(f"Call update skipped, Postgres unreachable: {e}")


def check_key_credits(session: Session, keys: list[FirecrawlKey]):
    """Ask Firecrawl for each key's credits; a failure stores its error."""
    for key in keys:
        now = datetime.now(UTC)
        try:
            usage = get_credit_usage(key.api_key)
        except CreditCheckError as e:
            logger.warning(f"Credit check of Firecrawl key {key.name} failed: {e}")
            record_key_credit_error(session, key.id, str(e), now)
            continue
        record_key_credits(
            session, key.id, usage.remaining, usage.plan, usage.period_end, now
        )


def check_credits_loop(stop: threading.Event):
    """Check every pool key's credits now, then every FIRECRAWL_CREDITS_CHECK_SECONDS."""
    if FIRECRAWL_CREDITS_CHECK_SECONDS <= 0:
        return
    while True:
        try:
            with SessionLocal() as session:
                check_key_credits(session, list_firecrawl_keys(session))
        except SQLAlchemyError as e:
            logger.error(f"Credit check skipped, Postgres unreachable: {e}")
        if stop.wait(FIRECRAWL_CREDITS_CHECK_SECONDS):
            return


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Sync pool keys, reset workers and lost calls, start the background loops.

    A database error only logs."""
    worker_hub.start()
    try:
        sync_firecrawl_keys_from_env()
        with SessionLocal() as session:
            set_all_workers_offline(session)
            lost = fail_unfinished_calls(session, CALL_LOST_ERROR)
        if lost:
            logger.warning(f"Marked {lost} unfinished calls failed after a restart")
    except SQLAlchemyError as e:
        logger.error(f"Startup sync skipped, Postgres unreachable: {e}")
    stop = threading.Event()
    for loop in (purge_old_rows, touch_active_calls, check_credits_loop):
        threading.Thread(target=loop, args=(stop,), daemon=True).start()
    yield
    stop.set()
    worker_hub.stop()


class _RevalidatedFiles(StaticFiles):
    """Static files a browser checks with the server on each load.

    An unchanged file still answers 304 by its ETag; a deploy shows at once."""

    async def get_response(self, path: str, scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


app = FastAPI(title="scraper_manager", lifespan=lifespan)
# /docs and /openapi.json serve the same schema as the generated docs/ files
app.openapi = lambda: app.openapi_schema or _cache_openapi()
app.mount(
    "/dashboard", _RevalidatedFiles(directory=DASHBOARD_DIR, html=True), "dashboard"
)
# API guide, reference, and Postman collection, linked from the dashboard Docs tab
app.mount("/api-docs", _RevalidatedFiles(directory=DOCS_DIR), "api-docs")

DbSession = Annotated[Session, Depends(get_session)]
SessionCookie = Annotated[str | None, Cookie(alias=AUTH_SESSION_COOKIE)]
# Shows Authorize buttons for X-API-Key and Bearer in /docs
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)
ApiKeyValue = Annotated[str | None, Depends(api_key_header)]
bearer_header = HTTPBearer(auto_error=False)
BearerValue = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_header)]
# Longest text the call list's q filter takes
CALL_SEARCH_MAX_LENGTH = 200
# The key lists' q filter: text in a key's name or full key, any case
KeySearch = Annotated[
    str | None,
    Query(max_length=200, description="Text in the name or the full key, any case."),
]
# Longest window GET /admin/stats covers: 7 days
STATS_MAX_MINUTES = 7 * 24 * 60
# Documented text of each error status
ERROR_TEXT = {
    401: "Not signed in: no valid session cookie.",
    404: "No such id.",
    409: "The key is already in the pool.",
}
# Errors the scraper routes answer with, by status, with the codes each carries
SCRAPER_ERROR_TEXT = {
    400: "`provider_rejected`: the provider refused a value in the request. "
    "`provider_unsupported`: the provider does not run this operation or field.",
    401: "`invalid_key`: missing, wrong, or disabled client key.",
    402: "`pool_out_of_credits`: every pool key is out of credits.",
    404: "`job_not_found`: no crawl with this id for this client key.",
    429: "`pool_rate_limited`: every pool key stayed rate limited past "
    "PROXY_KEY_WAIT_SECONDS; Retry-After says when the next one wakes.",
    502: "`provider_unreachable`: the provider did not answer. `provider_failed`: "
    "the provider replied with an error. `job_key_gone`: the pool key that started "
    "the crawl is gone.",
    503: "`no_pool_key`: no enabled pool key. `job_cancelled`: an admin cancelled "
    "the request while it waited for a worker. `no_provider_worker`: no connected "
    "worker runs this provider.",
    504: "`provider_timeout`: the provider took longer than `timeout_ms`.",
}


def _errors(*codes: int, texts: dict[int, str] | None = None) -> dict:
    """Documented error replies for a route."""
    texts = {**ERROR_TEXT, **(texts or {})}
    return {code: {"model": ApiError, "description": texts[code]} for code in codes}


def _scraper_errors(*codes: int) -> dict:
    """Documented error replies for a scraper route."""
    return {
        code: {"model": ErrorReply, "description": SCRAPER_ERROR_TEXT[code]}
        for code in codes
    }


def require_user(db: DbSession, session_token: SessionCookie = None) -> User:
    """The signed in user, else 401."""
    user = None
    if session_token:
        user = get_auth_session_user(db, hash_token(session_token), datetime.now(UTC))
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
    key = key or (bearer.credentials if bearer else None)
    if key:
        return use_api_key(db, hash_token(key), "client")
    if not session_token:
        return None
    user = get_auth_session_user(db, hash_token(session_token), datetime.now(UTC))
    return _admin_client_key(db, user) if user else None


def _admin_client_key(db: Session, user: User) -> ApiKey | None:
    """The admin's own client key, made on first use; None when disabled."""
    name = f"{ADMIN_KEY_NAME_PREFIX}{user.username}"
    api_key = get_api_key_by_name(db, name, "client")
    if api_key is None:
        key, key_prefix = new_api_key("client")
        api_key = create_api_key(
            db, name, "client", hash_token(key), key_prefix, key=key
        )
    return use_api_key(db, api_key.key_hash, "client")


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


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/dashboard/")


@app.get(
    "/health",
    response_model=Health,
    tags=["Service"],
    responses={503: {"model": Health, "description": "Postgres does not answer."}},
)
def health():
    """Check health.

    Check that the server and Postgres answer. Needs no login or key."""
    if not database_ready():
        return JSONResponse(
            status_code=503, content={"status": "error", "database": "unreachable"}
        )
    return {"status": "ok", "database": "ok"}


@app.post(
    "/auth/login",
    response_model=UserOut,
    tags=["Auth"],
    responses=_errors(401, texts={401: "Wrong username or password."}),
)
def login(body: LoginRequest, response: Response, db: DbSession):
    """Sign in.

    Check the password and set the `scraper_manager_session` cookie, HttpOnly and
    `SameSite=lax`. The cookie lasts `AUTH_SESSION_TTL_HOURS`. An unknown username and
    a wrong password get the same reply."""
    user = get_user_by_username(db, body.username)
    if user is None:
        verify_dummy_password(body.password)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, AUTH_LOGIN_FAILED_DETAIL)
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, AUTH_LOGIN_FAILED_DETAIL)

    token = new_session_token()
    ttl = timedelta(hours=AUTH_SESSION_TTL_HOURS)
    create_auth_session(db, user.id, hash_token(token), datetime.now(UTC) + ttl)
    response.set_cookie(
        AUTH_SESSION_COOKIE,
        token,
        max_age=int(ttl.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=AUTH_COOKIE_SECURE,
    )
    return {"username": user.username}


@app.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT, tags=["Auth"])
def logout(response: Response, db: DbSession, session_token: SessionCookie = None):
    """Sign out.

    Delete the session and clear its cookie. Answers 204 without a session too."""
    if session_token:
        delete_auth_session(db, hash_token(session_token))
    response.delete_cookie(AUTH_SESSION_COOKIE)


@app.get("/admin/me", response_model=UserOut, tags=["Auth"], responses=_errors(401))
def admin_me(user: CurrentUser):
    """Get the signed in user.

    The dashboard calls it to check its session."""
    return {"username": user.username}


@app.post(
    "/admin/api-keys",
    response_model=ApiKeyCreated,
    status_code=status.HTTP_201_CREATED,
    tags=["Access keys"],
    responses=_errors(401),
)
def admin_create_api_key(body: ApiKeyCreate, db: DbSession, user: CurrentUser):
    """Create an access key.

    The server picks a random unique key and returns it in full."""
    key, key_prefix = new_api_key(body.kind)
    api_key = create_api_key(
        db, body.name, body.kind, hash_token(key), key_prefix, key=key
    )
    return ApiKeyCreated(**ApiKeyOut.model_validate(api_key).model_dump(), key=key)


@app.get(
    "/admin/api-keys",
    response_model=list[ApiKeyOut],
    tags=["Access keys"],
    responses=_errors(401),
)
def admin_list_api_keys(db: DbSession, user: CurrentUser, q: KeySearch = None):
    """List access keys.

    Oldest first, without the full keys. `q` also matches the key prefix."""
    return list_api_keys(db, q)


@app.get(
    "/admin/api-keys/{key_id}/key",
    response_model=FullKey,
    tags=["Access keys"],
    responses=_errors(
        401, 404, texts={404: "No such id, or only the key's prefix is stored."}
    ),
)
def admin_show_api_key(
    key_id: uuid.UUID, response: Response, db: DbSession, user: CurrentUser
):
    """Show an access key.

    The full key, sent with `Cache-Control: no-store`."""
    api_key = get_api_key(db, key_id)
    if api_key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "API key not found")
    if api_key.key is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Only the prefix is stored for this key"
        )
    response.headers.update(NO_STORE)
    return FullKey(key=api_key.key)


@app.patch(
    "/admin/api-keys/{key_id}",
    response_model=ApiKeyOut,
    tags=["Access keys"],
    responses=_errors(401, 404),
)
def admin_update_api_key(
    key_id: uuid.UUID, body: ApiKeyUpdate, db: DbSession, user: CurrentUser
):
    """Enable or disable an access key."""
    api_key = set_api_key_enabled(db, key_id, body.enabled)
    if api_key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "API key not found")
    return api_key


@app.post(
    "/admin/firecrawl-keys",
    response_model=FirecrawlKeyOut,
    status_code=status.HTTP_201_CREATED,
    tags=["Firecrawl keys"],
    responses=_errors(401, 409),
)
def admin_create_firecrawl_key(
    body: FirecrawlKeyCreate, db: DbSession, user: CurrentUser
):
    """Add a Firecrawl key.

    Adds a key to the pool outside `FIRECRAWL_API_KEYS`, then checks its
    credits; a failed check shows in `credits_error`."""
    try:
        firecrawl_key = create_firecrawl_key(db, body.name, body.api_key)
    except IntegrityError:
        db.rollback()
        existing = get_firecrawl_key_by_value(db, body.api_key)
        name = f" as {existing.name}" if existing else ""
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Firecrawl key already added{name}"
        )
    check_key_credits(db, [firecrawl_key])
    db.refresh(firecrawl_key)
    return FirecrawlKeyOut.from_row(firecrawl_key)


@app.get(
    "/admin/firecrawl-keys",
    response_model=list[FirecrawlKeyOut],
    tags=["Firecrawl keys"],
    responses=_errors(401),
)
def admin_list_firecrawl_keys(db: DbSession, user: CurrentUser, q: KeySearch = None):
    """List Firecrawl keys.

    Pool keys with their stats and the last 4 characters of each key."""
    return [FirecrawlKeyOut.from_row(row) for row in list_firecrawl_keys(db, q)]


@app.post(
    "/admin/firecrawl-keys/check-credits",
    response_model=list[FirecrawlKeyOut],
    tags=["Firecrawl keys"],
    responses=_errors(401),
)
def admin_check_firecrawl_credits(db: DbSession, user: CurrentUser):
    """Check Firecrawl credits.

    Asks Firecrawl for every pool key's credits now, then lists the keys. A
    failed check keeps the last numbers and sets `credits_error`."""
    keys = list_firecrawl_keys(db)
    check_key_credits(db, keys)
    for key in keys:
        db.refresh(key)
    return [FirecrawlKeyOut.from_row(key) for key in keys]


@app.get(
    "/admin/firecrawl-keys/{key_id}/key",
    response_model=FullKey,
    tags=["Firecrawl keys"],
    responses=_errors(401, 404),
)
def admin_show_firecrawl_key(
    key_id: uuid.UUID, response: Response, db: DbSession, user: CurrentUser
):
    """Show a Firecrawl key.

    The full key, sent with `Cache-Control: no-store`."""
    firecrawl_key = get_firecrawl_key(db, key_id)
    if firecrawl_key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Firecrawl key not found")
    response.headers.update(NO_STORE)
    return FullKey(key=firecrawl_key.api_key)


@app.patch(
    "/admin/firecrawl-keys/{key_id}",
    response_model=FirecrawlKeyOut,
    tags=["Firecrawl keys"],
    responses=_errors(401, 404),
)
def admin_update_firecrawl_key(
    key_id: uuid.UUID, body: FirecrawlKeyUpdate, db: DbSession, user: CurrentUser
):
    """Enable or disable a Firecrawl key."""
    firecrawl_key = set_firecrawl_key_enabled(db, key_id, body.enabled)
    if firecrawl_key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Firecrawl key not found")
    return FirecrawlKeyOut.from_row(firecrawl_key)


@app.get(
    "/admin/calls",
    response_model=CallPage,
    tags=["Calls"],
    responses=_errors(401),
)
def admin_list_calls(
    db: DbSession,
    user: CurrentUser,
    limit: Annotated[
        int,
        Query(ge=1, description="Most calls per page."),
    ] = 100,
    offset: Annotated[
        int, Query(ge=0, description="Matching calls to skip: the page start.")
    ] = 0,
    active: Annotated[
        bool, Query(description="Only queued and running calls, oldest first.")
    ] = False,
    status: Annotated[
        list[CallStatus] | None,
        Query(description="Only these statuses; repeat it for several."),
    ] = None,
    operation: Annotated[
        CallOperation | None, Query(description="Only this operation.")
    ] = None,
    provider: Annotated[
        Provider | None, Query(description="Only calls on this provider.")
    ] = None,
    served_by: Annotated[
        CallServedBy | None,
        Query(description="Only calls this server served; `none`: nobody replied."),
    ] = None,
    client: Annotated[
        str | None,
        Query(max_length=KEY_NAME_MAX_LENGTH, description="Client key name."),
    ] = None,
    worker: Annotated[
        str | None,
        Query(
            max_length=WORKER_NAME_MAX_LENGTH,
            description="Worker name; matches every call the worker tried.",
        ),
    ] = None,
    q: Annotated[
        str | None,
        Query(
            max_length=CALL_SEARCH_MAX_LENGTH,
            description="Text in the URL or search query, any case.",
        ),
    ] = None,
    since: Annotated[
        datetime | None, Query(description="Calls that started at or after this.")
    ] = None,
    until: Annotated[
        datetime | None, Query(description="Calls that started before this.")
    ] = None,
):
    """List calls.

    1 page of the calls that match every filter given, without payloads,
    last updated first. A queued or running call gets an update at least every
    `CALL_UPDATE_SECONDS`, so it stays near the top. `total` counts every
    match."""
    total, rows = list_calls(
        db,
        limit,
        offset,
        active=active,
        statuses=status,
        operation=operation,
        provider=provider,
        served_by=served_by,
        client_name=client,
        worker_name=worker,
        text=q,
        since=since,
        until=until,
    )
    return CallPage(
        total=total, offset=offset, limit=limit, calls=[_call_out(*r) for r in rows]
    )


@app.get(
    "/admin/calls/{call_id}",
    response_model=CallDetail,
    tags=["Calls"],
    responses=_errors(401, 404),
)
def admin_get_call(call_id: int, db: DbSession, user: CurrentUser):
    """Get a call.

    1 call with its request body and full response. Both are null once
    `RESPONSE_RETENTION_DAYS` passes; 0 keeps them."""
    row = get_call(db, call_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Call not found")
    *call_row, payload = row
    return CallDetail(
        **_call_out(*call_row).model_dump(),
        request=payload.request if payload else None,
        response=payload.response if payload else None,
    )


@app.get(
    "/admin/workers",
    response_model=list[WorkerOut],
    tags=["Workers"],
    responses=_errors(401),
)
def admin_list_workers(db: DbSession, user: CurrentUser):
    """List workers.

    Every worker that ever sent a hello, online first, with its job counts
    and live state."""
    live = _hub_snapshot()["workers"]
    return [
        _worker_out(worker, api_key, live.get(worker.id))
        for worker, api_key in list_workers(db)
    ]


@app.patch(
    "/admin/workers/{worker_id}",
    response_model=WorkerOut,
    tags=["Workers"],
    responses=_errors(401, 404),
)
def admin_update_worker(
    worker_id: uuid.UUID, body: WorkerUpdate, db: DbSession, user: CurrentUser
):
    """Enable or disable a worker.

    A disabled worker gets no new jobs; running jobs finish.
    The setting survives reconnects and restarts."""
    row = set_worker_enabled(db, worker_id, body.enabled)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Worker not found")
    if worker_hub.loop is not None:
        worker_hub.call(worker_hub.set_enabled, worker_id, body.enabled)
    return _worker_out(*row, _hub_snapshot()["workers"].get(worker_id))


@app.get(
    "/admin/worker-jobs",
    response_model=list[WorkerJobOut],
    tags=["Workers"],
    responses=_errors(401),
)
def admin_list_worker_jobs(user: CurrentUser):
    """List worker jobs.

    Requests running on a worker, then requests waiting in the queue, oldest
    first. Finished requests are in List calls."""
    return [
        WorkerJobOut(
            **{
                **job,
                "started_at": (
                    datetime.fromtimestamp(job["started_at"], UTC)
                    if job["started_at"] is not None
                    else None
                ),
            }
        )
        for job in _hub_snapshot()["jobs"]
    ]


@app.post(
    "/admin/worker-jobs/{worker_job_id}/cancel",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Workers"],
    responses=_errors(401, 404, texts={404: "No queued job with this id."}),
)
def admin_cancel_worker_job(worker_job_id: str, user: CurrentUser):
    """Cancel a queued job.

    The client gets 503 with code `job_cancelled`. A running job cannot be
    cancelled."""
    if not worker_hub.has_workers() or not worker_hub.call(
        worker_hub.cancel, worker_job_id
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No queued job with this id")


@app.post(
    "/admin/worker-jobs/{worker_job_id}/send-to-worker",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Workers"],
    responses=_errors(
        401,
        404,
        texts={404: "No queued job with this id, or the worker can't take it."},
    ),
)
def admin_send_worker_job_to_worker(
    worker_job_id: str, body: WorkerJobSend, user: CurrentUser
):
    """Send a queued job to a worker.

    The job runs on this worker at its next free slot.
    If the worker goes offline, disabled, or unhealthy, normal routing resumes."""
    if not worker_hub.has_workers() or not worker_hub.call(
        worker_hub.send_to_worker, worker_job_id, body.worker_id
    ):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "No queued job with this id, or the worker can't take it",
        )


@app.post(
    "/admin/worker-jobs/{worker_job_id}/send-to-cloud",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Workers"],
    responses=_errors(401, 404, texts={404: "No queued job with this id."}),
)
def admin_send_worker_job_to_cloud(worker_job_id: str, user: CurrentUser):
    """Send a queued job to the cloud.

    The job leaves the queue and runs on the Firecrawl API key pool now."""
    if not worker_hub.has_workers() or not worker_hub.call(
        worker_hub.send_to_cloud, worker_job_id
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No queued job with this id")


@app.get(
    "/admin/stats",
    response_model=StatsOut,
    tags=["Calls"],
    responses=_errors(401),
)
def admin_stats(
    db: DbSession,
    user: CurrentUser,
    minutes: Annotated[
        int,
        Query(ge=1, le=STATS_MAX_MINUTES, description="Window length in minutes."),
    ] = 60,
):
    """Get call stats.

    Calls that started in the last `minutes`: passed and failed, by who served
    them, queue and process time per time bucket, and per worker try. Plus
    calls queued and running now. Buckets: 1 min up to 10 min, 5 min up to 1h,
    15 min up to 6h, 1h up to 24h, 6h beyond."""
    if minutes <= 10:
        bucket_minutes = 1
    elif minutes <= 60:
        bucket_minutes = 5
    elif minutes <= 360:
        bucket_minutes = 15
    elif minutes <= 1440:
        bucket_minutes = 60
    else:
        bucket_minutes = 360
    since = datetime.now(UTC) - timedelta(minutes=minutes)
    stats = call_stats(db, since, timedelta(minutes=bucket_minutes))
    return StatsOut(
        minutes=minutes,
        since=since,
        bucket_minutes=bucket_minutes,
        counts=call_counts(db, since),
        **stats,
    )


@app.get(
    "/admin/call-counts",
    response_model=CallCountsOut,
    tags=["Calls"],
    responses=_errors(401),
)
def admin_call_counts(db: DbSession, user: CurrentUser):
    """Count calls by status.

    Every call by status, per client key, per server, and per pool key, over
    all time. Queued and running are counts right now. Get call stats gives
    the same counts over a window."""
    return call_counts(db)


def _hub_snapshot() -> dict:
    if worker_hub.loop is None:
        return {"workers": {}, "jobs": []}
    return worker_hub.call(worker_hub.snapshot)


def _worker_out(worker, api_key: ApiKey, live: dict | None) -> WorkerOut:
    """A worker row plus its live state; offline when no connection holds it."""
    if live is None:
        state = "offline"
    elif not live["enabled"]:
        state = "disabled"
    elif not live["healthy"]:
        state = "unhealthy"
    elif live["cooldown_seconds"]:
        state = "cooldown"
    elif live["free_slots"] == 0:
        state = "busy"
    else:
        state = "ready"
    live = live or {}
    return WorkerOut(
        id=worker.id,
        name=worker.name,
        key=api_key.name,
        status=state,
        enabled=worker.enabled,
        online=live != {},
        pending=live.get("pending", 0) + live.get("orphans", 0),
        failures_in_row=live.get("failures", 0),
        cooldown_seconds=live.get("cooldown_seconds", 0),
        providers=live.get("providers") or list(worker.providers),
        providers_down=live.get("providers_down", []),
        health_error=live.get("health_error"),
        checked_at=(
            datetime.fromtimestamp(live["checked_at"], UTC)
            if live.get("checked_at")
            else None
        ),
        status_report=live.get("report"),
        concurrency=worker.concurrency,
        jobs_completed=worker.jobs_completed,
        jobs_failed=worker.jobs_failed,
        jobs_rejected=worker.jobs_rejected,
        last_error=worker.last_error,
        connected_at=worker.connected_at,
        last_seen_at=worker.last_seen_at,
        created_at=worker.created_at,
    )


def _cache_openapi() -> dict:
    app.openapi_schema = build_openapi(app)
    return app.openapi_schema


def _call_out(
    call, client: ApiKey, pool_key: str | None, worker: str | None
) -> CallOut:
    now = datetime.now(UTC)
    end = call.finished_at or now
    queued_ms = call.queued_ms
    if call.queued_at is not None:
        queued_ms += round((now - call.queued_at).total_seconds() * 1000)
    return CallOut(
        id=call.id,
        status=call.status,
        stage=call.stage,
        operation=call.operation,
        provider=call.provider,
        client=client.name,
        client_key=client.key_prefix,
        firecrawl_keys=[
            KeyAttemptOut(name=a["name"], key_hint=a["key_hint"], outcome=a["outcome"])
            for a in call.key_attempts
        ],
        url=call.url,
        firecrawl_key=pool_key,
        attempts=call.attempts,
        served_by=call.served_by,
        worker=worker,
        worker_error=call.worker_error,
        worker_attempts=[
            WorkerAttemptOut(**{k: a.get(k) for k in WorkerAttemptOut.model_fields})
            for a in call.worker_attempts
        ],
        failed_workers=[
            a["name"] for a in call.worker_attempts if a["outcome"] != "ok"
        ],
        queued_ms=queued_ms,
        retries=call.retries,
        self_hosted_error=call.self_hosted_error,
        status_code=call.status_code,
        duration_ms=call.duration_ms,
        elapsed_seconds=round((end - call.started_at).total_seconds()),
        error=call.error,
        started_at=call.started_at,
        finished_at=call.finished_at,
        updated_at=call.updated_at,
        created_at=call.created_at,
    )


@app.get(
    "/client/me",
    response_model=ClientOut,
    tags=["Client"],
    responses=_errors(401, texts={401: "Missing, wrong, or disabled client key."}),
)
def client_me(api_key: ClientKey):
    """Check a client key.

    The name and kind of the client key sent as Bearer or `X-API-Key`."""
    return {"name": api_key.name, "kind": api_key.kind}


@app.post(
    "/scrape",
    response_model=ScrapeResult,
    tags=["Scrape"],
    responses=_scraper_errors(400, 401, 402, 429, 502, 503, 504),
)
def scrape(body: ScrapeRequest, db: DbSession, api_key: ClientKeyOrNone):
    """Scrape a page.

    `provider` picks the scraper. `firecrawl`: workers first, then the self-hosted
    Firecrawl unless a format is in `SELF_HOSTED_UNSUPPORTED`, then the Firecrawl
    API, where a pool key out of credits (402) or rate limited (429) moves the call
    to the next key. `crawl4ai`: workers that run Crawl4AI only, with no fallback;
    503 `no_provider_worker` when none is connected."""
    fields = _fields(body)
    if body.provider == "crawl4ai":
        reason = crawl4ai_unsupported_reason(fields)
        if reason:
            return _error_response(_Failure(400, "provider_unsupported", reason))
        return _run(
            db, api_key, CRAWL4AI_SCRAPE, body, crawl4ai_scrape_body(fields), []
        )
    return _run(db, api_key, SCRAPE, body, scrape_body(fields), body.formats)


@app.post(
    "/map",
    response_model=MapResult,
    tags=["Map"],
    responses=_scraper_errors(400, 401, 402, 429, 502, 503, 504),
)
def map_site(body: MapRequest, db: DbSession, api_key: ClientKeyOrNone):
    """List a site's URLs.

    Reads the sitemap and links of a site without scraping each page. `firecrawl`
    only; runs on workers and the self-hosted Firecrawl first, with the same
    fallback as scrape."""
    return _run(db, api_key, MAP, body, map_body(_fields(body)), [])


@app.post(
    "/search",
    response_model=SearchResult,
    tags=["Search"],
    responses=_scraper_errors(400, 401, 402, 429, 502, 503, 504),
)
def search(body: SearchRequest, db: DbSession, api_key: ClientKeyOrNone):
    """Search the web.

    Returns web, news, or image results, and with `formats` scrapes each web and
    news result. `firecrawl` only; runs on the Firecrawl API while `search` is in
    `SELF_HOSTED_UNSUPPORTED`, as it is by default."""
    formats = body.formats or []
    return _run(db, api_key, SEARCH, body, search_body(_fields(body)), formats)


@app.post(
    "/crawl",
    response_model=CrawlStarted,
    tags=["Crawl"],
    responses=_scraper_errors(400, 401, 402, 429, 502, 503, 504),
)
def crawl(body: CrawlRequest, db: DbSession, api_key: ClientKeyOrNone):
    """Start a crawl.

    Starts a crawl of up to `limit` pages and returns its job id at once. Poll
    `GET /crawl/{job_id}` for progress and pages. `firecrawl` only; the self-hosted
    Firecrawl runs it first, with the same fallback as scrape; every poll goes to
    whichever Firecrawl started it."""

    def start_job(data: dict, served_by: str, firecrawl_key_id) -> dict:
        job = create_crawl_job(
            db, api_key.id, data["firecrawl_job_id"], served_by, firecrawl_key_id
        )
        return {"job_id": str(job.id), "status": job.status}

    return _run(
        db,
        api_key,
        CRAWL,
        body,
        crawl_body(_fields(body)),
        body.formats,
        finish=start_job,
    )


@app.get(
    "/crawl/{job_id}",
    response_model=CrawlStatusResult,
    tags=["Crawl"],
    responses=_scraper_errors(401, 402, 404, 429, 502, 504),
)
def crawl_status(
    job_id: uuid.UUID,
    db: DbSession,
    api_key: ClientKeyOrNone,
    skip: Annotated[
        int | None,
        Query(
            ge=0, description="The `next_skip` of the previous poll, for more pages."
        ),
    ] = None,
):
    """Get a crawl's status.

    Progress and the pages read so far, up to about 10 MB per reply. While
    `next_skip` is set, poll again with it as `skip` for the next pages. Each poll
    saves the crawl's last status."""
    job = _client_job(db, api_key, job_id)
    if isinstance(job, _Failure):
        return _error_response(job)
    params = {"skip": skip} if skip else None
    outcome = _call_job(db, job, "GET", params, read_crawl_status)
    if isinstance(outcome, _Failure):
        return _error_response(outcome)
    set_crawl_job_status(db, job, outcome["status"])
    data = {"job_id": str(job.id), **outcome}
    return {
        "success": True,
        "provider": "firecrawl",
        "served_by": job.served_by,
        "data": data,
    }


@app.delete(
    "/crawl/{job_id}",
    response_model=CrawlCancelled,
    tags=["Crawl"],
    responses=_scraper_errors(401, 404, 429, 502),
)
def cancel_crawl(job_id: uuid.UUID, db: DbSession, api_key: ClientKeyOrNone):
    """Cancel a crawl.

    Stops a running crawl on the Firecrawl that runs it. Pages read before the
    cancel stay readable through the status route."""
    job = _client_job(db, api_key, job_id)
    if isinstance(job, _Failure):
        return _error_response(job)
    outcome = _call_job(db, job, "DELETE", None, lambda reply: {})
    if isinstance(outcome, _Failure):
        return _error_response(outcome)
    set_crawl_job_status(db, job, "cancelled")
    data = {"job_id": str(job.id), "status": "cancelled"}
    return {
        "success": True,
        "provider": "firecrawl",
        "served_by": job.served_by,
        "data": data,
    }


@dataclass(frozen=True)
class _Operation:
    """1 operation on 1 provider: its name, which is also its Firecrawl path, and
    its reply reader."""

    name: str
    read: Callable[[dict], dict | None]
    # Builds the worker message from the provider body; None: workers skip it
    worker_message: Callable[[dict], dict] | None = None
    # Turns a worker result's data into the reply that read takes
    worker_reply: Callable[[dict], dict] | None = None
    provider: str = "firecrawl"


SCRAPE = _Operation("scrape", read_scrape, scrape_message, lambda data: {"data": data})
# A map result's data is Firecrawl's reply: {"links": [...]}
MAP = _Operation("map", read_map, map_message, lambda data: data)
SEARCH = _Operation("search", read_search)
CRAWL = _Operation("crawl", read_crawl_started)
# Crawl4AI runs on workers only; a result's data is 1 Crawl4AI result
CRAWL4AI_SCRAPE = _Operation(
    "scrape",
    lambda data: data,
    crawl4ai_scrape_message,
    lambda data: data,
    provider="crawl4ai",
)


@dataclass(frozen=True)
class _Failure:
    """A request that ended without data: our status, error code, and message."""

    status_code: int
    code: str
    message: str
    retry_after: int | None = None


def _fields(body: DocModel) -> dict:
    return body.model_dump(mode="json")


def _run(
    db: Session,
    api_key: ApiKey | None,
    operation: _Operation,
    body: DocModel,
    firecrawl_body: dict,
    formats: list[str],
    finish: Callable[[dict, str, uuid.UUID | None], dict] | None = None,
) -> JSONResponse:
    """Run 1 operation: workers, then for Firecrawl self-hosted and the pool; log;
    reply."""
    if api_key is None:
        return _error_response(_INVALID_KEY)
    if body.provider != operation.provider:
        message = f"{body.provider} does not run {operation.name}"
        return _error_response(_Failure(400, "provider_unsupported", message))

    target = getattr(body, "url", None) or getattr(body, "query", None)
    workers_only = operation.provider != "firecrawl"
    skip_reason = (
        None if workers_only else self_hosted_skip_reason(operation.name, formats)
    )
    use_workers = (
        skip_reason is None
        and operation.worker_message is not None
        and worker_hub.has_workers(operation.provider)
    )
    if workers_only and not use_workers:
        message = f"No connected worker runs {operation.provider}"
        return _error_response(_Failure(503, "no_provider_worker", message))
    if use_workers:
        stage = "worker"
    elif firecrawl_client.SELF_HOSTED_FIRECRAWL_URL and skip_reason is None:
        stage = "self_hosted"
    else:
        stage = "firecrawl_api"
    call_id = _start_call(
        db,
        api_key.id,
        operation.name,
        operation.provider,
        target,
        "queued" if use_workers else "running",
        stage,
        body.model_dump(mode="json", exclude_unset=True),
    )
    if call_id is not None:
        active_calls.add(call_id)
    try:
        return _run_call(
            db,
            api_key,
            operation,
            body,
            firecrawl_body,
            finish,
            call_id,
            target,
            skip_reason,
            use_workers,
        )
    finally:
        if call_id is not None:
            active_calls.remove(call_id)


def _start_call(db: Session, *args) -> int | None:
    """Store the call as it comes in; None when Postgres fails, and the call runs."""
    try:
        return start_call(db, *args)
    except SQLAlchemyError as e:
        db.rollback()
        logger.error(f"Call log write failed, the call still runs: {e}")
        return None


def _update_call(db: Session, call_id: int | None, **fields):
    """Write a change of a running call; a database error only logs."""
    if call_id is None:
        return
    try:
        update_call(db, call_id, **fields)
    except SQLAlchemyError as e:
        db.rollback()
        logger.error(f"Call {call_id} update failed: {e}")


def _run_call(
    db: Session,
    api_key: ApiKey,
    operation: _Operation,
    body: DocModel,
    firecrawl_body: dict,
    finish: Callable[[dict, str, uuid.UUID | None], dict] | None,
    call_id: int | None,
    target: str | None,
    skip_reason: str | None,
    use_workers: bool,
) -> JSONResponse:
    """_run after the call row exists; writes each change to the row."""
    attempts: list[KeyAttempt] = []
    served_by = None
    self_hosted_error = skip_reason
    self_hosted_tried = False
    worker_results: list[WorkerResult] = []
    queued_ms = 0
    outcome = None
    # Worker tries so far, as the hub reports them
    done: list[WorkerResult] = []

    def on_job_event(kind: str, *args):
        """Write each worker job change to the call row."""
        if kind == "running":
            worker_id, _, waited_ms = args
            _update_call(
                db,
                call_id,
                status="running",
                stage="worker",
                worker_id=worker_id,
                queued_at=None,
                queued_ms=waited_ms,
                retries=len(done),
            )
        elif kind == "try":
            done.append(args[0])
            _update_call(
                db,
                call_id,
                worker_attempts=[attempt_view(r) for r in done],
                worker_error=_worker_errors(done),
            )
        else:
            _update_call(
                db,
                call_id,
                status="queued",
                worker_id=None,
                queued_at=datetime.now(UTC),
            )

    if use_workers:
        job_id = str(call_id) if call_id is not None else None
        try:
            job = _run_on_worker(
                operation, api_key, body, firecrawl_body, job_id, on_job_event
            )
            worker_results, queued_ms = job.results, job.queued_ms
        except JobCancelledError as e:
            worker_results, queued_ms = e.results, e.queued_ms
            outcome = _Failure(503, "job_cancelled", f"Request {e}")
        for result in worker_results:
            _record_worker(result)
            if result.outcome == "ok":
                outcome, served_by = result.data, "worker"
            else:
                logger.warning(f"Worker {result.name} {result.outcome}: {result.error}")
    tries = [attempt_view(r) for r in worker_results]

    if outcome is None and operation.provider != "firecrawl":
        outcome = _worker_failure(operation.provider, worker_results)

    if (
        firecrawl_client.SELF_HOSTED_FIRECRAWL_URL
        and outcome is None
        and not worker_results
    ):
        if skip_reason is None:
            _move_call(db, call_id, "self_hosted", tries, queued_ms)
            self_hosted_tried = True
            try:
                outcome = post_self_hosted(
                    operation.name, firecrawl_body, operation.read
                )
                served_by = "self_hosted"
            except SelfHostedError as e:
                self_hosted_error = str(e)
                logger.warning(f"{e}; falling back to the key pool")

    if outcome is None:
        _move_call(
            db,
            call_id,
            "firecrawl_api",
            tries,
            queued_ms,
            retries=len(worker_results) + self_hosted_tried,
            self_hosted_error=self_hosted_error,
        )
        outcome, replied = _run_on_pool(
            db,
            operation,
            firecrawl_body,
            attempts,
            # The row names the key the call runs on, so per key counts see it
            on_take=lambda a: _update_call(
                db, call_id, firecrawl_key_id=a.key_id, attempts=len(attempts)
            ),
        )
        if replied:
            served_by = "firecrawl_api"

    pool_key_id = attempts[-1].key_id if attempts else None
    if isinstance(outcome, _Failure):
        status_code, error, content = outcome.status_code, outcome.message, None
    else:
        if finish:
            outcome = finish(outcome, served_by, pool_key_id)
        status_code, error = 200, None
        content = {
            "success": True,
            "call_id": None,
            "provider": operation.provider,
            "served_by": served_by,
            "data": outcome,
        }
    content = content or _error_body(outcome)

    try_count = len(worker_results) + self_hosted_tried + len(attempts)
    if call_id is not None:
        try:
            finish_call(
                db,
                call_id,
                firecrawl_key_id=pool_key_id,
                key_attempts=[
                    {
                        "key_id": str(a.key_id),
                        "name": a.key_name,
                        "key_hint": a.key_hint,
                        "outcome": a.outcome,
                    }
                    for a in attempts
                ],
                served_by=served_by,
                worker_id=worker_results[-1].worker_id if worker_results else None,
                worker_error=_worker_errors(worker_results),
                worker_attempts=tries,
                queued_ms=queued_ms,
                retries=max(try_count - 1, 0),
                self_hosted_error=self_hosted_error,
                status_code=status_code,
                error=error,
                response_body={k: v for k, v in content.items() if k != "call_id"},
            )
            content["call_id"] = call_id
        except SQLAlchemyError as e:
            db.rollback()
            logger.error(f"Call {call_id} end write failed, reply still sent: {e}")
    if isinstance(outcome, _Failure):
        return _error_response(outcome, content)
    return JSONResponse(content)


def _move_call(
    db: Session,
    call_id: int | None,
    stage: str,
    tries: list[dict],
    queued_ms: int,
    **fields,
):
    """Write a call's move to the self-hosted Firecrawl or the key pool."""
    _update_call(
        db,
        call_id,
        status="running",
        stage=stage,
        queued_at=None,
        worker_attempts=tries,
        queued_ms=queued_ms,
        **fields,
    )


def _run_on_worker(
    operation: _Operation,
    api_key: ApiKey,
    body: DocModel,
    firecrawl_body: dict,
    job_id: str | None,
    on_event: Callable[..., None],
) -> JobRun:
    """Run on the worker pool; a failed job moves to the next worker.

    Each worker's result in order; empty when no worker was connected."""

    def read(data: dict) -> dict | None:
        if operation.provider == "crawl4ai":
            return read_crawl4ai_scrape(data, body.formats)
        reply = operation.worker_reply(data)
        if missing_formats(firecrawl_body, reply):
            return None
        return operation.read(reply)

    # Crawl4AI bodies carry the page timeout in their config; Firecrawl's in `timeout`
    timeout_ms = getattr(body, "timeout_ms", None)
    return worker_hub.run(
        operation.name,
        getattr(body, "url", None) or getattr(body, "query", ""),
        api_key.name,
        operation.worker_message(firecrawl_body),
        read,
        http_timeout_seconds({"timeout": timeout_ms}),
        job_id,
        on_event,
    )


def _worker_failure(provider: str, results: list[WorkerResult]) -> "_Failure":
    """The failure for a workers-only provider once every worker failed the job."""
    if not results:
        return _Failure(503, "no_provider_worker", f"No worker took the {provider} job")
    last = results[-1]
    if last.outcome == "timeout":
        return _Failure(504, "provider_timeout", f"{provider}: {last.error}")
    return _Failure(502, "provider_failed", f"{provider}: {_worker_errors(results)}")


def _worker_errors(results: list[WorkerResult]) -> str | None:
    """Errors of the workers that failed, 1 per worker; None when none failed."""
    errors = [f"{r.name}: {r.outcome} {r.error}" for r in results if r.error]
    return "; ".join(errors) or None


def _record_worker(result: WorkerResult):
    """Add the job outcome to the worker's counts; a database error only logs."""
    try:
        with SessionLocal() as session:
            record_worker_result(
                session, result.worker_id, result.outcome, result.error
            )
    except SQLAlchemyError as e:
        logger.error(f"Worker count write failed: {e}")


def _run_on_pool(
    db: Session,
    operation: _Operation,
    firecrawl_body: dict,
    attempts: list[KeyAttempt],
    on_take: Callable[[KeyAttempt], None] | None = None,
) -> tuple[dict | _Failure, bool]:
    """Run the operation on the Firecrawl API with pool keys.

    Returns our data or the failure, and whether Firecrawl itself replied."""
    try:
        reply = post_with_pool(
            operation.name, firecrawl_body, attempts=attempts, on_take=on_take
        )
    except KeyPoolExhaustedError as e:
        if e.spent:
            return _Failure(402, "pool_out_of_credits", str(e)), False
        if e.retry_after_seconds is not None:
            retry_after = round(e.retry_after_seconds)
            return _Failure(429, "pool_rate_limited", str(e), retry_after), False
        return _Failure(503, "no_pool_key", str(e)), False
    except FirecrawlRequestError as e:
        return _Failure(502, "provider_unreachable", str(e)), False

    if reply.status_code >= 500 or reply.status_code in (401, 403):
        record_firecrawl_key_failure(
            db,
            attempts[-1].key_id,
            f"HTTP {reply.status_code}: {error_text(reply.content)}",
        )
    return _read_reply(reply, operation.read), True


def _client_job(
    db: Session, api_key: ApiKey | None, job_id: uuid.UUID
) -> Crawl | _Failure:
    """The crawl this client key started, else the failure to send."""
    if api_key is None:
        return _INVALID_KEY
    job = get_client_crawl_job(db, job_id, api_key.id)
    if job is None:
        return _Failure(404, "job_not_found", "No crawl with this id for this key")
    return job


def _call_job(
    db: Session,
    job: Crawl,
    method: str,
    params: dict | None,
    read: Callable[[dict], dict | None],
) -> dict | _Failure:
    """Call the Firecrawl that runs this crawl, with the key that started it."""
    path = f"crawl/{job.firecrawl_job_id}"
    try:
        if job.served_by == "self_hosted":
            if not firecrawl_client.SELF_HOSTED_FIRECRAWL_URL:
                return _Failure(
                    502, "provider_unreachable", "SELF_HOSTED_FIRECRAWL_URL is not set"
                )
            reply = call_self_hosted(method, path, params)
        else:
            pool_key = (
                get_firecrawl_key(db, job.firecrawl_key_id)
                if job.firecrawl_key_id
                else None
            )
            if pool_key is None:
                return _Failure(
                    502, "job_key_gone", "The pool key that started this crawl is gone"
                )
            reply = call_firecrawl(method, path, pool_key.api_key, params)
    except FirecrawlRequestError as e:
        return _Failure(502, "provider_unreachable", str(e))
    if reply.status_code == 404:
        return _Failure(404, "job_not_found", "Firecrawl has no crawl with this id")
    return _read_reply(reply, read)


def _read_reply(
    reply: FirecrawlReply, read: Callable[[dict], dict | None]
) -> dict | _Failure:
    """Our data from a Firecrawl reply, or the failure it reports."""
    message = error_text(reply.content)
    if reply.status_code in (400, 422):
        return _Failure(400, "provider_rejected", message)
    if reply.status_code == 402:
        return _Failure(402, "pool_out_of_credits", message)
    if reply.status_code == 408:
        return _Failure(504, "provider_timeout", message)
    if reply.status_code == 429:
        retry_after = _retry_after(reply.retry_after)
        return _Failure(429, "pool_rate_limited", message, retry_after)
    if reply.status_code >= 400:
        return _Failure(
            502, "provider_failed", f"Firecrawl HTTP {reply.status_code}: {message}"
        )
    try:
        parsed = json.loads(reply.content)
    except ValueError:
        return _Failure(502, "provider_failed", "Firecrawl reply is not JSON")
    data = read(parsed) if isinstance(parsed, dict) else None
    if data is None or parsed.get("success") is False:
        return _Failure(502, "provider_failed", f"Firecrawl failed: {message}")
    return data


def _retry_after(value: str | None) -> int | None:
    try:
        return max(round(float(value)), 0) if value else None
    except ValueError:
        return None


_INVALID_KEY = _Failure(401, "invalid_key", "Missing, wrong, or disabled client key")


def _error_body(failure: _Failure) -> dict:
    return {
        "success": False,
        "call_id": None,
        "error": {"code": failure.code, "message": failure.message},
    }


def _error_response(failure: _Failure, content: dict | None = None) -> JSONResponse:
    headers = None
    if failure.retry_after is not None:
        headers = {"Retry-After": str(failure.retry_after)}
    return JSONResponse(
        content or _error_body(failure), failure.status_code, headers=headers
    )


@app.websocket("/ws/worker")
async def worker_socket(websocket: WebSocket):
    """Worker websocket, protocol in docs/websocket_protocol.md."""
    if websocket.headers.get("x-protocol-version") != str(PROTOCOL_VERSION):
        await _deny(websocket, 400, f"X-Protocol-Version must be {PROTOCOL_VERSION}")
        return
    scheme, _, key = websocket.headers.get("authorization", "").partition(" ")
    api_key = None
    if scheme.lower() == "bearer" and key.strip():
        api_key = await _in_worker_db(_use_worker_key, key.strip())
    if api_key is None:
        await _deny(websocket, 401, "Invalid worker key")
        return

    await websocket.accept()
    try:
        message = await asyncio.wait_for(
            websocket.receive(), WORKER_HELLO_TIMEOUT_SECONDS
        )
        hello = parse_hello(
            message.get("text") or message.get("bytes"), WORKER_NAME_MAX_LENGTH
        )
    except (TimeoutError, HelloError) as e:
        # The worker may have closed already
        with contextlib.suppress(RuntimeError):
            await websocket.close(WS_POLICY_VIOLATION, str(e)[:120])
        return

    worker_id, enabled = await _in_worker_db(_worker_online, api_key.id, hello)
    conn = WorkerConnection(
        worker_id=worker_id,
        name=hello.worker_id,
        concurrency=hello.concurrency,
        enabled=enabled,
        providers=frozenset(hello.providers),
        send=websocket.send_text,
        close=lambda: websocket.close(WS_REPLACED, "replaced by a newer connection"),
        orphans=hello.queued,
    )
    old = worker_hub.add(conn)
    if old is not None:
        with contextlib.suppress(RuntimeError):
            await old.close()
    logger.info(
        f"Worker {conn.name} connected: {', '.join(hello.providers)}, "
        f"{hello.concurrency} slots, {hello.queued} jobs still running"
    )
    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break
            worker_hub.handle(conn, message.get("text") or message.get("bytes"))
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        if worker_hub.remove(conn):
            await _in_worker_db(_worker_offline, worker_id)
        logger.info(f"Worker {conn.name} disconnected")


async def _in_worker_db(function: Callable, *args):
    return await asyncio.get_running_loop().run_in_executor(
        WORKER_DB_EXECUTOR, function, *args
    )


def _use_worker_key(key: str) -> ApiKey | None:
    with SessionLocal() as session:
        return use_api_key(session, hash_token(key), "worker")


def _worker_online(api_key_id: uuid.UUID, hello: Hello) -> tuple[uuid.UUID, bool]:
    with SessionLocal() as session:
        return set_worker_online(
            session,
            api_key_id,
            hello.worker_id,
            hello.concurrency,
            list(hello.providers),
        )


def _worker_offline(worker_id: uuid.UUID):
    try:
        with SessionLocal() as session:
            set_worker_offline(session, worker_id)
    except SQLAlchemyError as e:
        logger.error(f"Worker offline write failed: {e}")


async def _deny(websocket: WebSocket, status_code: int, error: str):
    """Refuse the handshake with an HTTP status; close 1008 when the server cannot."""
    try:
        await websocket.send_denial_response(
            JSONResponse({"detail": error}, status_code=status_code)
        )
    except RuntimeError:
        await websocket.close(WS_POLICY_VIOLATION, error)
