import asyncio
import contextlib
import json
import os
import queue
import time
import uuid
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace

from utils.logger import get_logger

logger = get_logger(__name__)

# Websocket protocol version; spec in docs/websocket_protocol.md
PROTOCOL_VERSION = 7
# Websocket close code for a bad hello or a deleted key: policy violation
WS_POLICY_VIOLATION = 1008
# Failed jobs in a row that put a worker in cooldown
WORKER_MAX_FAILURES = int(os.getenv("WORKER_MAX_FAILURES") or 3)
# Seconds a worker sits out after WORKER_MAX_FAILURES failed jobs
WORKER_COOLDOWN_SECONDS = int(os.getenv("WORKER_COOLDOWN_SECONDS") or 60)
# Seconds between worker_status heartbeats to each worker; 0 turns them off
WORKER_HEARTBEAT_SECONDS = float(os.getenv("WORKER_HEARTBEAT_SECONDS") or 15)
# Largest websocket message a worker may send
WORKER_MAX_MESSAGE_BYTES = int(os.getenv("WORKER_MAX_MESSAGE_MB") or 64) * 1024 * 1024
# Seconds a worker has to answer a heartbeat before it counts as unhealthy;
# defaults to the full interval, so the reply may take until the next heartbeat
WORKER_HEARTBEAT_TIMEOUT_SECONDS = float(
    os.getenv("WORKER_HEARTBEAT_TIMEOUT_SECONDS") or WORKER_HEARTBEAT_SECONDS
)
# Longest error text kept per worker attempt
WORKER_ERROR_MAX_LENGTH = 500
# Reply fields left out of the stored heartbeat report
REPORT_SKIP_FIELDS = ("type", "version", "request_id")
# Worker replies to fetch and map jobs
JOB_REPLIES = ("fetch_result", "fetch_rejected", "map_result", "map_rejected")
# Seconds run() waits for a job event before it checks whether the job ended
EVENT_WAIT_SECONDS = 1.0
# Seconds between looks at a paused worker's running jobs
DRAIN_POLL_SECONDS = 0.2


class HelloError(ValueError):
    """The first message is not a valid hello."""


class JobCancelledError(Exception):
    """An admin cancelled the job while it waited in the queue."""

    def __init__(self, results: list, queued_ms: int = 0):
        super().__init__("cancelled by an admin")
        # WorkerResult of each worker that failed the job before the cancel
        self.results = results
        self.queued_ms = queued_ms


@dataclass(frozen=True)
class Hello:
    worker_id: str
    concurrency: int
    queued: int
    # Providers the worker runs, such as ("firecrawl", "crawl4ai")
    providers: tuple[str, ...] = ("firecrawl",)


@dataclass(frozen=True)
class WorkerResult:
    """How 1 job ended on a worker."""

    worker_id: uuid.UUID
    name: str
    # ok, rejected, failed, timeout, or disconnected
    outcome: str
    # Our data from read(); set only when outcome is ok
    data: dict | None = None
    error: str | None = None
    # Wait in the queue before this worker got the job
    queued_ms: int = 0
    # Time from send to reply, as the server saw it
    run_ms: int = 0
    # duration_ms from the worker's reply; None when it sent none
    worker_ms: int | None = None


@dataclass(frozen=True)
class JobRun:
    """How a job went on the worker pool."""

    # WorkerResult of each worker tried, in order
    results: list[WorkerResult]
    # Total wait in the queue, across every try
    queued_ms: int


