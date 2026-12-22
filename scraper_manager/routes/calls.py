"""Call log and stats routes; admin session required."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query

from controllers import calls
from core.deps import CurrentUser, DbSession
from core.enums import CallServedBy, CallStatus, Operation, Provider
from db import KEY_NAME_MAX_LENGTH, WORKER_NAME_MAX_LENGTH
from routes.responses import errors
from schemas import CallCountsOut, CallDetail, CallPage, StatsOut

router = APIRouter()

# Longest text the call list's q filter takes
CALL_SEARCH_MAX_LENGTH = 200
# Longest window GET /admin/stats covers: 7 days
STATS_MAX_MINUTES = 7 * 24 * 60


@router.get(
    "/admin/calls",
    response_model=CallPage,
    tags=["Calls"],
    responses=errors(401),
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
        Operation | None, Query(description="Only this operation.")
    ] = None,
    provider: Annotated[
        Provider | None, Query(description="Only calls routing sent to this provider.")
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
    return calls.list_page(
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


@router.get(
    "/admin/calls/{call_id}",
    response_model=CallDetail,
    tags=["Calls"],
    responses=errors(401, 404),
)
def admin_get_call(call_id: int, db: DbSession, user: CurrentUser):
    """Get a call.

    1 call with its request body and full response. Both are null once
    `RESPONSE_RETENTION_DAYS` passes; 0 keeps them."""
    return calls.detail(db, call_id)


@router.get(
    "/admin/stats",
    response_model=StatsOut,
    tags=["Calls"],
    responses=errors(401),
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
    return calls.stats(db, minutes)


@router.get(
    "/admin/call-counts",
    response_model=CallCountsOut,
    tags=["Calls"],
    responses=errors(401),
)
def admin_call_counts(db: DbSession, user: CurrentUser):
    """Count calls by status.

    Every call by status, per client key, per server, and per pool key, over
    all time. Queued and running are counts right now. Get call stats gives
    the same counts over a window."""
    return calls.counts(db)
