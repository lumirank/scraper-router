import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, aliased

from db.models import (
    CALL_ACTIVE_STATUSES,
    CALL_URL_MAX_LENGTH,
    ApiKey,
    FirecrawlCall,
    FirecrawlCallPayload,
    FirecrawlJob,
    FirecrawlKey,
    Worker,
)


def start_firecrawl_call(
    session: Session,
    api_key_id: uuid.UUID,
    operation: str,
    url: str | None,
    status: str,
    stage: str | None,
    request_body: dict,
) -> int:
    """Store a call as it comes in, with its request body; returns the id."""
    now = datetime.now(UTC)
    call = FirecrawlCall(
        api_key_id=api_key_id,
        operation=operation,
        url=_jsonb_safe(url[:CALL_URL_MAX_LENGTH]) if url else None,
        status=status,
        stage=stage,
        queued_at=now if status == "queued" else None,
        started_at=now,
        updated_at=now,
    )
    session.add(call)
    session.flush()
    session.add(
        FirecrawlCallPayload(call_id=call.id, request=_jsonb_safe(request_body))
    )
    session.commit()
    return call.id


def update_firecrawl_call(session: Session, call_id: int, **fields):
    """Write a change of a call that runs; stamps updated_at."""
    if "worker_attempts" in fields:
        fields["worker_attempts"] = _jsonb_safe(fields["worker_attempts"])
    session.execute(
        update(FirecrawlCall)
        .where(FirecrawlCall.id == call_id)
        .values(**fields, updated_at=datetime.now(UTC))
    )
    session.commit()


def touch_firecrawl_calls(session: Session, call_ids: list[int]) -> int:
    """Stamp updated_at on the calls of this list that have not ended."""
    result = session.execute(
        update(FirecrawlCall)
        .where(
            FirecrawlCall.id.in_(call_ids),
            FirecrawlCall.status.in_(CALL_ACTIVE_STATUSES),
        )
        .values(updated_at=datetime.now(UTC))
    )
    session.commit()
    return result.rowcount


def finish_firecrawl_call(
    session: Session,
    call_id: int,
    firecrawl_key_id: uuid.UUID | None,
    key_attempts: list[dict],
    served_by: str | None,
    worker_id: uuid.UUID | None,
    worker_error: str | None,
    worker_attempts: list[dict],
    queued_ms: int,
    retries: int,
    self_hosted_error: str | None,
    status_code: int,
    error: str | None,
    response_body: dict,
):
    """Store how a call ended, and the reply the client got."""
    now = datetime.now(UTC)
    session.execute(
        update(FirecrawlCall)
        .where(FirecrawlCall.id == call_id)
        .values(
            status="completed" if status_code < 400 else "failed",
            queued_at=None,
            firecrawl_key_id=firecrawl_key_id,
            attempts=len(key_attempts),
            key_attempts=key_attempts,
            served_by=served_by,
            worker_id=worker_id,
            worker_error=_jsonb_safe(worker_error),
            worker_attempts=_jsonb_safe(worker_attempts),
            queued_ms=queued_ms,
            retries=retries,
            self_hosted_error=self_hosted_error,
            status_code=status_code,
            duration_ms=_ms_since_start(now),
            finished_at=now,
            updated_at=now,
            error=error,
        )
    )
    session.execute(
        update(FirecrawlCallPayload)
        .where(FirecrawlCallPayload.call_id == call_id)
        .values(response=_jsonb_safe(response_body))
    )
    session.commit()


def _ms_since_start(now: datetime):
    """SQL: milliseconds from the row's started_at to now."""
    return func.round(func.extract("epoch", now - FirecrawlCall.started_at) * 1000)


def fail_unfinished_calls(session: Session, error: str) -> int:
    """End every queued or running call as failed; the server start calls it."""
    now = datetime.now(UTC)
    result = session.execute(
        update(FirecrawlCall)
        .where(FirecrawlCall.status.in_(CALL_ACTIVE_STATUSES))
        .values(
            status="failed",
            queued_at=None,
            error=error,
            finished_at=now,
            updated_at=now,
            duration_ms=_ms_since_start(now),
        )
    )
    session.commit()
    return result.rowcount


