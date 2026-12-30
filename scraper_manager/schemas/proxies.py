"""Outbound proxies workers scrape through."""

import uuid
from datetime import datetime
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import AfterValidator, ConfigDict, Field, StringConstraints

from db import PROXY_LOGIN_MAX_LENGTH, PROXY_SERVER_MAX_LENGTH
from schemas.common import DocModel, KeyName


def _proxy_server(value: str) -> str:
    """`host:port` as `http://host:port`; both providers take HTTP proxies only."""
    try:
        parts = urlsplit(value if "://" in value else f"http://{value}")
        host, port = parts.hostname, parts.port
    except ValueError as e:
        raise ValueError("use http://host:port") from e
    if parts.scheme != "http":
        raise ValueError("only http:// proxies work; use http://host:port")
    if parts.username is not None or parts.password is not None:
        raise ValueError("send the login in username and password")
    extra = parts.path not in ("", "/") or parts.query or parts.fragment
    if not host or not port or extra:
        raise ValueError("use http://host:port")
    return f"http://[{host}]:{port}" if ":" in host else f"http://{host}:{port}"


ProxyServer = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        max_length=PROXY_SERVER_MAX_LENGTH - len("http://"),
        pattern=r"^[^\s\x00]+$",
    ),
    AfterValidator(_proxy_server),
]
# The worker's settings file can't hold a quote, a backslash, or a control character
ProxyLogin = Annotated[
    str,
    StringConstraints(
        max_length=PROXY_LOGIN_MAX_LENGTH, pattern=r"^[^'\\\x00-\x1f\x7f]*$"
    ),
]


class ProxyCreate(DocModel):
    """A proxy to assign to workers."""

    name: KeyName = Field(examples=["residential-us"])
    """Any name, 1 to 100 characters; no 2 proxies share one."""
    server: ProxyServer = Field(examples=["http://gate.example.com:8000"])
    """Its address, `http://host:port`; HTTP proxies only, for http and https pages."""
    username: ProxyLogin = Field(default="", examples=["customer-1"])
    """Its username; empty without a login."""
    password: ProxyLogin = Field(default="", examples=["..."])
    """Its password; no reply shows it."""


class ProxyUpdate(DocModel):
    """A change to a proxy; fields left out stay as they are."""

    name: KeyName = Field(default="", examples=["residential-us"])
    """Its new name."""
    server: ProxyServer = Field(default="", examples=["http://gate.example.com:8000"])
    """Its new address, `http://host:port`."""
    username: ProxyLogin = Field(default="", examples=["customer-1"])
    """Its new username; empty removes it."""
    password: ProxyLogin = Field(default="", examples=["..."])
    """Its new password; empty removes it."""


class ProxyOut(DocModel):
    """A proxy, without its password."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    """The proxy's id."""
    name: str
    """Its name."""
    server: str
    """Its address, `http://host:port`."""
    username: str
    """Its username; empty without a login."""
    has_password: bool
    """True when it has a password."""
    workers: int = 0
    """Workers assigned to it."""
    created_at: datetime
    """When it was added."""
