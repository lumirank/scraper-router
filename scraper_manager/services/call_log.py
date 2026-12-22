"""Call row writes; a database error only logs, and the call still runs."""

import uuid

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from providers.firecrawl.key_pool import KeyAttempt
from repos import finish_call, start_call, update_call
from utils.logger import get_logger

logger = get_logger(__name__)


def start(db: Session, *args) -> int | None:
    """Store the call as it comes in; None when Postgres fails, and the call runs."""
    try:
        return start_call(db, *args)
    except SQLAlchemyError as e:
        db.rollback()
        logger.error(f"Call log write failed, the call still runs: {e}")
        return None


def update(db: Session, call_id: int | None, **fields):
    """Write a change of a running call."""
    if call_id is None:
        return
    try:
        update_call(db, call_id, **fields)
    except SQLAlchemyError as e:
        db.rollback()
        logger.error(f"Call {call_id} update failed: {e}")


def move(
    db: Session,
    call_id: int | None,
    stage: str,
    tries: list[dict],
    queued_ms: int,
    **fields,
):
    """Write a call's move to the self-hosted Firecrawl or the key pool."""
    update(
        db,
        call_id,
        status="running",
        stage=stage,
        queued_at=None,
        worker_attempts=tries,
        queued_ms=queued_ms,
        **fields,
    )


def finish(
    db: Session,
    call_id: int,
    attempts: list[KeyAttempt],
    pool_key_id: uuid.UUID | None,
    **fields,
) -> bool:
    """Write the call's end; False when Postgres fails."""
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
            **fields,
        )
        return True
    except SQLAlchemyError as e:
        db.rollback()
        logger.error(f"Call {call_id} end write failed, reply still sent: {e}")
        return False
