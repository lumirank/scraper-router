"""Run a request on the worker pool and read how each worker try ended."""

from collections.abc import Callable

from sqlalchemy.exc import SQLAlchemyError

from core.enums import WorkerOutcome
from core.errors import ErrorCode, Failure
from db import ApiKey, SessionLocal
from providers.firecrawl.client import http_timeout_seconds
from repos import record_worker_result
from services import request_proxy
from services.operations import ProviderOperation
from services.worker_hub import JobRun, WorkerResult, worker_hub
from utils.logger import get_logger

logger = get_logger(__name__)


def run_on_worker(
    run: ProviderOperation,
    api_key: ApiKey,
    fields: dict,
    provider_body: dict,
    job_id: str | None,
    on_event: Callable[..., None],
) -> JobRun:
    """Run on the worker pool; a failed job moves to the next worker.

    Each worker's result in order; empty when no worker was connected."""
    # Crawl4AI bodies carry the page timeout in their config; Firecrawl's in `timeout`
    timeout = http_timeout_seconds({"timeout": fields.get("timeout_ms")})
    message = run.worker_message(provider_body)
    if fields.get("proxy"):
        message["proxy"] = request_proxy.worker_message(fields["proxy"])
    return worker_hub.run(
        run.operation,
        fields.get("url") or fields.get("query") or "",
        api_key.name,
        message,
        lambda data: run.read_worker(data, fields, provider_body),
        timeout,
        job_id,
        on_event,
    )


def worker_failure(provider: str, results: list[WorkerResult]) -> Failure:
    """The failure for a workers-only provider once every worker failed the job."""
    if not results:
        return Failure(
            503, ErrorCode.NO_PROVIDER_AVAILABLE, f"No worker took the {provider} job"
        )
    last = results[-1]
    if last.outcome == WorkerOutcome.TIMEOUT:
        return Failure(504, ErrorCode.PROVIDER_TIMEOUT, f"{provider}: {last.error}")
    return Failure(
        502, ErrorCode.PROVIDER_FAILED, f"{provider}: {worker_errors(results)}"
    )


def worker_errors(results: list[WorkerResult]) -> str | None:
    """Errors of the workers that failed, 1 per worker; None when none failed."""
    errors = [f"{r.name}: {r.outcome} {r.error}" for r in results if r.error]
    return "; ".join(errors) or None


def record_worker(result: WorkerResult):
    """Add the job outcome to the worker's counts; a database error only logs."""
    try:
        with SessionLocal() as session:
            record_worker_result(
                session, result.worker_id, result.outcome, result.error
            )
    except SQLAlchemyError as e:
        logger.error(f"Worker count write failed: {e}")