@dataclass(eq=False)
class WorkerConnection:
    """1 open worker websocket; lives on the event loop only."""

    worker_id: uuid.UUID
    name: str
    concurrency: int
    send: Callable[[str], Awaitable[None]]
    # Takes the websocket close code and reason
    close: Callable[[int, str], Awaitable[None]]
    # Jobs the worker still runs from an earlier connection or a timeout
    orphans: int = 0
    # job_ids sent on this connection and not yet answered
    pending: set[str] = field(default_factory=set)
    failures: int = 0
    cooldown_until: float = 0.0
    last_error: str | None = None
    # False: an admin disabled it; it takes no new jobs
    enabled: bool = True
    # Providers from hello
    providers: frozenset[str] = frozenset({"firecrawl"})
    # Providers whose API the latest heartbeat found down; they take no new jobs
    providers_down: frozenset[str] = frozenset()
    # From the latest heartbeat; healthy until a heartbeat says otherwise
    healthy: bool = True
    health_error: str | None = None
    # Latest worker_status_result and its wall clock time
    report: dict | None = None
    checked_at: float | None = None
    checking: bool = False
    # request_ids of control requests sent on this connection and not yet answered
    requests: set[str] = field(default_factory=set)
    # True while the server changes its proxy; jobs wait
    paused: bool = False
    # An apply runs on this connection, and a newer change came in meanwhile
    proxy_busy: bool = False
    proxy_again: bool = False

    def free_slots(self) -> int:
        if self.paused:
            return 0
        return self.concurrency - len(self.pending) - self.orphans

    def in_cooldown(self) -> bool:
        return self.cooldown_until > time.monotonic()

    def usable(self) -> bool:
        """Enabled and healthy; a cooldown only delays its next job."""
        return self.enabled and self.healthy

    def serves(self, provider: str) -> bool:
        """Usable, runs this provider, and its API was up at the last heartbeat."""
        return (
            self.usable()
            and provider in self.providers
            and provider not in self.providers_down
        )


@dataclass(eq=False)
class Job:
    """1 request for a worker: waiting in the queue, then running on a worker."""

    id: str
    operation: str
    provider: str
    target: str
    client: str
    message: dict
    created_at: float
    # Resolves to a worker, or None to send the job to the cloud
    assigned: asyncio.Future
    # When the job last entered the queue
    queued_since: float = 0.0
    # Wait in the queue from earlier tries
    queued_ms: float = 0.0
    worker: WorkerConnection | None = None
    started_at: float | None = None
    # Wall clock time of started_at
    started_wall: float | None = None
    # Workers that failed this job; it moves on to the others
    tried: set[uuid.UUID] = field(default_factory=set)
    # Names of those workers, in order
    failed_names: list[str] = field(default_factory=list)
    # WorkerResult of each finished try, in order
    tries: list[WorkerResult] = field(default_factory=list)
    # Worker an admin sent the job to; it waits for that worker
    pinned: uuid.UUID | None = None


def parse_hello(raw: str | bytes | None, name_max_length: int) -> Hello:
    """The hello fields; raises HelloError on any bad field."""
    try:
        msg = json.loads(raw) if raw else None
    except ValueError:
        msg = None
    if not isinstance(msg, dict) or msg.get("type") != "hello":
        raise HelloError("first message must be hello")
    if msg.get("version") != PROTOCOL_VERSION:
        raise HelloError(f"unsupported version: {msg.get('version')!r}")
    worker_id = msg.get("worker_id")
    if (
        not isinstance(worker_id, str)
        or not worker_id.strip()
        or len(worker_id) > name_max_length
        or "\x00" in worker_id
    ):
        raise HelloError(f"worker_id must be 1 to {name_max_length} characters")
    counts = {k: msg.get(k) for k in ("concurrency", "queued")}
    for key, value in counts.items():
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise HelloError(f"{key} must be an integer of 0 or more")
    if counts["concurrency"] < 1:
        raise HelloError("concurrency must be at least 1")
    providers = msg.get("providers")
    if (
        not isinstance(providers, list)
        or not providers
        or not all(isinstance(p, str) and p for p in providers)
    ):
        raise HelloError("providers must be a non-empty list of names")
    return Hello(
        worker_id=worker_id.strip(), providers=tuple(dict.fromkeys(providers)), **counts
    )


def heartbeat_error(msg: dict) -> str | None:
    """Why a worker_status reply makes the worker unfit for jobs; None when fit.

    Unfit: a failed reply, or no provider API up."""
    if msg.get("type") == "unsupported":
        # A worker without worker_status gives no health signal
        return None
    if msg.get("type") != "worker_status_result" or msg.get("success") is not True:
        return f"worker_status failed: {msg.get('error') or msg.get('reason')}"
    providers = msg.get("providers")
    if not isinstance(providers, dict) or not providers:
        return "worker_status has no providers"
    down = providers_down(msg)
    if len(down) == len(providers):
        return f"{_api_names(down)} down"
    return None


