"""Run 1 scraper request: pick providers, run them in order, log it, build the reply."""

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from core.enums import CacheStatus, CallStatus, Operation, ServedBy, WorkerOutcome
from core.errors import INVALID_KEY, ErrorCode, Failure, error_body
from db import ApiKey, CachedResponse
from providers import PROVIDER_SPECS
from providers.firecrawl import client as firecrawl_client
from providers.firecrawl.client import SelfHostedError, post_self_hosted
from providers.key_pool import KeyAttempt
from schemas import DocModel
from services import call_log, request_proxy, response_cache, routing
from services.operations import ProviderOperation
from services.pool_runner import run_on_pool
from services.worker_hub import JobCancelledError, WorkerResult, attempt_view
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
# Failures that end the request: the next provider would get the same answer
FINAL_CODES = (ErrorCode.PROVIDER_REJECTED, ErrorCode.JOB_CANCELLED)


@dataclass(frozen=True)
class Reply:
    """The reply body, and the failure behind it when the request failed."""

    content: dict
    failure: Failure | None = None


@dataclass
class Tries:
    """Every try of 1 call, over every provider, in order."""

    workers: list[WorkerResult] = field(default_factory=list)
    keys: list[KeyAttempt] = field(default_factory=list)
    self_hosted: int = 0
    self_hosted_error: str | None = None
    queued_ms: int = 0

    def count(self) -> int:
        return len(self.workers) + self.self_hosted + len(self.keys)


@dataclass
class Served:
    """Who replied: the provider, the server kind, and the instance."""

    provider: str
    served_by: ServedBy
    instance_id: str | None
    # True: a pool key served it; a crawl start stores the key
    pool_key_used: bool = False


def self_hosted_instance() -> str:
    """The host name of SELF_HOSTED_FIRECRAWL_URL, as served_by_instance_id."""
    url = firecrawl_client.SELF_HOSTED_FIRECRAWL_URL
    return urlparse(url).hostname or url


def run_request(
    db: Session,
    api_key: ApiKey | None,
    operation: Operation,
    body: DocModel,
    finish: Finish | None = None,
) -> Reply:
    """Run the request on its candidate providers in order; log each change."""
    if api_key is None:
        return Reply(error_body(INVALID_KEY), INVALID_KEY)
    fields = body.model_dump(mode="json", exclude={"proxy", "proxy_id"})
    proxy = request_proxy.resolve(db, body)
    if isinstance(proxy, Failure):
        return Reply(error_body(proxy), proxy)
    if proxy is not None:
        fields["proxy"] = proxy
    runs = routing.supported(
        operation, fields, body.provider_list(), body.provider_fallback
    )
    if isinstance(runs, Failure):
        return Reply(error_body(runs), runs)

    target = fields.get("url") or fields.get("query")
    request_body = request_proxy.hide_password(
        body.model_dump(mode="json", exclude_unset=True)
    )
    ttl = response_cache.active_ttl(db, operation)
    cache_key, cache_status = None, None
    if ttl > 0:
        cache_key = response_cache.cache_key(operation, fields)
        cache_status = CacheStatus.IGNORED
        if not fields["ignore_cache"]:
            providers = [r.provider.value for r in runs]
            entry = response_cache.lookup(db, cache_key, providers, ttl)
            if entry is not None:
                return _cached_reply(
                    db, api_key, operation, target, request_body, entry
                )
            cache_status = CacheStatus.MISS

    run, skipped = routing.next_available(db, runs)
    if run is None:
        status_code, code = 503, ErrorCode.NO_PROVIDER_AVAILABLE
        if routing.out_of_credits(db, runs):
            status_code, code = 402, ErrorCode.POOL_OUT_OF_CREDITS
        failure = Failure(
            status_code,
            code,
            f"No {'' if body.provider_fallback else 'listed '}provider can run this "
            "request now: " + "; ".join(skipped),
        )
        return Reply(error_body(failure), failure)

    use_workers = routing.uses_workers(run)
    call_id = call_log.start(
        db,
        api_key.id,
        operation.value,
        run.provider.value,
        target,
        (CallStatus.QUEUED if use_workers else CallStatus.RUNNING).value,
        _stage(run, use_workers).value,
        request_body,
        cache_status.value if cache_status else None,
    )
    if call_id is not None:
        active_calls.add(call_id)
    try:
        reply = _run_call(db, api_key, runs, run, fields, finish, call_id)
    finally:
        if call_id is not None:
            active_calls.remove(call_id)
    if cache_key is not None and reply.failure is None:
        content = reply.content
        response_cache.store(
            db, cache_key, operation, target, content["provider"], content["data"]
        )
    return reply


