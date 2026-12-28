"""The call log, call counts, and call stats."""

from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from core.enums import WorkerOutcome
from db import ApiKey
from repos import call_counts, get_call, list_calls
from schemas import (
    CallCountsOut,
    CallDetail,
    CallOut,
    CallPage,
    KeyAttemptOut,
    StatsOut,
    WorkerAttemptOut,
)
from services.stats import window_stats


def list_page(db: Session, limit: int, offset: int, **filters) -> CallPage:
    total, rows = list_calls(db, limit, offset, **filters)
    return CallPage(
        total=total, offset=offset, limit=limit, calls=[call_out(*r) for r in rows]
    )


def detail(db: Session, call_id: int) -> CallDetail:
    row = get_call(db, call_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Call not found")
    *call_row, payload = row
    return CallDetail(
        **call_out(*call_row).model_dump(),
        request=payload.request if payload else None,
        response=payload.response if payload else None,
    )


def stats(db: Session, minutes: int) -> StatsOut:
    return StatsOut(**window_stats(db, minutes))


def counts(db: Session) -> CallCountsOut:
    return call_counts(db)


def call_out(call, client: ApiKey, pool_key: str | None, worker: str | None) -> CallOut:
    """A call row as the API shows it; queue wait includes the current wait."""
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
        provider_keys=[
            KeyAttemptOut(name=a["name"], key_hint=a["key_hint"], outcome=a["outcome"])
            for a in call.key_attempts
        ],
        url=call.url,
        provider_key=pool_key,
        attempts=call.attempts,
        cache_status=call.cache_status,
        served_by=call.served_by,
        served_by_instance_id=call.served_by_instance_id,
        worker=worker,
        worker_error=call.worker_error,
        worker_attempts=[
            WorkerAttemptOut(**{k: a.get(k) for k in WorkerAttemptOut.model_fields})
            for a in call.worker_attempts
        ],
        failed_workers=[
            a["name"] for a in call.worker_attempts if a["outcome"] != WorkerOutcome.OK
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
