"""In-memory job queue with a fixed pool of consumer tasks."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from enum import StrEnum

from worker_shell.protocol import Job

log = logging.getLogger(__name__)

JobHandler = Callable[[Job], Awaitable[None]]


class EnqueueResult(StrEnum):
    ACCEPTED = "accepted"
    QUEUE_FULL = "queue_full"
    DUPLICATE = "duplicate"


class QueueService:
    """Holds pending jobs in memory and runs up to `concurrency` at once."""

    def __init__(self, handler: JobHandler, capacity: int, concurrency: int) -> None:
        if capacity < 1 or concurrency < 1:
            raise ValueError("capacity and concurrency must be >= 1")
        self._handler = handler
        self._capacity = capacity
        self._concurrency = concurrency
        self._queue: asyncio.Queue[Job] = asyncio.Queue(maxsize=capacity)
        # Job ids that are queued or running; blocks duplicate deliveries.
        self._known: set[str] = set()
        self._running = 0
        self._consumers: list[asyncio.Task[None]] = []

    @property
    def capacity(self) -> int:
        return self._capacity

    @property
    def concurrency(self) -> int:
        return self._concurrency

    @property
    def queued(self) -> int:
        return self._queue.qsize()

    @property
    def running(self) -> int:
        return self._running

    def enqueue(self, job: Job) -> EnqueueResult:
        if job.job_id in self._known:
            return EnqueueResult.DUPLICATE
        try:
            self._queue.put_nowait(job)
        except asyncio.QueueFull:
            return EnqueueResult.QUEUE_FULL
        self._known.add(job.job_id)
        return EnqueueResult.ACCEPTED

    def start(self) -> None:
        if self._consumers:
            return
        self._consumers = [
            asyncio.create_task(self._consume(), name=f"queue-consumer-{i}")
            for i in range(self._concurrency)
        ]

    async def stop(self) -> None:
        for task in self._consumers:
            task.cancel()
        await asyncio.gather(*self._consumers, return_exceptions=True)
        self._consumers = []

    async def join(self) -> None:
        """Wait until every enqueued job finishes."""
        await self._queue.join()

    async def _consume(self) -> None:
        while True:
            job = await self._queue.get()
            self._running += 1
            try:
                await self._handler(job)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("job %s handler failed", job.job_id)
            finally:
                self._running -= 1
                self._known.discard(job.job_id)
                self._queue.task_done()
