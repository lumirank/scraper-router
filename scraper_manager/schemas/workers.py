"""Self-hosted workers and the jobs they run."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field

from core.enums import Operation, Provider, ProxyState, WorkerStatus
from schemas.common import DocModel


class WorkerProxyOut(DocModel):
    """The proxy the server sets on a worker."""

    id: uuid.UUID | None
    """The proxy's id; null while the worker still has to drop its proxy."""
    name: str | None
    """The proxy's name; null with a null `id`."""
    state: ProxyState
    """Where the change is; every value is in `ProxyState`."""
    error: str | None
    """Why the last try failed; null otherwise."""


class WorkerOut(DocModel):
    """A self-hosted worker with its job counts."""

    id: uuid.UUID
    """The worker's id."""
    name: str
    """The `worker_id` the worker sends in hello."""
    key: str
    """Name of the worker access key it connects with."""
    status: WorkerStatus
    """Its live state; every value is in `WorkerStatus`."""
    enabled: bool
    """False: the server sends it no jobs."""
    online: bool
    """True while its websocket is open."""
    pending: int
    """Jobs it runs now, including timed out ones it has not answered."""
    failures_in_row: int
    """Failed jobs since its last success or cooldown."""
    cooldown_seconds: int
    """Seconds left in its cooldown; 0 when none."""
    providers: list[str]
    """Providers it runs, from its latest hello; values as in `Provider`."""
    providers_down: list[str]
    """Providers whose API its latest heartbeat found down; they get no new jobs,
    and routing counts them as not available on this worker."""
    health_error: str | None
    """Why its latest heartbeat failed, or which provider APIs are down; null when
    all is well."""
    checked_at: datetime | None
    """When its latest heartbeat ended; null before the first one."""
    status_report: dict | None
    """Its latest `worker_status_result`: checks, queue, Docker, providers,
    and system state. See docs/websocket_protocol.md."""
    proxy: WorkerProxyOut | None
    """The proxy every scrape and map of it goes through; null when the server sets
    none."""
    concurrency: int
    """Jobs it runs at once, from the latest hello."""
    jobs_completed: int
    """Jobs it completed."""
    jobs_failed: int
    """Jobs that failed, timed out, or lost the connection."""
    jobs_rejected: int
    """Jobs it refused with `fetch_rejected` or `map_rejected`."""
    last_error: str | None
    """The latest failure's text."""
    connected_at: datetime | None
    """When its latest websocket opened."""
    last_seen_at: datetime | None
    """When it last connected, disconnected, or finished a job."""
    created_at: datetime
    """When it first connected."""


class WorkerUpdate(DocModel):
    """A change to a worker; fields left out stay as they are."""

    enabled: bool = Field(default=True, examples=[False])
    """False: no new jobs; running jobs finish."""
    proxy_id: uuid.UUID | None = Field(default=None, examples=[None])
    """`id` from List proxies; null removes the worker's proxy. The worker's running
    jobs finish first, then its provider containers restart."""


class WorkerJobSend(DocModel):
    """The worker to run a queued job on."""

    worker_id: uuid.UUID
    """`id` from List workers."""


class WorkerJobOut(DocModel):
    """A request running on a worker or waiting in the queue for one."""

    id: str
    """The job's id; the `job_id` its worker gets."""
    status: Literal["running", "queued"]
    """`running` on a worker, or `queued` until a worker is free."""
    operation: Operation
    """What it does: `scrape` or `map`; workers run no other operation."""
    provider: Provider
    """The provider it runs on; every value is in `Provider`."""
    target: str
    """The URL, or the query of a search."""
    client: str
    """Name of the client key that sent it."""
    worker: str | None
    """The worker running it; null while queued."""
    sent_to: str | None
    """The worker an admin sent it to; null otherwise."""
    failed_workers: int
    """Workers that failed it before; it moves on to the others."""
    failed_worker_names: list[str]
    """Names of those workers, in order."""
    attempt: int
    """Which try this is: 1 for the first worker."""
    age_seconds: int
    """Seconds since the client sent it."""
    queued_seconds: int
    """Seconds it waited in the queue, across every try."""
    started_at: datetime | None
    """When its current worker got it; null while queued."""
    running_seconds: int | None
    """Seconds since its worker got it; null while queued."""
