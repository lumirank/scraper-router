"""Wires the queue, Firecrawl client, and server connection together."""

import asyncio
import logging
import time

from worker_shell import protocol, service
from worker_shell.config import STATUS_FILE, Settings
from worker_shell.connection import Outbox, ServerConnection
from worker_shell.control import ControlHandler
from worker_shell.firecrawl import FirecrawlClient
from worker_shell.protocol import Job
from worker_shell.queue_service import QueueService
from worker_shell.status import StatusFile

log = logging.getLogger(__name__)

# Max wait for the outbox to send the last replies before a restart exit.
RESTART_DRAIN_SECONDS = 10.0


def make_job_handler(firecrawl: FirecrawlClient, outbox: Outbox, status: StatusFile | None = None):
    async def handle(job: Job) -> None:
        started = time.monotonic()
        if job.type == protocol.MAP:
            outcome = await firecrawl.map(job.url, job.options)
        else:
            outcome = await firecrawl.scrape(job.url, job.options)
        duration_ms = int((time.monotonic() - started) * 1000)
        log.info(
            "%s job %s done success=%s in %dms", job.type, job.job_id, outcome.success, duration_ms
        )
        if status:
            status.bump("jobs_ok" if outcome.success else "jobs_failed")
            status.update(last_job_at=time.time(), last_job_error=outcome.error)
        outbox.put(
            protocol.job_result(
                job.type,
                job_id=job.job_id,
                success=outcome.success,
                status_code=outcome.status_code,
                data=outcome.data,
                error=outcome.error,
                duration_ms=duration_ms,
            )
        )

    return handle


def make_state_handler(status: StatusFile):
    """Keeps the last error until the next successful connect."""

    def on_state(state: str, error: str | None) -> None:
        fields = {"state": state, "since": time.time()}
        if error or state == "connected":
            fields["last_error"] = error
        status.update(**fields)

    return on_state


async def run(settings: Settings) -> None:
    firecrawl = FirecrawlClient(
        base_url=settings.firecrawl_url,
        scrape_path=settings.firecrawl_scrape_path,
        map_path=settings.firecrawl_map_path,
        timeout_seconds=settings.firecrawl_timeout_seconds,
        api_key=settings.firecrawl_api_key,
    )
    outbox = Outbox()
    status = StatusFile(STATUS_FILE, worker_id=settings.worker_id, server=settings.server_ws_url)
    queue = QueueService(
        handler=make_job_handler(firecrawl, outbox, status),
        capacity=settings.queue_capacity,
        concurrency=settings.queue_concurrency,
    )
    restart = asyncio.Event()
    control = ControlHandler(
        outbox=outbox,
        queue=queue,
        worker_id=settings.worker_id,
        firecrawl_url=settings.firecrawl_url,
        status=status,
        firecrawl=firecrawl,
        # systemd Restart=always or the container restart policy starts the worker again.
        restarter=restart.set if service.restarts_on_exit() else None,
    )
    connection = ServerConnection(
        url=settings.server_ws_url,
        api_key=settings.worker_api_key,
        worker_id=settings.worker_id,
        queue=queue,
        outbox=outbox,
        reconnect_min_seconds=settings.reconnect_min_seconds,
        reconnect_max_seconds=settings.reconnect_max_seconds,
        on_state=make_state_handler(status),
        control=control,
    )

    queue.start()
    conn_task = asyncio.create_task(connection.run_forever(), name="connection")
    restart_task = asyncio.create_task(restart.wait(), name="restart")
    try:
        await asyncio.wait({conn_task, restart_task}, return_when=asyncio.FIRST_COMPLETED)
        if restart.is_set():
            await drain(outbox, RESTART_DRAIN_SECONDS)
            log.info("exiting for restart")
        elif conn_task.done():
            conn_task.result()
    finally:
        for task in (conn_task, restart_task):
            task.cancel()
        await asyncio.gather(conn_task, restart_task, return_exceptions=True)
        await control.stop()
        await queue.stop()
        await firecrawl.aclose()
        if len(outbox):
            log.warning("exiting with %d unsent messages", len(outbox))


async def drain(outbox: Outbox, timeout: float) -> None:
    """Waits until the outbox is empty or `timeout` passes."""
    deadline = time.monotonic() + timeout
    while len(outbox) and time.monotonic() < deadline:
        await asyncio.sleep(0.1)


def main() -> None:
    settings = Settings()
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    log.info("worker %s starting", settings.worker_id)
    try:
        asyncio.run(run(settings))
    except KeyboardInterrupt:
        log.info("stopped")
