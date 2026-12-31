"""The worker websocket: handshake, hello, then frames to the hub."""

import asyncio
import contextlib

from fastapi import WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

from db import WORKER_NAME_MAX_LENGTH
from services import worker_proxies
from services.worker_hub import (
    PROTOCOL_VERSION,
    WORKER_MAX_MESSAGE_BYTES,
    WS_POLICY_VIOLATION,
    HelloError,
    WorkerConnection,
    parse_hello,
    worker_hub,
)
from services.worker_sessions import (
    in_worker_db,
    use_worker_key,
    worker_offline,
    worker_online,
)
from utils.logger import get_logger

logger = get_logger(__name__)

# Seconds a new worker websocket has to send hello
WORKER_HELLO_TIMEOUT_SECONDS = 10
# Websocket close code when a newer connection of the same worker takes over
WS_REPLACED = 4000


async def serve(websocket: WebSocket):
    """Check the handshake and hello, register the worker, relay its frames."""
    if websocket.headers.get("x-protocol-version") != str(PROTOCOL_VERSION):
        await _deny(websocket, 400, f"X-Protocol-Version must be {PROTOCOL_VERSION}")
        return
    scheme, _, key = websocket.headers.get("authorization", "").partition(" ")
    api_key = None
    if scheme.lower() == "bearer" and key.strip():
        api_key = await in_worker_db(use_worker_key, key.strip())
    if api_key is None:
        await _deny(websocket, 401, "Invalid worker key")
        return

    await websocket.accept(
        headers=[(b"x-max-message-bytes", str(WORKER_MAX_MESSAGE_BYTES).encode())]
    )
    try:
        message = await asyncio.wait_for(
            websocket.receive(), WORKER_HELLO_TIMEOUT_SECONDS
        )
        hello = parse_hello(
            message.get("text") or message.get("bytes"), WORKER_NAME_MAX_LENGTH
        )
    except (TimeoutError, HelloError) as e:
        # The worker may have closed already
        with contextlib.suppress(RuntimeError):
            await websocket.close(WS_POLICY_VIOLATION, str(e)[:120])
        return

    stored = await in_worker_db(worker_online, api_key.id, hello)
    if stored is None:
        with contextlib.suppress(RuntimeError):
            await websocket.close(WS_POLICY_VIOLATION, "worker key deleted")
        return
    worker_id, enabled, sets_proxy = stored
    conn = WorkerConnection(
        worker_id=worker_id,
        name=hello.worker_id,
        concurrency=hello.concurrency,
        enabled=enabled,
        providers=frozenset(hello.providers),
        send=websocket.send_text,
        close=websocket.close,
        orphans=hello.queued,
        # No job runs before the worker has its proxy
        paused=sets_proxy,
    )
    old = worker_hub.add(conn)
    if sets_proxy:
        worker_proxies.start(conn)
    if old is not None:
        with contextlib.suppress(RuntimeError):
            await old.close(WS_REPLACED, "replaced by a newer connection")
    logger.info(
        f"Worker {conn.name} connected: {', '.join(hello.providers)}, "
        f"{hello.concurrency} slots, {hello.queued} jobs still running"
    )
    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break
            worker_hub.handle(conn, message.get("text") or message.get("bytes"))
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        if worker_hub.remove(conn):
            await in_worker_db(worker_offline, worker_id)
        logger.info(f"Worker {conn.name} disconnected")


async def _deny(websocket: WebSocket, status_code: int, error: str):
    """Refuse the handshake with an HTTP status; close 1008 when the server cannot."""
    try:
        await websocket.send_denial_response(
            JSONResponse({"detail": error}, status_code=status_code)
        )
    except RuntimeError:
        await websocket.close(WS_POLICY_VIOLATION, error)
