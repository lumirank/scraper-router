"""Outbound proxies of the workers."""

import uuid

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from db import Proxy
from repos import create_proxy, delete_proxy, list_proxies, update_proxy
from schemas import ProxyCreate, ProxyOut, ProxyUpdate
from services.worker_proxies import apply_to


def create(db: Session, body: ProxyCreate) -> ProxyOut:
    _check_login(body.username, body.password)
    try:
        proxy = create_proxy(db, body.name, body.server, body.username, body.password)
    except IntegrityError:
        raise _name_taken(db) from None
    return _out(proxy, 0)


def list_all(db: Session) -> list[ProxyOut]:
    return [_out(proxy, workers) for proxy, workers in list_proxies(db)]


def update(db: Session, proxy_id: uuid.UUID, body: ProxyUpdate) -> ProxyOut:
    """Change the fields the body sets, then apply it to its workers."""
    changes = body.model_dump(exclude_unset=True)
    current = db.get(Proxy, proxy_id)
    if current is None:
        raise _not_found()
    _check_login(
        changes.get("username", current.username),
        changes.get("password", current.password),
    )
    try:
        updated = update_proxy(db, proxy_id, changes)
    except IntegrityError:
        raise _name_taken(db) from None
    if updated is None:
        raise _not_found()
    proxy, workers, changed = updated
    apply_to(changed)
    return _out(proxy, workers)


def delete(db: Session, proxy_id: uuid.UUID):
    """Delete the proxy; its workers go back to a direct connection."""
    worker_ids = delete_proxy(db, proxy_id)
    if worker_ids is None:
        raise _not_found()
    apply_to(worker_ids)


def _out(proxy: Proxy, workers: int) -> ProxyOut:
    return ProxyOut.model_validate(proxy).model_copy(update={"workers": workers})


def _check_login(username: str, password: str):
    if password and not username:
        raise HTTPException(status.HTTP_409_CONFLICT, "A password needs a username")


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Proxy not found")


def _name_taken(db: Session) -> HTTPException:
    db.rollback()
    return HTTPException(status.HTTP_409_CONFLICT, "A proxy with this name exists")
