"""Outbound websocket to scraper_manager with reconnect and an outbox."""

import asyncio
import logging
import random
from collections import deque
from collections.abc import Callable

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from worker_shell import protocol
from worker_shell.control import ControlHandler
from worker_shell.providers import PROVIDERS
from worker_shell.queue_service import EnqueueResult, QueueService

log = logging.getLogger(__name__)

# Message limit of a server that sends no X-Max-Message-Bytes.
DEFAULT_MAX_MESSAGE_BYTES = 16 * 1024 * 1024


def max_message_bytes(ws: ClientConnection) -> int:
    """The server's message limit, from its handshake reply."""
    value = ws.response.headers.get("X-Max-Message-Bytes", "") if ws.response else ""
    return int(value) if value.isdecimal() else DEFAULT_MAX_MESSAGE_BYTES


class Outbox:
    """FIFO of outgoing messages; a message leaves only after a successful send."""

    def __init__(self) -> None:
        self._items: deque[str] = deque()
        self._ready = asyncio.Event()

    def __len__(self) -> int:
        return len(self._items)

    def put(self, message: str) -> None:
        self._items.append(message)
        self._ready.set()

    async def peek(self) -> str:
        while not self._items:
            self._ready.clear()
            await self._ready.wait()
        return self._items[0]

    def pop(self) -> None:
        self._items.popleft()


class ServerConnection:
    def __init__(
        self,
        url: str,
        api_key: str,
        worker_id: str,
        queue: QueueService,
        outbox: Outbox,
        reconnect_min_seconds: float,
        reconnect_max_seconds: float,
        on_state: Callable[[str, str | None], None] | None = None,
        control: ControlHandler | None = None,
        providers: list[str] | None = None,
    ) -> None:
        self._url = url
        self._api_key = api_key
        self._worker_id = worker_id
        self._queue = queue
        self._outbox = outbox
        self._min_delay = reconnect_min_seconds
        self._max_delay = reconnect_max_seconds
        self._on_state = on_state or (lambda state, error: None)
        self._control = control
        self._providers = providers or ["firecrawl"]

    async def run_forever(self) -> None:
        delay = self._min_delay
        while True:
            error: str | None = None
            self._on_state("connecting", None)
            try:
                async with connect(
                    self._url,
                    additional_headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "X-Protocol-Version": str(protocol.PROTOCOL_VERSION),
                    },
                ) as ws:
                    log.info("connected to %s", self._url)
                    self._on_state("connected", None)
                    delay = self._min_delay
                    await self._session(ws)
            except asyncio.CancelledError:
                raise
            except InvalidStatus as exc:
                error = f"server refused connection: HTTP {exc.response.status_code}"
                log.error(error)
            except (OSError, ConnectionClosed, TimeoutError) as exc:
                error = f"connection lost: {exc}"
                log.warning(error)
            except Exception as exc:
                error = f"unexpected connection error: {exc}"
                log.exception("unexpected connection error")

            self._on_state("disconnected", error)

            wait = delay * random.uniform(0.5, 1.0)
            log.info("reconnecting in %.1fs", wait)
            await asyncio.sleep(wait)
            delay = min(delay * 2, self._max_delay)

    async def _session(self, ws: ClientConnection) -> None:
        await ws.send(
            protocol.hello(
                worker_id=self._worker_id,
                queue_capacity=self._queue.capacity,
                concurrency=self._queue.concurrency,
                queued=self._queue.queued + self._queue.running,
                providers=self._providers,
            )
        )
        sender = asyncio.create_task(self._send_loop(ws), name="ws-sender")
        try:
            async for raw in ws:
                self._handle(raw)
        finally:
            sender.cancel()
            await asyncio.gather(sender, return_exceptions=True)

    async def _send_loop(self, ws: ClientConnection) -> None:
        limit = max_message_bytes(ws)
        while True:
            queued = await self._outbox.peek()
            message = protocol.fit_job_result(queued, limit)
            if message is not queued:
                log.warning("job result over the server limit of %d bytes; sent an error", limit)
            await ws.send(message)
            self._outbox.pop()

    def _handle(self, raw: str | bytes) -> None:
        try:
            msg = protocol.decode(raw)
        except protocol.ProtocolError as exc:
            log.warning("dropped bad message: %s", exc)
            return

        if self._control and msg["type"] in protocol.CONTROL_REQUESTS:
            self._control.dispatch(msg)
            return
        if msg["type"] not in protocol.JOB_TYPES:
            log.warning("unsupported message type %r", msg["type"])
            self._outbox.put(protocol.unsupported(msg["type"], protocol.request_id_of(msg)))
            return

        try:
            job = protocol.parse_job(msg)
            self._check_provider(job)
        except protocol.ProtocolError as exc:
            job_id = msg.get("job_id") if isinstance(msg.get("job_id"), str) else None
            self._outbox.put(protocol.job_rejected(msg["type"], job_id, "invalid", str(exc)))
            return

        result = self._queue.enqueue(job)
        if result is EnqueueResult.ACCEPTED:
            log.info("queued %s job %s (%d waiting)", job.type, job.job_id, self._queue.queued)
        else:
            log.warning("rejected %s job %s: %s", job.type, job.job_id, result)
            self._outbox.put(protocol.job_rejected(job.type, job.job_id, result.value))

    def _check_provider(self, job: protocol.Job) -> None:
        """Raises ProtocolError unless this worker runs `job.provider` for `job.type`."""
        if job.provider not in self._providers:
            raise protocol.ProtocolError(f"provider {job.provider!r} is not enabled here")
        if job.type not in PROVIDERS[job.provider].job_types:
            raise protocol.ProtocolError(f"provider {job.provider!r} does not run {job.type!r}")
        if job.proxy and not PROVIDERS[job.provider].job_proxy:
            raise protocol.ProtocolError(f"provider {job.provider!r} takes no proxy per job")
