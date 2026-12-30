"""Proxy routes; admin session required."""

import uuid

from fastapi import APIRouter, status

from controllers import proxies
from core.deps import CurrentUser, DbSession
from routes.responses import errors
from schemas import ProxyCreate, ProxyOut, ProxyUpdate

router = APIRouter()

CONFLICT = {409: "The name is taken, or a password has no username."}


@router.post(
    "/admin/proxies",
    response_model=ProxyOut,
    status_code=status.HTTP_201_CREATED,
    tags=["Proxies"],
    responses=errors(401, 409, texts=CONFLICT),
)
def admin_create_proxy(body: ProxyCreate, db: DbSession, user: CurrentUser):
    """Add a proxy.

    No worker uses it until Update worker assigns it with `proxy_id`."""
    return proxies.create(db, body)


@router.get(
    "/admin/proxies",
    response_model=list[ProxyOut],
    tags=["Proxies"],
    responses=errors(401),
)
def admin_list_proxies(db: DbSession, user: CurrentUser):
    """List proxies.

    Every proxy by name, with its worker count."""
    return proxies.list_all(db)


@router.patch(
    "/admin/proxies/{proxy_id}",
    response_model=ProxyOut,
    tags=["Proxies"],
    responses=errors(401, 404, 409, texts=CONFLICT),
)
def admin_update_proxy(
    proxy_id: uuid.UUID, body: ProxyUpdate, db: DbSession, user: CurrentUser
):
    """Update a proxy.

    Changes only the fields sent. A new address or login goes to every worker
    assigned to it: running jobs finish, then its provider containers restart."""
    return proxies.update(db, proxy_id, body)


@router.delete(
    "/admin/proxies/{proxy_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Proxies"],
    responses=errors(401, 404),
)
def admin_delete_proxy(proxy_id: uuid.UUID, db: DbSession, user: CurrentUser):
    """Delete a proxy.

    Its workers go back to a direct connection."""
    proxies.delete(db, proxy_id)