def _cached_reply(
    db: Session,
    api_key: ApiKey,
    operation: Operation,
    target: str,
    request_body: dict,
    entry: CachedResponse,
) -> Reply:
    """The reply from a cache entry, with its own call row."""
    content = {
        "success": True,
        "call_id": None,
        "provider": entry.provider,
        "served_by": ServedBy.CACHE.value,
        "served_by_instance_id": None,
        "cached_at": entry.created_at.isoformat(),
        "data": entry.data,
    }
    call_id = call_log.start(
        db,
        api_key.id,
        operation.value,
        entry.provider,
        target,
        CallStatus.RUNNING.value,
        ServedBy.CACHE.value,
        request_body,
        CacheStatus.HIT.value,
    )
    if call_id is not None and call_log.finish(
        db,
        call_id,
        [],
        None,
        provider=entry.provider,
        served_by=ServedBy.CACHE.value,
        served_by_instance_id=None,
        worker_id=None,
        worker_error=None,
        worker_attempts=[],
        queued_ms=0,
        retries=0,
        self_hosted_error=None,
        status_code=200,
        error=None,
        response_body={k: v for k, v in content.items() if k != "call_id"},
    ):
        content["call_id"] = call_id
    return Reply(content)


def _stage(run: ProviderOperation, use_workers: bool) -> ServedBy:
    """Where a provider runs first: its workers, the self-hosted URL, or the pool."""
    if use_workers:
        return ServedBy.WORKER
    if PROVIDER_SPECS[run.provider].pool:
        return ServedBy.CLOUD_API
    return ServedBy.SELF_HOSTED


def _run_call(
    db: Session,
    api_key: ApiKey,
    runs: list[ProviderOperation],
    run: ProviderOperation,
    fields: dict,
    finish: Finish | None,
    call_id: int | None,
) -> Reply:
    """Each available provider in order, until 1 serves it or a final failure."""
    tries = Tries()
    outcome: dict | Failure | None = None
    served: Served | None = None
    while run is not None:
        provider_body = run.build(fields)
        outcome, served = _run_provider(
            db, api_key, run, fields, provider_body, call_id, tries
        )
        if not isinstance(outcome, Failure) or outcome.code in FINAL_CODES:
            break
        logger.warning(f"{run.provider} failed: {outcome.message}")
        rest = runs[runs.index(run) + 1 :]
        next_run, _ = routing.next_available(db, rest)
        if next_run is None:
            break
        run = next_run
        call_log.update(db, call_id, provider=run.provider.value)

    if isinstance(outcome, Failure):
        status_code, error = outcome.status_code, outcome.message
        content = error_body(outcome)
    else:
        pool_key_id = tries.keys[-1].key_id if served.pool_key_used else None
        if finish:
            outcome = finish(outcome, served.served_by.value, pool_key_id)
        status_code, error = 200, None
        content = {
            "success": True,
            "call_id": None,
            "provider": served.provider,
            "served_by": served.served_by.value,
            "served_by_instance_id": served.instance_id,
            "data": outcome,
        }
        if run.operation in response_cache.CACHED_OPERATIONS:
            content["cached_at"] = None

    worker_views = [attempt_view(r) for r in tries.workers]
    if call_id is not None and call_log.finish(
        db,
        call_id,
        tries.keys,
        tries.keys[-1].key_id if tries.keys else None,
        provider=(served.provider if served else run.provider.value),
        served_by=served.served_by.value if served else None,
        served_by_instance_id=served.instance_id if served else None,
        worker_id=tries.workers[-1].worker_id if tries.workers else None,
        worker_error=worker_errors(tries.workers),
        worker_attempts=worker_views,
        queued_ms=tries.queued_ms,
        retries=max(tries.count() - 1, 0),
        self_hosted_error=tries.self_hosted_error,
        status_code=status_code,
        error=error,
        response_body={k: v for k, v in content.items() if k != "call_id"},
    ):
        content["call_id"] = call_id
    return Reply(content, outcome if isinstance(outcome, Failure) else None)


