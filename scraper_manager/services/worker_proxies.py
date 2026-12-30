"""Sends each worker its assigned proxy: config_set, then docker_up."""

import asyncio
import time
import uuid
from urllib.parse import quote

from sqlalchemy.exc import SQLAlchemyError

from core.enums import ProxyState
from db import SessionLocal
from repos import ProxyTarget, finish_proxy, get_proxy_target
from services.worker_hub import WorkerConnection, worker_hub
from services.worker_sessions import in_worker_db
from utils.logger import get_logger

logger = get_logger(__name__)

# Longest wait for a worker's running jobs before its containers restart
DRAIN_SECONDS = 300
# Longest wait for a config_get or config_set reply
CONFIG_SECONDS = 30
# Longest wait for provider APIs after docker_up
API_WAIT_SECONDS = 180
# Longest wait for the docker_up reply; the worker allows compose 600 seconds
DOCKER_SECONDS = 600 + API_WAIT_SECONDS + 60
# Seconds between tries while another docker action runs on the worker
BUSY_RETRY_SECONDS = 5
ERROR_MAX_LENGTH = 500


class ApplyError(Exception):
    """The worker did not take the proxy."""


def apply_to(worker_ids: list[uuid.UUID]):
    """Apply each connected worker's proxy in the background; sync routes call it.

    An offline worker gets it on its next connect."""
    if worker_hub.loop is not None and worker_ids:
        worker_hub.call(_start_all, worker_ids)


def _start_all(worker_ids: list[uuid.UUID]):
    for worker_id in worker_ids:
        conn = worker_hub.connection(worker_id)
        if conn is not None:
            start(conn)


def start(conn: WorkerConnection):
    """Bring a worker's proxy up to date, 1 apply at a time per connection."""
    if conn.proxy_busy:
        conn.proxy_again = True
        return
    conn.proxy_busy = True
    worker_hub.spawn(_run(conn))


async def _run(conn: WorkerConnection):
    try:
        while True:
            conn.proxy_again = False
            if await _sync(conn) and not conn.proxy_again:
                return
    except SQLAlchemyError as e:
        logger.error(f"Proxy of worker {conn.name} not applied, Postgres error: {e}")
    finally:
        conn.proxy_busy = False
        worker_hub.resume(conn)


async def _sync(conn: WorkerConnection) -> bool:
    """Apply the assigned proxy; False when a newer change waits."""
    target = await in_worker_db(_load, conn.worker_id)
    if target is None:
        return True
    try:
        if target.state == ProxyState.APPLIED and await _has(conn, target):
            return True
        await _apply(conn, target)
        error = None
    except (ApplyError, TimeoutError) as e:
        error = str(e) or "the worker did not reply in time"
    except Exception as e:
        # A closed connection keeps the change for the next connect
        logger.warning(f"Proxy of worker {conn.name} not applied: {type(e).__name__}")
        return True
    if error:
        logger.warning(f"Worker {conn.name} did not take its proxy: {error}")
    else:
        logger.info(f"Worker {conn.name} runs with proxy {target.server or 'none'}")
    return await in_worker_db(
        _finish, conn.worker_id, target.revision, error and error[:ERROR_MAX_LENGTH]
    )


async def _apply(conn: WorkerConnection, target: ProxyTarget):
    await worker_hub.pause(conn, DRAIN_SECONDS)
    reply = await worker_hub.request(
        conn, "config_set", {"settings": {"proxy": proxy_url(target)}}, CONFIG_SECONDS
    )
    if reply.get("success") is not True:
        error = str(reply.get("error"))
        if error.startswith("unknown setting"):
            error = "this worker version has no proxy setting; update the worker"
        raise ApplyError(error)

    deadline = time.monotonic() + DOCKER_SECONDS
    while True:
        reply = await worker_hub.request(
            conn,
            "docker_up",
            {"wait": True, "timeout_seconds": API_WAIT_SECONDS},
            DOCKER_SECONDS,
        )
        if reply.get("reason") != "busy" or time.monotonic() >= deadline:
            break
        await asyncio.sleep(BUSY_RETRY_SECONDS)
    if reply.get("success") is not True:
        raise ApplyError(f"docker_up failed: {reply.get('error')}")
    if not await _has(conn, target):
        raise ApplyError("PROXY env vars on the worker override the proxy; unset them")
    # The heartbeat may have seen the provider APIs down during the restart
    await worker_hub.check_health(conn)


async def _has(conn: WorkerConnection, target: ProxyTarget) -> bool:
    """The worker's settings hold this proxy; its password is compared masked."""
    reply = await worker_hub.request(conn, "config_get", {}, CONFIG_SECONDS)
    settings = reply.get("settings") or {}
    return (
        settings.get("PROXY_SERVER", ""),
        settings.get("PROXY_USERNAME", ""),
        settings.get("PROXY_PASSWORD", ""),
    ) == (target.server, target.username, _masked(target.password))


def _masked(value: str) -> str:
    """A secret as config_get shows it: 4 characters, then stars."""
    return value and value[:4] + "*" * max(len(value) - 4, 4)


def proxy_url(target: ProxyTarget) -> str:
    """`http://user:pass@host:port`, login percent-encoded; empty for no proxy."""
    if not target.username:
        return target.server
    login = quote(target.username, safe="")
    if target.password:
        login += ":" + quote(target.password, safe="")
    return target.server.replace("://", f"://{login}@", 1)


def _load(worker_id: uuid.UUID) -> ProxyTarget | None:
    with SessionLocal() as session:
        return get_proxy_target(session, worker_id)


def _finish(worker_id: uuid.UUID, revision: int, error: str | None) -> bool:
    with SessionLocal() as session:
        return finish_proxy(session, worker_id, revision, error)