def providers_down(msg: dict) -> frozenset[str]:
    """Providers whose API a worker_status reply reports down."""
    providers = msg.get("providers")
    if msg.get("type") != "worker_status_result" or not isinstance(providers, dict):
        return frozenset()
    return frozenset(
        name
        for name, state in providers.items()
        if not isinstance(state, dict) or state.get("api_up") is not True
    )


def _api_names(names) -> str:
    return ", ".join(sorted(names)) + (" API is" if len(names) == 1 else " APIs are")


async def _close(conn: WorkerConnection, code: int, reason: str):
    # The worker may have closed already
    with contextlib.suppress(RuntimeError):
        await conn.close(code, reason)


def attempt_view(result: WorkerResult) -> dict:
    """1 worker try as the call log and the live view store it."""
    return {
        "worker_id": str(result.worker_id),
        "name": result.name,
        "outcome": result.outcome,
        "error": result.error,
        "queued_ms": result.queued_ms,
        "run_ms": result.run_ms,
        "worker_ms": result.worker_ms,
    }


def _job_message(kind: str, provider: str, url: str, options: dict) -> dict:
    return {"type": kind, "provider": provider, "url": url, "options": options}


def scrape_message(body: dict) -> dict:
    """A Firecrawl scrape body as a protocol fetch message."""
    options = {k: v for k, v in body.items() if k != "url"}
    return _job_message("fetch", "firecrawl", body["url"], options)


def map_message(body: dict) -> dict:
    """A Firecrawl map body as a protocol map message."""
    options = {k: v for k, v in body.items() if k != "url"}
    return _job_message("map", "firecrawl", body["url"], options)


def crawl4ai_map_message(body: dict) -> dict:
    """A DomainMapper job as a protocol map message."""
    options = {k: v for k, v in body.items() if k != "url"}
    return _job_message("map", "crawl4ai", body["url"], options)


def crawl4ai_scrape_message(body: dict) -> dict:
    """A Crawl4AI /crawl body as a protocol fetch message; `urls` holds 1 URL."""
    options = {k: v for k, v in body.items() if k not in ("urls", "screenshot_quality")}
    message = _job_message("fetch", "crawl4ai", body["urls"][0], options)
    if "screenshot_quality" in body:
        message["screenshot_quality"] = body["screenshot_quality"]
    return message


