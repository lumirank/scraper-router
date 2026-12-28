"""The call log, call counts, and call stats."""

import uuid
from datetime import datetime
from typing import Any, Literal

from core.enums import (
    CacheStatus,
    CallStatus,
    KeyOutcome,
    Operation,
    Provider,
    ServedBy,
    WorkerOutcome,
)
from schemas.common import DocModel


class KeyAttemptOut(DocModel):
    """1 pool key a call tried."""

    name: str
    """The key's name."""
    key_hint: str
    """The last 4 characters of the key."""
    outcome: KeyOutcome
    """How the try ended; every value is in `KeyOutcome`."""


class WorkerAttemptOut(DocModel):
    """1 worker a call tried."""

    name: str
    """The worker's name."""
    outcome: WorkerOutcome
    """How the try ended; every value is in `WorkerOutcome`."""
    error: str | None
    """Why it failed; null on `ok`."""
    queued_ms: int
    """Wait in the queue before this worker got the call."""
    run_ms: int
    """Time from send to reply, as the server saw it."""
    worker_ms: int | None
    """`duration_ms` the worker reported; null when it sent none."""


class CallOut(DocModel):
    """1 request a client sent, without its payload."""

    id: int
    """The call's id; also the `job_id` its workers get."""
    status: CallStatus
    """Where the call is; every value is in `CallStatus`."""
    stage: ServedBy | None
    """Where it runs now or ran last; values as in `ServedBy`."""
    operation: Operation
    """What it does; every value is in `Operation`."""
    provider: Provider
    """The provider that served it, or the last one tried; every value is in
    `Provider`."""
    client: str
    """Name of the client access key that sent it."""
    client_key: str
    """First 10 characters of that key."""
    provider_keys: list[KeyAttemptOut]
    """Every pool key tried, in order."""
    url: str | None
    """The `url` from the request body, or the `query` of a search."""
    provider_key: str | None
    """Name of the last pool key used; null when a worker or self-hosted served it."""
    attempts: int
    """Pool keys tried."""
    cache_status: CacheStatus | None
    """What the response cache did; null for a crawl, with the cache off, or for calls
    logged before the cache."""
    served_by: ServedBy | None
    """Who replied; null when none replied."""
    served_by_instance_id: str | None
    """Worker name, self-hosted host name, or pool key id of who replied; null when
    none replied."""
    worker: str | None
    """Name of the last worker the call went to; null when no worker was tried."""
    worker_error: str | None
    """Errors of the workers that failed it, in order; null when none failed."""
    worker_attempts: list[WorkerAttemptOut]
    """Every worker tried, in order; empty for calls logged before it was stored."""
    failed_workers: list[str]
    """Names of the workers that failed it, in order."""
    queued_ms: int
    """Total wait in the worker queue so far."""
    retries: int
    """Tries after the first so far: workers, self-hosted, and pool keys."""
    self_hosted_error: str | None
    """Why the self-hosted Firecrawl failed, when the call fell back to the pool."""
    status_code: int | None
    """The status the client got; null until it ends."""
    duration_ms: int | None
    """Time from request to reply; null until it ends."""
    elapsed_seconds: int
    """Seconds since the request came in, up to its end."""
    error: str | None
    """Error text when the status was 400 or above."""
    started_at: datetime
    """When the request came in."""
    finished_at: datetime | None
    """When the reply went out; null until it ends."""
    updated_at: datetime
    """Last write of the row; an unfinished call gets one at least every
    `CALL_UPDATE_SECONDS`."""
    created_at: datetime
    """When the call log row was written."""


class CallPage(DocModel):
    """1 page of the calls that match the filters."""

    total: int
    """Calls that match the filters, on every page."""
    offset: int
    """Matching calls skipped before this page."""
    limit: int
    """Most calls on this page."""
    calls: list[CallOut]
    """This page's calls, last updated first."""


class CallDetail(CallOut):
    """1 request with its request body and reply."""

    request: dict | None
    """The body the client sent, its `provider` routing key included; null once
    retention deleted it."""
    response: Any
    """The body the client got; null while the call runs, once retention deleted
    it, or when it was empty."""


class ServedCounts(DocModel):
    """Passed and failed calls of 1 server."""

    passed: int
    """Calls with a status below 400."""
    failed: int
    """Calls with a status of 400 or above."""


