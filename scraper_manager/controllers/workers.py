"""Workers and the jobs they run, from the database and the live hub."""

import uuid
from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from core.enums import WorkerStatus
from db import ApiKey
from repos import list_workers, set_worker_enabled
from schemas import WorkerJobOut, WorkerOut
from services.worker_hub import worker_hub


def list_all(db: Session) -> list[WorkerOut]:
    live = hub_snapshot()["workers"]
    return [
        worker_out(worker, api_key, live.get(worker.id))
        for worker, api_key in list_workers(db)
    ]


def set_enabled(db: Session, worker_id: uuid.UUID, enabled: bool) -> WorkerOut:
    row = set_worker_enabled(db, worker_id, enabled)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Worker not found")
    if worker_hub.loop is not None:
        worker_hub.call(worker_hub.set_enabled, worker_id, enabled)
    return worker_out(*row, hub_snapshot()["workers"].get(worker_id))


def list_jobs() -> list[WorkerJobOut]:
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
        for job in hub_snapshot()["jobs"]
    ]


def cancel_job(job_id: str):
    if not worker_hub.has_workers() or not worker_hub.call(worker_hub.cancel, job_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No queued job with this id")


def send_job_to_worker(job_id: str, worker_id: uuid.UUID):
    if not worker_hub.has_workers() or not worker_hub.call(
        worker_hub.send_to_worker, job_id, worker_id
    ):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "No queued job with this id, or the worker can't take it",
        )


def send_job_to_cloud(job_id: str):
    if not worker_hub.has_workers() or not worker_hub.call(
        worker_hub.send_to_cloud, job_id
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No queued job with this id")


def hub_snapshot() -> dict:
    if worker_hub.loop is None:
        return {"workers": {}, "jobs": []}
    return worker_hub.call(worker_hub.snapshot)


def worker_out(worker, api_key: ApiKey, live: dict | None) -> WorkerOut:
    """A worker row plus its live state; offline when no connection holds it."""
    if live is None:
        state = WorkerStatus.OFFLINE
    elif not live["enabled"]:
        state = WorkerStatus.DISABLED
    elif not live["healthy"]:
        state = WorkerStatus.UNHEALTHY
    elif live["cooldown_seconds"]:
        state = WorkerStatus.COOLDOWN
    elif live["free_slots"] == 0:
        state = WorkerStatus.BUSY
    else:
        state = WorkerStatus.READY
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
