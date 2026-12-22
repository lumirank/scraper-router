"""Run 1 scraper request: route it, run it, log it, and build the reply."""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from core.enums import CallStatus, Operation, ServedBy, WorkerOutcome
from core.errors import INVALID_KEY, ErrorCode, Failure, error_body
from db import ApiKey
from providers import PROVIDER_SPECS
from providers.firecrawl import client as firecrawl_client
from providers.firecrawl.client import SelfHostedError, post_self_hosted
from providers.firecrawl.key_pool import KeyAttempt
from schemas import DocModel
from services import call_log, routing
from services.firecrawl_runner import run_on_pool
from services.operations import ProviderOperation
from services.worker_hub import (
    JobCancelledError,
    WorkerResult,
    attempt_view,
    worker_hub,
)
from services.worker_runner import (
    record_worker,
    run_on_worker,
    worker_errors,
    worker_failure,
)
from utils.active_calls import active_calls
from utils.logger import get_logger

logger = get_logger(__name__)

# Turns a crawl start's data into the reply data: data, served_by, pool key id
Finish = Callable[[dict, str, uuid.UUID | None], dict]


@dataclass(frozen=True)
class Reply:
    """The reply body, and the failure behind it when the request failed."""

    content: dict
    failure: Failure | None = None


def run_request(
    db: Session,
    api_key: ApiKey | None,
    operation: Operation,
    body: DocModel,
    finish: Finish | None = None,
) -> Reply:
    """Route the request to a provider, then run it there; log each change."""
    if api_key is None:
        return Reply(error_body(INVALID_KEY), INVALID_KEY)
    fields = body.model_dump(mode="json")
    run = routing.choose(db, operation, fields, body.provider)
    if isinstance(run, Failure):
        return Reply(error_body(run), run)

    provider_body = run.build(fields)
    target = fields.get("url") or fields.get("query")
    workers_only = PROVIDER_SPECS[run.provider].workers_only
    skip_reason = (
        None
        if workers_only
        else firecrawl_client.self_hosted_skip_reason(
            run.operation, run.formats(fields)
        )
    )
    use_workers = (
        skip_reason is None
        and run.worker_message is not None
        and worker_hub.serves(run.provider)
    )
    if use_workers:
        stage = ServedBy.WORKER
    elif firecrawl_client.SELF_HOSTED_FIRECRAWL_URL and skip_reason is None:
        stage = ServedBy.SELF_HOSTED
    else:
        stage = ServedBy.FIRECRAWL_API
    call_id = call_log.start(
        db,
        api_key.id,
        run.operation.value,
        run.provider.value,
        target,
        (CallStatus.QUEUED if use_workers else CallStatus.RUNNING).value,
        stage.value,
        body.model_dump(mode="json", exclude_unset=True),
    )
    if call_id is not None:
        active_calls.add(call_id)
    try:
        return _run_call(
            db,
            api_key,
            run,
            fields,
            provider_body,
            finish,
            call_id,
            skip_reason,
            use_workers,
        )
    finally:
        if call_id is not None:
            active_calls.remove(call_id)


def _run_call(
    db: Session,
    api_key: ApiKey,
    run: ProviderOperation,
    fields: dict,
    provider_body: dict,
    finish: Finish | None,
    call_id: int | None,
    skip_reason: str | None,
    use_workers: bool,
) -> Reply:
    """run_request after the call row exists: workers, self-hosted, pool."""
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
            call_log.update(
                db,
                call_id,
                status=CallStatus.RUNNING.value,
                stage=ServedBy.WORKER.value,
                worker_id=worker_id,
                queued_at=None,
                queued_ms=waited_ms,
                retries=len(done),
            )
        elif kind == "try":
            done.append(args[0])
            call_log.update(
                db,
                call_id,
                worker_attempts=[attempt_view(r) for r in done],
                worker_error=worker_errors(done),
            )
        else:
            call_log.update(
                db,
                call_id,
                status=CallStatus.QUEUED.value,
                worker_id=None,
                queued_at=datetime.now(UTC),
            )

    if use_workers:
        job_id = str(call_id) if call_id is not None else None
        try:
            job = run_on_worker(
                run, api_key, fields, provider_body, job_id, on_job_event
            )
            worker_results, queued_ms = job.results, job.queued_ms
        except JobCancelledError as e:
            worker_results, queued_ms = e.results, e.queued_ms
            outcome = Failure(503, ErrorCode.JOB_CANCELLED, f"Request {e}")
        for result in worker_results:
            record_worker(result)
            if result.outcome == WorkerOutcome.OK:
                outcome, served_by = result.data, ServedBy.WORKER
            else:
                logger.warning(f"Worker {result.name} {result.outcome}: {result.error}")
    tries = [attempt_view(r) for r in worker_results]

    if outcome is None and PROVIDER_SPECS[run.provider].workers_only:
        outcome = worker_failure(run.provider, worker_results)

    if (
        firecrawl_client.SELF_HOSTED_FIRECRAWL_URL
        and outcome is None
        and not worker_results
        and skip_reason is None
    ):
        call_log.move(db, call_id, ServedBy.SELF_HOSTED.value, tries, queued_ms)
        self_hosted_tried = True
        try:
            outcome = post_self_hosted(run.operation, provider_body, run.read)
            served_by = ServedBy.SELF_HOSTED
        except SelfHostedError as e:
            self_hosted_error = str(e)
            logger.warning(f"{e}; falling back to the key pool")

    if outcome is None:
        call_log.move(
            db,
            call_id,
            ServedBy.FIRECRAWL_API.value,
            tries,
            queued_ms,
            retries=len(worker_results) + self_hosted_tried,
            self_hosted_error=self_hosted_error,
        )
        outcome, replied = run_on_pool(
            db,
            run,
            provider_body,
            attempts,
            # The row names the key the call runs on, so per key counts see it
            on_take=lambda a: call_log.update(
                db, call_id, firecrawl_key_id=a.key_id, attempts=len(attempts)
            ),
        )
        if replied:
            served_by = ServedBy.FIRECRAWL_API

    pool_key_id = attempts[-1].key_id if attempts else None
    if isinstance(outcome, Failure):
        status_code, error, content = outcome.status_code, outcome.message, None
    else:
        if finish:
            outcome = finish(outcome, served_by, pool_key_id)
        status_code, error = 200, None
        content = {
            "success": True,
            "call_id": None,
            "provider": run.provider.value,
            "served_by": served_by.value,
            "data": outcome,
        }
    content = content or error_body(outcome)

    try_count = len(worker_results) + self_hosted_tried + len(attempts)
    if call_id is not None and call_log.finish(
        db,
        call_id,
        attempts,
        pool_key_id,
        served_by=served_by.value if served_by else None,
        worker_id=worker_results[-1].worker_id if worker_results else None,
        worker_error=worker_errors(worker_results),
        worker_attempts=tries,
        queued_ms=queued_ms,
        retries=max(try_count - 1, 0),
        self_hosted_error=self_hosted_error,
        status_code=status_code,
        error=error,
        response_body={k: v for k, v in content.items() if k != "call_id"},
    ):
        content["call_id"] = call_id
    return Reply(content, outcome if isinstance(outcome, Failure) else None)
