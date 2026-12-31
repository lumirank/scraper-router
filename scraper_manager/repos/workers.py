import uuid
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from db.models import ApiKey, Worker

# Worker attempt outcomes that count as a failed job
WORKER_FAILED_OUTCOMES = ("failed", "timeout", "disconnected")


def set_worker_online(
    session: Session,
    api_key_id: uuid.UUID,
    name: str,
    concurrency: int,
    providers: list[str],
) -> tuple[uuid.UUID, bool, bool]:
    """Upsert the worker from a hello; its id, enabled, and if the server sets its
    proxy."""
    now = datetime.now(UTC)
    values = {
        "online": True,
        "concurrency": concurrency,
        "providers": providers,
        "connected_at": now,
        "last_seen_at": now,
    }
    row = session.execute(
        insert(Worker)
        .values(id=uuid.uuid4(), api_key_id=api_key_id, name=name, **values)
        .on_conflict_do_update(constraint="uq_workers_api_key_id_name", set_=values)
        .returning(Worker.id, Worker.enabled, Worker.proxy_state)
    ).one()
    session.commit()
    return row.id, row.enabled, row.proxy_state is not None


def set_worker_offline(session: Session, worker_id: uuid.UUID):
    session.execute(
        update(Worker)
        .where(Worker.id == worker_id)
        .values(online=False, last_seen_at=datetime.now(UTC))
    )
    session.commit()


def set_worker_enabled(
    session: Session, worker_id: uuid.UUID, enabled: bool
) -> tuple[Worker, ApiKey] | None:
    """Enable or disable a worker; None when no such worker."""
    worker = session.get(Worker, worker_id)
    if worker is None:
        return None
    worker.enabled = enabled
    session.commit()
    return worker, session.get(ApiKey, worker.api_key_id)


def set_all_workers_offline(session: Session):
    """Mark every worker offline; the server holds no websocket at start."""
    session.execute(update(Worker).where(Worker.online).values(online=False))
    session.commit()


def record_worker_result(
    session: Session, worker_id: uuid.UUID, outcome: str, error: str | None
):
    """Add 1 job outcome to the worker's counts."""
    values = {"last_seen_at": datetime.now(UTC)}
    if outcome == "ok":
        values["jobs_completed"] = Worker.jobs_completed + 1
    elif outcome == "rejected":
        values["jobs_rejected"] = Worker.jobs_rejected + 1
    if outcome in WORKER_FAILED_OUTCOMES:
        values["jobs_failed"] = Worker.jobs_failed + 1
    if outcome != "ok" and error:
        values["last_error"] = error.replace("\x00", "")
    session.execute(update(Worker).where(Worker.id == worker_id).values(**values))
    session.commit()


def list_workers(session: Session) -> list[tuple[Worker, ApiKey]]:
    """Online workers first, then by name, with the worker key; a deleted key hides its."""
    rows = session.execute(
        select(Worker, ApiKey)
        .join(ApiKey, ApiKey.id == Worker.api_key_id)
        .where(ApiKey.deleted_at.is_(None))
        .order_by(Worker.online.desc(), Worker.name)
    )
    return [tuple(row) for row in rows]