class WorkerHub:
    """Connected workers, the job queue, and round robin dispatch.

    State lives on the event loop; sync routes call in through run()."""

    def __init__(self):
        self.loop: asyncio.AbstractEventLoop | None = None
        # Insertion order is the round robin order
        self._workers: dict[uuid.UUID, WorkerConnection] = {}
        self._next = 0
        self._queue: deque[Job] = deque()
        self._running: dict[str, Job] = {}
        # job_id -> future of its <type>_result or <type>_rejected
        self._results: dict[str, asyncio.Future] = {}
        # request_id -> future of its control reply
        self._requests: dict[str, asyncio.Future] = {}
        # Background tasks, kept so they are not garbage collected
        self._tasks: set[asyncio.Task] = set()

    def start(self):
        """Bind to the running event loop and start heartbeats; lifespan calls it."""
        self.loop = asyncio.get_running_loop()
        self.spawn(self._heartbeat_loop())

    def stop(self):
        """Stop the heartbeats and checks in flight."""
        for task in list(self._tasks):
            task.cancel()

    def add(self, conn: WorkerConnection) -> WorkerConnection | None:
        """Register a connection and check its health; returns the one it replaces."""
        old = self._workers.pop(conn.worker_id, None)
        self._workers[conn.worker_id] = conn
        if WORKER_HEARTBEAT_SECONDS > 0:
            self.spawn(self._check(conn))
        self._pump()
        return old

    def remove(self, conn: WorkerConnection) -> bool:
        """Drop a closed connection and fail its open jobs.

        Returns True when no newer connection holds the worker."""
        for job_id in list(conn.pending):
            future = self._results.pop(job_id, None)
            if future is not None and not future.done():
                future.set_exception(ConnectionError("worker disconnected"))
        conn.pending.clear()
        for request_id in list(conn.requests):
            future = self._requests.pop(request_id, None)
            if future is not None and not future.done():
                future.set_exception(ConnectionError("worker disconnected"))
        conn.requests.clear()
        gone = self._workers.get(conn.worker_id) is conn
        if gone:
            del self._workers[conn.worker_id]
        self._pump()
        return gone or conn.worker_id not in self._workers

    def handle(self, conn: WorkerConnection, raw: str | bytes):
        """Route 1 worker frame to the job or control request waiting for it."""
        try:
            msg = json.loads(raw)
        except ValueError:
            msg = None
        if not isinstance(msg, dict) or not isinstance(msg.get("type"), str):
            logger.warning(f"Worker {conn.name} sent a frame that is not a message")
            return
        request_id = msg.get("request_id")
        if request_id in conn.requests:
            future = self._requests.get(request_id)
            if future is not None and not future.done():
                future.set_result(msg)
            return
        if msg["type"] not in JOB_REPLIES:
            logger.info(f"Worker {conn.name} sent {msg['type']!r}; no open request")
            return
        job_id = msg.get("job_id")
        future = self._results.get(job_id)
        if future is not None and job_id in conn.pending:
            if not future.done():
                future.set_result(msg)
            return
        # A late result frees the slot its job held
        if msg["type"].endswith("_result") and conn.orphans:
            conn.orphans -= 1
            self._pump()
        logger.info(f"Worker {conn.name}: no open job {job_id!r}")

    def has_workers(self, provider: str | None = None) -> bool:
        """A worker is connected; with provider, one whose hello lists it."""
        if self.loop is None:
            return False
        if provider is None:
            return bool(self._workers)
        return any(provider in c.providers for c in self._workers.values())

    def serves(self, provider: str) -> bool:
        """A connected worker is enabled, healthy, and has this provider's API up."""
        if self.loop is None:
            return False
        return any(c.serves(provider) for c in list(self._workers.values()))

    def run(
        self,
        operation: str,
        target: str,
        client: str,
        message: dict,
        read: Callable[[dict], dict | None],
        timeout_seconds: float,
        job_id: str | None = None,
        on_event: Callable[..., None] | None = None,
    ) -> JobRun:
        """Run 1 job from a sync thread; waits in the queue for a free worker.

        A failed job moves to the next worker it has not tried. Returns each
        worker's result in order; empty when no worker was connected. An admin
        sending the job to the cloud ends it early; a cancel raises
        JobCancelledError.

        on_event runs in this thread, in order, for each change of the job:
        ("running", worker_id, name, queued_ms), ("try", WorkerResult), ("queued",)."""
        if not self.has_workers(message["provider"]):
            return JobRun([], 0)
        events = queue.SimpleQueue()
        future = asyncio.run_coroutine_threadsafe(
            self._run(
                operation,
                target,
                client,
                message,
                read,
                timeout_seconds,
                job_id,
                events.put,
            ),
            self.loop,
        )
        while True:
            try:
                event = events.get(timeout=EVENT_WAIT_SECONDS)
            except queue.Empty:
                if future.done():
                    break
                continue
            if event is None:
                break
            if on_event is not None:
                on_event(*event)
        return future.result()

    def call(self, function: Callable, *args):
        """Run a hub method on the event loop from a sync thread."""

        async def run():
            return function(*args)

        return asyncio.run_coroutine_threadsafe(run(), self.loop).result()

    def snapshot(self) -> dict:
        """Live worker state by worker id, and the queued and running jobs."""
        now = time.monotonic()
        return {
            "workers": {
                conn.worker_id: {
                    "pending": len(conn.pending),
                    "orphans": conn.orphans,
                    "free_slots": max(conn.free_slots(), 0),
                    "failures": conn.failures,
                    "cooldown_seconds": max(round(conn.cooldown_until - now), 0),
                    "enabled": conn.enabled,
                    "proxy_busy": conn.proxy_busy,
                    "providers": sorted(conn.providers),
                    "providers_down": sorted(conn.providers_down),
                    "healthy": conn.healthy,
                    "health_error": conn.health_error,
                    "report": conn.report,
                    "checked_at": conn.checked_at,
                }
                for conn in self._workers.values()
            },
            "jobs": [self._job_view(job, now) for job in self._running.values()]
            + [self._job_view(job, now) for job in self._queue],
        }

    def connection(self, worker_id: uuid.UUID) -> WorkerConnection | None:
        """The worker's open connection."""
        return self._workers.get(worker_id)

    async def pause(self, conn: WorkerConnection, seconds: float):
        """Stop new jobs to a worker and wait up to `seconds` for its running ones."""
        conn.paused = True
        deadline = time.monotonic() + seconds
        while (conn.pending or conn.orphans) and time.monotonic() < deadline:
            await asyncio.sleep(DRAIN_POLL_SECONDS)

    def resume(self, conn: WorkerConnection):
        """Send jobs to a paused worker again."""
        conn.paused = False
        self._pump()

    async def check_health(self, conn: WorkerConnection):
        """Run a heartbeat now, unless heartbeats are off."""
        if WORKER_HEARTBEAT_SECONDS > 0:
            await self._check(conn)

    def set_enabled(self, worker_id: uuid.UUID, enabled: bool):
        """Enable or disable a connected worker; jobs it runs now finish."""
        conn = self._workers.get(worker_id)
        if conn is not None:
            conn.enabled = enabled
            self._pump()

    def disconnect(self, worker_ids: list[uuid.UUID]):
        """Close these workers' connections; their open jobs go to the next worker."""
        for worker_id in worker_ids:
            conn = self._workers.get(worker_id)
            if conn is not None:
                conn.enabled = False
                self.spawn(_close(conn, WS_POLICY_VIOLATION, "worker key deleted"))

    def cancel(self, job_id: str) -> bool:
        """Cancel a queued job; False when it is not waiting."""
        job = self._take_queued(job_id)
        if job is None:
            return False
        job.assigned.set_exception(JobCancelledError([]))
        return True

    def send_to_worker(self, job_id: str, worker_id: uuid.UUID) -> bool:
        """Run a queued job on this worker next; False if either is unusable."""
        conn = self._workers.get(worker_id)
        job = self._find_queued(job_id)
        if conn is None or job is None or not conn.serves(job.provider):
            return False
        self._queue.remove(job)
        job.pinned = worker_id
        job.tried.discard(worker_id)
        self._queue.appendleft(job)
        self._pump()
        return True

    def send_to_cloud(self, job_id: str) -> bool:
        """Send a queued job to the cloud now; False when it is not waiting."""
        job = self._take_queued(job_id)
        if job is None:
            return False
        job.assigned.set_result(None)
        return True

    async def _run(
        self,
        operation: str,
        target: str,
        client: str,
        message: dict,
        read: Callable[[dict], dict | None],
        timeout_seconds: float,
        job_id: str | None,
        emit: Callable[[tuple | None], None],
    ) -> JobRun:
        try:
            return await self._run_job(
                operation, target, client, message, read, timeout_seconds, job_id, emit
            )
        finally:
            # Ends the event loop of run()
            emit(None)

    async def _run_job(
        self,
        operation: str,
        target: str,
        client: str,
        message: dict,
        read: Callable[[dict], dict | None],
        timeout_seconds: float,
        job_id: str | None,
        emit: Callable[[tuple | None], None],
    ) -> JobRun:
        now = time.monotonic()
        job = Job(
            id=job_id or uuid.uuid4().hex,
            operation=operation,
            provider=message["provider"],
            target=target,
            client=client,
            message=message,
            created_at=now,
            assigned=self.loop.create_future(),
            queued_since=now,
        )
        self._queue.append(job)
        results = []
        while True:
            self._pump()
            try:
                conn = await job.assigned
            except JobCancelledError as e:
                self._end_wait(job)
                e.results, e.queued_ms = results, round(job.queued_ms)
                raise
            waited = self._end_wait(job)
            if conn is None:
                return JobRun(results, round(job.queued_ms))
            emit(("running", conn.worker_id, conn.name, round(job.queued_ms)))
            sent = time.monotonic()
            try:
                result = await self._send(job, conn, read, timeout_seconds)
            finally:
                self._running.pop(job.id, None)
            run_ms = round((time.monotonic() - sent) * 1000)
            result = replace(result, queued_ms=round(waited), run_ms=run_ms)
            self._note(conn, result)
            results.append(result)
            job.tries.append(result)
            emit(("try", result))
            if result.outcome == "ok":
                self._pump()
                return JobRun(results, round(job.queued_ms))
            # Back to the queue front for the next worker it has not tried
            job.tried.add(conn.worker_id)
            job.failed_names.append(conn.name)
            job.worker = job.started_at = job.started_wall = None
            job.queued_since = time.monotonic()
            job.assigned = self.loop.create_future()
            self._queue.appendleft(job)
            emit(("queued",))

    @staticmethod
    def _end_wait(job: Job) -> float:
        """Add the current queue wait to the job's total; returns it in ms."""
        waited = (time.monotonic() - job.queued_since) * 1000
        job.queued_ms += waited
        return waited

    def _pump(self):
        """Give queued jobs to free workers, oldest first.

        A job with no untried usable worker left goes to the cloud."""
        for job in list(self._queue):
            if job.assigned.done():
                self._queue.remove(job)
                continue
            if job.pinned is not None:
                pinned = self._workers.get(job.pinned)
                if pinned is None or not pinned.serves(job.provider):
                    # Chosen worker gone or unusable; route as usual
                    job.pinned = None
                elif pinned.free_slots() > 0:
                    self._assign(job, pinned)
                    continue
                else:
                    continue
            if all(
                conn.worker_id in job.tried or not conn.serves(job.provider)
                for conn in self._workers.values()
            ):
                self._queue.remove(job)
                job.assigned.set_result(None)
                continue
            conn = self._pick(job.tried, job.provider)
            if conn is not None:
                self._assign(job, conn)

    def _assign(self, job: Job, conn: WorkerConnection):
        """Move a queued job onto a worker."""
        self._queue.remove(job)
        job.worker = conn
        job.pinned = None
        job.started_at = time.monotonic()
        job.started_wall = time.time()
        conn.pending.add(job.id)
        self._running[job.id] = job
        job.assigned.set_result(conn)

    def _pick(self, tried: set[uuid.UUID], provider: str) -> WorkerConnection | None:
        """The next worker in round robin order: untried, serves provider, free,
        no cooldown."""
        workers = list(self._workers.values())
        for i in range(len(workers)):
            conn = workers[(self._next + i) % len(workers)]
            if conn.worker_id in tried or not conn.serves(provider):
                continue
            if not conn.in_cooldown() and conn.free_slots() > 0:
                self._next = (self._next + i + 1) % len(workers)
                return conn
        return None

    async def _send(
        self,
        job: Job,
        conn: WorkerConnection,
        read: Callable[[dict], dict | None],
        timeout_seconds: float,
    ) -> WorkerResult:
        """Send the job's message and wait for its answer."""
        future = self.loop.create_future()
        self._results[job.id] = future
        message = json.dumps(
            {**job.message, "version": PROTOCOL_VERSION, "job_id": job.id}
        )
        try:
            await conn.send(message)
            msg = await asyncio.wait_for(future, timeout_seconds)
        except TimeoutError:
            # The worker still runs the job; its late result frees the slot
            if job.id in conn.pending:
                conn.orphans += 1
            return self._result(conn, "timeout", f"no result in {timeout_seconds:.0f}s")
        except Exception as e:
            return self._result(conn, "disconnected", f"connection lost: {e}")
        finally:
            conn.pending.discard(job.id)
            self._results.pop(job.id, None)

        if msg["type"].endswith("_rejected"):
            detail = f"{msg.get('reason')} {msg.get('detail') or ''}".strip()
            return self._result(conn, "rejected", detail)
        worker_ms = msg.get("duration_ms")
        if not isinstance(worker_ms, int) or isinstance(worker_ms, bool):
            worker_ms = None
        if msg.get("success") is not True:
            status = msg.get("status_code")
            # No status: no provider API answered, as in a Crawl4AI map
            error = f"HTTP {status}: {msg.get('error')}" if status else msg.get("error")
            return self._result(conn, "failed", error, worker_ms)
        data = read(msg.get("data") or {})
        if data is None:
            return self._result(
                conn, "failed", "reply misses a requested format", worker_ms
            )
        return WorkerResult(
            conn.worker_id, conn.name, "ok", data=data, worker_ms=worker_ms
        )

    def _note(self, conn: WorkerConnection, result: WorkerResult):
        """Reset failures on success; a cooldown after WORKER_MAX_FAILURES in a row."""
        if result.outcome == "ok":
            conn.failures = 0
            return
        conn.failures += 1
        conn.last_error = result.error
        if conn.failures >= WORKER_MAX_FAILURES:
            conn.failures = 0
            conn.cooldown_until = time.monotonic() + WORKER_COOLDOWN_SECONDS
            self.loop.call_later(WORKER_COOLDOWN_SECONDS, self._pump)
            logger.warning(
                f"Worker {conn.name} failed {WORKER_MAX_FAILURES} jobs in a row; "
                f"cooldown for {WORKER_COOLDOWN_SECONDS}s"
            )

    async def request(
        self, conn: WorkerConnection, kind: str, fields: dict, timeout_seconds: float
    ) -> dict:
        """Send 1 control request and wait for its reply; raises TimeoutError."""
        request_id = uuid.uuid4().hex
        future = self.loop.create_future()
        self._requests[request_id] = future
        conn.requests.add(request_id)
        message = {"type": kind, "version": PROTOCOL_VERSION, "request_id": request_id}
        try:
            await conn.send(json.dumps({**message, **fields}))
            return await asyncio.wait_for(future, timeout_seconds)
        finally:
            self._requests.pop(request_id, None)
            conn.requests.discard(request_id)

    async def _heartbeat_loop(self):
        """Check every connected worker each WORKER_HEARTBEAT_SECONDS."""
        while True:
            interval = WORKER_HEARTBEAT_SECONDS
            await asyncio.sleep(interval if interval > 0 else 1)
            if interval > 0:
                for conn in list(self._workers.values()):
                    self.spawn(self._check(conn))

    async def _check(self, conn: WorkerConnection):
        """Ask the worker for worker_status; an unhealthy one takes no new jobs."""
        if conn.checking:
            return
        conn.checking = True
        try:
            msg = await self.request(
                conn, "worker_status", {}, WORKER_HEARTBEAT_TIMEOUT_SECONDS
            )
            error = heartbeat_error(msg)
            down = providers_down(msg)
            report = {k: v for k, v in msg.items() if k not in REPORT_SKIP_FIELDS}
        except TimeoutError:
            seconds = WORKER_HEARTBEAT_TIMEOUT_SECONDS
            error, report = f"no worker_status reply in {seconds:.0f}s", conn.report
            down = conn.providers_down
        except Exception:
            # The connection closed; remove() handles it
            return
        finally:
            conn.checking = False
        conn.checked_at = time.time()
        conn.report = report
        # A healthy worker with 1 provider down still takes the other's jobs
        error_note = f"{_api_names(down)} down" if error is None and down else None
        conn.providers_down = down
        if conn.healthy != (error is None):
            state = "healthy again" if error is None else f"unhealthy: {error}"
            logger.warning(f"Worker {conn.name} is {state}")
        conn.healthy, conn.health_error = error is None, error or error_note
        self._pump()

    def spawn(self, coroutine):
        """Run a background task on the event loop."""
        task = self.loop.create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _find_queued(self, job_id: str) -> Job | None:
        for job in self._queue:
            if job.id == job_id and not job.assigned.done():
                return job
        return None

    def _take_queued(self, job_id: str) -> Job | None:
        for job in self._queue:
            if job.id == job_id and not job.assigned.done():
                self._queue.remove(job)
                return job
        return None

    def _job_view(self, job: Job, now: float) -> dict:
        queued_ms = job.queued_ms
        if job.worker is None:
            queued_ms += (now - job.queued_since) * 1000
        return {
            "id": job.id,
            "status": "running" if job.worker else "queued",
            "operation": job.operation,
            "provider": job.provider,
            "target": job.target,
            "client": job.client,
            "worker": job.worker.name if job.worker else None,
            "sent_to": (
                self._workers[job.pinned].name if job.pinned in self._workers else None
            ),
            "failed_workers": len(job.tried),
            "failed_worker_names": list(job.failed_names),
            "tries": [attempt_view(r) for r in job.tries],
            "attempt": len(job.failed_names) + 1,
            "age_seconds": round(now - job.created_at),
            "queued_seconds": round(queued_ms / 1000),
            "started_at": job.started_wall,
            "running_seconds": (
                round(now - job.started_at) if job.started_at is not None else None
            ),
        }

    @staticmethod
    def _result(
        conn: WorkerConnection, outcome: str, error: str, worker_ms: int | None = None
    ) -> WorkerResult:
        return WorkerResult(
            conn.worker_id,
            conn.name,
            outcome,
            error=error[:WORKER_ERROR_MAX_LENGTH],
            worker_ms=worker_ms,
        )


# The server's single hub
worker_hub = WorkerHub()