def _run_provider(
    db: Session,
    api_key: ApiKey,
    run: ProviderOperation,
    fields: dict,
    provider_body: dict,
    call_id: int | None,
    tries: Tries,
) -> tuple[dict | Failure, Served | None]:
    """1 provider: its workers, then its self-hosted URL or the pool."""
    spec = PROVIDER_SPECS[run.provider]
    provider = run.provider.value
    failure: Failure | None = None

    if routing.uses_workers(run):
        results, cancelled = _run_workers(
            db, api_key, run, fields, provider_body, call_id, tries
        )
        for result in results:
            if result.outcome == WorkerOutcome.OK:
                return result.data, Served(provider, ServedBy.WORKER, result.name)
        if cancelled is not None:
            return cancelled, None
        if results:
            failure = worker_failure(provider, results)

    if spec.self_hosted and firecrawl_client.SELF_HOSTED_FIRECRAWL_URL:
        call_log.move(
            db,
            call_id,
            ServedBy.SELF_HOSTED.value,
            [attempt_view(r) for r in tries.workers],
            tries.queued_ms,
            provider=provider,
        )
        tries.self_hosted += 1
        try:
            data = post_self_hosted(run.operation, provider_body, run.read)
            return data, Served(provider, ServedBy.SELF_HOSTED, self_hosted_instance())
        except SelfHostedError as e:
            tries.self_hosted_error = str(e)
            failure = Failure(502, ErrorCode.PROVIDER_FAILED, str(e))

    if spec.pool:
        call_log.move(
            db,
            call_id,
            ServedBy.CLOUD_API.value,
            [attempt_view(r) for r in tries.workers],
            tries.queued_ms,
            provider=provider,
            retries=tries.count(),
            self_hosted_error=tries.self_hosted_error,
        )
        outcome = run_on_pool(
            db,
            run,
            fields,
            provider_body,
            tries.keys,
            # The row names the key the call runs on, so per key counts see it
            on_take=lambda a: call_log.update(
                db, call_id, provider_key_id=a.key_id, attempts=len(tries.keys)
            ),
        )
        if isinstance(outcome, Failure):
            return outcome, None
        key_id = str(tries.keys[-1].key_id)
        return outcome, Served(provider, ServedBy.CLOUD_API, key_id, pool_key_used=True)

    return failure or worker_failure(provider, []), None


def _run_workers(
    db: Session,
    api_key: ApiKey,
    run: ProviderOperation,
    fields: dict,
    provider_body: dict,
    call_id: int | None,
    tries: Tries,
) -> tuple[list[WorkerResult], Failure | None]:
    """The provider's worker tries; a cancel comes back as its failure."""
    # Worker tries of this provider so far, as the hub reports them
    done: list[WorkerResult] = []
    earlier = list(tries.workers)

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
                queued_ms=tries.queued_ms + waited_ms,
                retries=len(earlier) + len(done),
            )
        elif kind == "try":
            done.append(args[0])
            call_log.update(
                db,
                call_id,
                worker_attempts=[attempt_view(r) for r in earlier + done],
                worker_error=worker_errors(earlier + done),
            )
        else:
            call_log.update(
                db,
                call_id,
                status=CallStatus.QUEUED.value,
                worker_id=None,
                queued_at=datetime.now(UTC),
            )

    call_log.update(
        db,
        call_id,
        provider=run.provider.value,
        status=CallStatus.QUEUED.value,
        stage=ServedBy.WORKER.value,
        queued_at=datetime.now(UTC),
    )
    job_id = str(call_id) if call_id is not None else None
    cancelled = None
    try:
        job = run_on_worker(run, api_key, fields, provider_body, job_id, on_job_event)
        results, queued_ms = job.results, job.queued_ms
    except JobCancelledError as e:
        results, queued_ms = e.results, e.queued_ms
        cancelled = Failure(503, ErrorCode.JOB_CANCELLED, f"Request {e}")
    for result in results:
        record_worker(result)
        if result.outcome != WorkerOutcome.OK:
            logger.warning(f"Worker {result.name} {result.outcome}: {result.error}")
    tries.workers += results
    tries.queued_ms += queued_ms
    return results, cancelled
