import uuid
from dataclasses import dataclass, field

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from core.enums import ProxyState
from db.models import Proxy, Worker


@dataclass(frozen=True)
class ProxyTarget:
    """The proxy a worker should run with; an empty server means none."""

    revision: int
    state: str
    server: str = ""
    username: str = ""
    password: str = field(default="", repr=False)


# A change the worker does not have yet
_PENDING = {
    "proxy_state": ProxyState.PENDING.value,
    "proxy_error": None,
    "proxy_revision": Worker.proxy_revision + 1,
}


def create_proxy(
    session: Session, name: str, server: str, username: str, password: str
) -> Proxy:
    proxy = Proxy(name=name, server=server, username=username, password=password)
    session.add(proxy)
    session.commit()
    return proxy


def list_proxies(session: Session) -> list[tuple[Proxy, int]]:
    """Every proxy by name, with the number of workers assigned to it."""
    rows = session.execute(
        select(Proxy, func.count(Worker.id))
        .outerjoin(Worker, Worker.proxy_id == Proxy.id)
        .group_by(Proxy.id)
        .order_by(Proxy.name)
    )
    return [tuple(row) for row in rows]


def update_proxy(
    session: Session, proxy_id: uuid.UUID, changes: dict
) -> tuple[Proxy, int, list[uuid.UUID]] | None:
    """The proxy, its worker count, and the workers that need the change."""
    proxy = session.get(Proxy, proxy_id)
    if proxy is None:
        return None
    moved = any(
        name != "name" and getattr(proxy, name) != value
        for name, value in changes.items()
    )
    for name, value in changes.items():
        setattr(proxy, name, value)
    session.flush()
    worker_ids = _workers_of(session, proxy_id)
    if moved:
        _set_pending(session, worker_ids)
    session.commit()
    return proxy, len(worker_ids), worker_ids if moved else []


def delete_proxy(session: Session, proxy_id: uuid.UUID) -> list[uuid.UUID] | None:
    """Delete it; returns the workers that must drop it, None when not found."""
    proxy = session.get(Proxy, proxy_id)
    if proxy is None:
        return None
    worker_ids = _workers_of(session, proxy_id)
    _set_pending(session, worker_ids, proxy_id=None)
    session.delete(proxy)
    session.commit()
    return worker_ids


def assign_proxy(session: Session, worker: Worker, proxy_id: uuid.UUID | None):
    """Give a worker a proxy, or None to remove it."""
    # No proxy before or after: nothing to send
    if proxy_id is not None or worker.proxy_state is not None:
        _set_pending(session, [worker.id], proxy_id=proxy_id)
        session.commit()


def get_proxy_target(session: Session, worker_id: uuid.UUID) -> ProxyTarget | None:
    """What the worker should run with; None when the server sets no proxy."""
    worker = session.get(Worker, worker_id)
    if worker is None or worker.proxy_state is None:
        return None
    if worker.proxy is None:
        return ProxyTarget(worker.proxy_revision, worker.proxy_state)
    return ProxyTarget(
        worker.proxy_revision,
        worker.proxy_state,
        worker.proxy.server,
        worker.proxy.username,
        worker.proxy.password,
    )


def finish_proxy(
    session: Session, worker_id: uuid.UUID, revision: int, error: str | None
) -> bool:
    """Store how an apply ended; False when a newer change waits."""
    worker = session.get(Worker, worker_id, with_for_update={"of": Worker})
    if worker is None or worker.proxy_revision != revision:
        session.rollback()
        return False
    if error:
        worker.proxy_state = ProxyState.FAILED.value
    elif worker.proxy_id is None:
        # Removed; the server leaves the worker's proxy alone from now on
        worker.proxy_state = None
    else:
        worker.proxy_state = ProxyState.APPLIED.value
    worker.proxy_error = error.replace("\x00", "") if error else None
    session.commit()
    return True


def _workers_of(session: Session, proxy_id: uuid.UUID) -> list[uuid.UUID]:
    return list(session.scalars(select(Worker.id).where(Worker.proxy_id == proxy_id)))


def _set_pending(session: Session, worker_ids: list[uuid.UUID], **values):
    session.execute(
        update(Worker).where(Worker.id.in_(worker_ids)).values(**_PENDING, **values)
    )
