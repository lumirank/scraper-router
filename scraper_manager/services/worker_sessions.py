"""Worker websocket database calls, on their own executor."""

import asyncio
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy.exc import SQLAlchemyError

from core.enums import ApiKeyKind
from db import ApiKey, SessionLocal
from repos import get_api_key, set_worker_offline, set_worker_online, use_api_key
from services.worker_hub import Hello
from utils import hash_token
from utils.logger import get_logger

logger = get_logger(__name__)

# Worker socket database calls; scrapes waiting for a worker hold the shared pool
WORKER_DB_EXECUTOR = ThreadPoolExecutor(4, thread_name_prefix="worker-db")


async def in_worker_db(function: Callable, *args):
    """Run a database call on the worker executor."""
    return await asyncio.get_running_loop().run_in_executor(
        WORKER_DB_EXECUTOR, function, *args
    )


def use_worker_key(key: str) -> ApiKey | None:
    with SessionLocal() as session:
        return use_api_key(session, hash_token(key), ApiKeyKind.WORKER)


def worker_online(
    api_key_id: uuid.UUID, hello: Hello
) -> tuple[uuid.UUID, bool, bool] | None:
    """Store the worker as online; its id, enabled, and if the server sets its proxy.

    None when its key was deleted since the handshake."""
    with SessionLocal() as session:
        if get_api_key(session, api_key_id) is None:
            return None
        return set_worker_online(
            session,
            api_key_id,
            hello.worker_id,
            hello.concurrency,
            list(hello.providers),
        )


def worker_offline(worker_id: uuid.UUID):
    try:
        with SessionLocal() as session:
            set_worker_offline(session, worker_id)
    except SQLAlchemyError as e:
        logger.error(f"Worker offline write failed: {e}")