def list_firecrawl_calls(
    session: Session,
    limit: int,
    offset: int = 0,
    active: bool = False,
    statuses: list[str] | None = None,
    operation: str | None = None,
    served_by: str | None = None,
    client_name: str | None = None,
    worker_name: str | None = None,
    text: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> tuple[int, list[tuple[FirecrawlCall, ApiKey, str | None, str | None]]]:
    """Matching calls with the client key, last pool key, and worker names.

    Returns the match count and 1 page, last updated first; active: only
    queued and running, oldest first. served_by "none":
    ended calls nobody replied to. worker_name matches any worker that tried it."""
    client = aliased(ApiKey)
    pool_key = aliased(FirecrawlKey)
    is_active = FirecrawlCall.status.in_(CALL_ACTIVE_STATUSES)
    conditions = []
    if active:
        conditions.append(is_active)
    if statuses:
        conditions.append(FirecrawlCall.status.in_(statuses))
    if operation:
        conditions.append(FirecrawlCall.operation == operation)
    if served_by == "none":
        conditions.append(FirecrawlCall.served_by.is_(None) & ~is_active)
    elif served_by:
        conditions.append(FirecrawlCall.served_by == served_by)
    if client_name:
        conditions.append(client.name == client_name)
    if worker_name:
        conditions.append(
            (Worker.name == worker_name)
            | FirecrawlCall.worker_attempts.contains([{"name": worker_name}])
        )
    if text:
        conditions.append(FirecrawlCall.url.icontains(text, autoescape=True))
    if since:
        conditions.append(FirecrawlCall.started_at >= since)
    if until:
        conditions.append(FirecrawlCall.started_at < until)
    query = (
        select(FirecrawlCall, client, pool_key.name, Worker.name)
        .join(client, client.id == FirecrawlCall.api_key_id)
        .outerjoin(pool_key, pool_key.id == FirecrawlCall.firecrawl_key_id)
        .outerjoin(Worker, Worker.id == FirecrawlCall.worker_id)
        .where(*conditions)
    )
    total = session.scalar(select(func.count()).select_from(query.subquery()))
    if active:
        query = query.order_by(FirecrawlCall.id)
    else:
        query = query.order_by(FirecrawlCall.updated_at.desc(), FirecrawlCall.id.desc())
    rows = session.execute(query.offset(offset).limit(limit))
    return total, [tuple(row) for row in rows]


def get_firecrawl_call(
    session: Session, call_id: int
) -> (
    tuple[FirecrawlCall, ApiKey, str | None, str | None, FirecrawlCallPayload | None]
    | None
):
    """1 call with the client key, last pool key and worker names, and payload."""
    client = aliased(ApiKey)
    pool_key = aliased(FirecrawlKey)
    row = session.execute(
        select(FirecrawlCall, client, pool_key.name, Worker.name, FirecrawlCallPayload)
        .join(client, client.id == FirecrawlCall.api_key_id)
        .outerjoin(pool_key, pool_key.id == FirecrawlCall.firecrawl_key_id)
        .outerjoin(Worker, Worker.id == FirecrawlCall.worker_id)
        .outerjoin(
            FirecrawlCallPayload, FirecrawlCallPayload.call_id == FirecrawlCall.id
        )
        .where(FirecrawlCall.id == call_id)
    ).first()
    return tuple(row) if row else None


def delete_old_call_payloads(session: Session, created_before: datetime) -> int:
    """Delete payloads older than this time; the call rows stay."""
    result = session.execute(
        delete(FirecrawlCallPayload).where(
            FirecrawlCallPayload.created_at < created_before
        )
    )
    session.commit()
    return result.rowcount


def _jsonb_safe(value):
    """Drop NUL characters, which Postgres TEXT and JSONB reject."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, dict):
        return {_jsonb_safe(k): _jsonb_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonb_safe(item) for item in value]
    return value


def create_firecrawl_job(
    session: Session,
    api_key_id: uuid.UUID,
    firecrawl_job_id: str,
    served_by: str,
    firecrawl_key_id: uuid.UUID | None,
) -> FirecrawlJob:
    """Store a started crawl, so its polls reach the Firecrawl that runs it."""
    job = FirecrawlJob(
        api_key_id=api_key_id,
        firecrawl_job_id=firecrawl_job_id,
        served_by=served_by,
        firecrawl_key_id=firecrawl_key_id,
    )
    session.add(job)
    session.commit()
    return job


def get_client_firecrawl_job(
    session: Session, job_id: uuid.UUID, api_key_id: uuid.UUID
) -> FirecrawlJob | None:
    """The crawl with this id that this client key started; None for any other."""
    return session.scalar(
        select(FirecrawlJob).where(
            FirecrawlJob.id == job_id, FirecrawlJob.api_key_id == api_key_id
        )
    )


def set_firecrawl_job_status(session: Session, job: FirecrawlJob, status: str):
    """Save the status the last poll saw."""
    job.status = status[:16]
    session.commit()
