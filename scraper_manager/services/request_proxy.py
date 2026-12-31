"""The proxy a request brings: read from its body, hidden in the call log."""

from sqlalchemy.orm import Session

from core.errors import ErrorCode, Failure
from db import Proxy
from schemas import DocModel, RequestProxy
from utils.proxies import login_url

HIDDEN = "***"


def resolve(db: Session, body: DocModel) -> dict | Failure | None:
    """The request's proxy as `fields["proxy"]`; None without one."""
    proxy = getattr(body, "proxy", None)
    if isinstance(proxy, RequestProxy):
        # A client names this address, so the worker takes a public one only
        return _fields(proxy.url, proxy.username, proxy.password, False)
    proxy_id = getattr(body, "proxy_id", None)
    if proxy_id is None:
        return None
    saved = db.get(Proxy, proxy_id)
    if saved is None:
        return Failure(
            400, ErrorCode.PROXY_NOT_FOUND, f"No saved proxy has id {proxy_id}"
        )
    return _fields(saved.server, saved.username, saved.password, True)


def worker_message(proxy: dict) -> dict:
    """The proxy as a job's `proxy` object; see docs/websocket_protocol.md."""
    url = login_url(proxy["server"], proxy["username"], proxy["password"])
    return {"url": url, "allow_private": proxy["allow_private"]}


def hide_password(request_body: dict) -> dict:
    """The request body for the call log, its proxy password as stars."""
    proxy = request_body.get("proxy")
    if not proxy or not proxy.get("password"):
        return request_body
    return {**request_body, "proxy": {**proxy, "password": HIDDEN}}


def _fields(server: str, username: str, password: str, allow_private: bool) -> dict:
    return {
        "server": server,
        "username": username,
        "password": password,
        "allow_private": allow_private,
    }