class ServedByStats(DocModel):
    """Calls by who served them."""

    worker: ServedCounts
    """A self-hosted worker served it."""
    self_hosted: ServedCounts
    """The self-hosted Firecrawl URL served it."""
    firecrawl_api: ServedCounts
    """The Firecrawl API key pool served it."""
    cache: ServedCounts
    """The response cache served it."""
    none: ServedCounts
    """Nobody gave a reply."""


class StatsBucket(DocModel):
    """Calls that started in 1 time bucket."""

    start: datetime
    """Start of the bucket."""
    passed: int
    """Calls with a status below 400."""
    failed: int
    """Calls with a status of 400 or above."""
    worker: int
    """Calls a worker served."""
    self_hosted: int
    """Calls the self-hosted Firecrawl URL served."""
    firecrawl_api: int
    """Calls the key pool served."""
    cache: int
    """Calls the response cache served."""
    none: int
    """Calls nobody served."""
    queued_ms_avg: int
    """Average wait in the worker queue; 0 with no calls."""
    process_ms_avg: int
    """Average run time after the queue: duration minus queue wait."""


class WorkerStats(DocModel):
    """Tries of 1 worker in the window."""

    name: str
    """The worker's name."""
    passed: int
    """Tries that ended `ok`."""
    failed: int
    """Tries that ended any other way."""
    rejected: int = 0
    """Tries it answered with `<type>_rejected`."""
    timeout: int = 0
    """Tries with no reply in time."""
    disconnected: int = 0
    """Tries lost to a closed connection."""


class StatusCounts(DocModel):
    """Calls by status; queued and running are counts right now."""

    queued: int
    """Calls waiting for a free worker now."""
    running: int
    """Calls running now."""
    completed: int
    """Calls that ended below 400."""
    failed: int
    """Calls that ended 400 or above, or that a restart cut off."""
    total: int
    """The 4 counts summed."""


class ClientCallCounts(StatusCounts):
    """Calls of 1 client key."""

    id: uuid.UUID
    """The client key's id."""
    name: str
    """The client key's name."""


class ServerCallCounts(StatusCounts):
    """Calls by the last server they ran on."""

    kind: Literal["worker", "self_hosted", "firecrawl_api", "cache", "waiting", "none"]
    """`worker`: 1 worker. `self_hosted`, `firecrawl_api`, `cache`: that server.
    `waiting`: queued for a worker. `none`: old rows with no stage."""
    id: uuid.UUID | None
    """The worker's id; null outside `worker`."""
    name: str | None
    """The worker's name; null outside `worker`."""


class ProviderKeyCallCounts(StatusCounts):
    """Calls that ran on 1 pool key, by the last key each one took."""

    id: uuid.UUID
    """The pool key's id."""
    name: str
    """The pool key's name."""


class CallCountsOut(DocModel):
    """Calls by status, per client key, per server, and per pool key."""

    clients: list[ClientCallCounts]
    """Client keys with calls, by name."""
    servers: list[ServerCallCounts]
    """Workers by name, then self-hosted, the Firecrawl API, the cache, waiting, none."""
    provider_keys: list[ProviderKeyCallCounts]
    """Pool keys with calls, by name."""


class StatsOut(DocModel):
    """Call counts and times over a window, plus calls in flight."""

    minutes: int
    """Window length."""
    since: datetime
    """Start of the window."""
    bucket_minutes: int
    """Length of each bucket in `series`."""
    running: int
    """Calls in flight now, outside the queue."""
    queued: int
    """Calls waiting for a free worker now."""
    processed: int
    """Calls that finished in the window."""
    passed: int
    """Finished calls with a status below 400."""
    failed: int
    """Finished calls with a status of 400 or above."""
    retries: int
    """Tries after the first, summed over every call."""
    retried_calls: int
    """Calls with at least 1 retry."""
    queued_ms_avg: int
    """Average wait in the worker queue."""
    queued_ms_p95: int
    """95th percentile wait in the worker queue."""
    duration_ms_avg: int
    """Average time from request to reply."""
    duration_ms_p95: int
    """95th percentile time from request to reply."""
    served_by: ServedByStats
    """Calls by who served them."""
    series: list[StatsBucket]
    """Calls per bucket, oldest first."""
    workers: list[WorkerStats]
    """Tries per worker."""
    counts: CallCountsOut
    """Calls by status per client, server, and pool key; completed and failed
    in the window."""
