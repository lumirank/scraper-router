"""Outbound proxies workers scrape through."""

import re
import uuid
from datetime import datetime
from typing import Annotated
from urllib.parse import unquote, urlsplit

from pydantic import (
    AfterValidator,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from db import PROXY_LOGIN_MAX_LENGTH, PROXY_SERVER_MAX_LENGTH
from schemas.common import DocModel, KeyName

# Longest address a request takes; a percent-encoded login is longer than a stored one
PROXY_ADDRESS_MAX_LENGTH = 2000


# Port of an address that names none
DEFAULT_PORT = 80


def _check_login(value: str) -> str:
    # The worker's settings file can't hold a quote, a backslash, or a control character
    if len(value) > PROXY_LOGIN_MAX_LENGTH or re.search(r"['\\\x00-\x1f\x7f]", value):
        raise ValueError(
            f"a proxy username or password takes at most {PROXY_LOGIN_MAX_LENGTH} "
            "characters, without ', \\, or control characters"
        )
    return value


def split_address(value: str) -> tuple[str, str | None, str]:
    """`[http://][user[:pass]@]host[:port]` as server, username, and password.

    The username is None without a login. Error texts leave the login out."""
    match = re.match(r"([A-Za-z][A-Za-z0-9+.-]*)://", value)
    if match and match[1].lower() != "http":
        raise ValueError("only http:// proxies work; use user:pass@host:port")
    rest = value[match.end() :] if match else value
    # The last @ ends the login; a raw password may hold @, /, ?, or #
    login, at, address = rest.rpartition("@")
    try:
        parts = urlsplit(f"//{address}")
        host = parts.hostname
        port = DEFAULT_PORT if parts.port is None else parts.port
        username, _, password = login.partition(":")
        username = unquote(username, errors="strict")
        password = unquote(password, errors="strict")
    except ValueError:
        raise ValueError("use user:pass@host:port or http://host:port") from None
    extra = parts.path not in ("", "/") or parts.query or parts.fragment
    if not host or not port or extra or (at and not username):
        raise ValueError("use user:pass@host:port or http://host:port")
    server = f"http://[{host}]:{port}" if ":" in host else f"http://{host}:{port}"
    if len(server) > PROXY_SERVER_MAX_LENGTH:
        raise ValueError("the proxy host is too long")
    return server, _check_login(username) if at else None, _check_login(password)


def _checked_address(value: str) -> str:
    split_address(value)
    return value


# An address with or without a login; the models below split it
ProxyAddress = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        max_length=PROXY_ADDRESS_MAX_LENGTH,
        pattern=r"^[^\s\x00]+$",
    ),
    AfterValidator(_checked_address),
]
ProxyLogin = Annotated[str, AfterValidator(_check_login)]


class _ProxyFields(DocModel):
    """Moves a login in `server` to `username` and `password`."""

    @model_validator(mode="after")
    def _split_server(self):
        if "server" not in self.model_fields_set:
            return self
        self.server, username, password = split_address(self.server)
        if username is not None:
            if self.username or self.password:
                raise ValueError("send the login in server or in username, not both")
            self.username, self.password = username, password
        return self


class ProxyCreate(_ProxyFields):
    """A proxy to assign to workers."""

    name: KeyName = Field(examples=["residential-us"])
    """Any name, 1 to 100 characters; no 2 proxies share one."""
    server: ProxyAddress = Field(examples=["user:pass@gate.example.com:8000"])
    """Its address: `user:pass@host:port`, `host:port`, or either with `http://`. Port
    80 without one. HTTP proxies only, for http and https pages. A login here fills
    `username` and `password`."""
    username: ProxyLogin = Field(default="", examples=["customer-1"])
    """Its username; empty without a login."""
    password: ProxyLogin = Field(default="", examples=["..."])
    """Its password; no reply shows it."""


class ProxyUpdate(_ProxyFields):
    """A change to a proxy; fields left out stay as they are."""

    name: KeyName = Field(default="", examples=["residential-us"])
    """Its new name."""
    server: ProxyAddress = Field(
        default="", examples=["user:pass@gate.example.com:8000"]
    )
    """Its new address; a login in it replaces `username` and `password`."""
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


class RequestProxy(DocModel):
    """A proxy for 1 request; unknown fields get 422."""

    model_config = ConfigDict(extra="forbid")

    url: ProxyAddress = Field(examples=["gate.example.com:8000"])
    """Its address: `user:pass@host:port`, `host:port`, or either with `http://`."""
    username: ProxyLogin = Field(default="", examples=["customer-1"])
    """Its username, when `url` holds no login."""
    password: ProxyLogin = Field(default="", examples=["..."])
    """Its password; the call log shows stars."""

    @model_validator(mode="after")
    def _split_url(self):
        self.url, username, password = split_address(self.url)
        if username is not None:
            if self.username or self.password:
                raise ValueError("send the login in url or in username, not both")
            self.username, self.password = username, password
        if self.password and not self.username:
            raise ValueError("a password needs a username")
        return self


class ProxyField(DocModel):
    """A request that can bring its own proxy."""

    # The validator turns a string into the object
    proxy: RequestProxy | str | None = None
    """Load this request's pages through this proxy: `"user:pass@host:port"`, or an
    object with `url`, `username`, and `password`. Its address must be public.
    `crawl4ai` workers use it, in place of the worker's proxy; `firecrawl` skips the
    request; `_cloud` providers ignore it."""
    proxy_id: uuid.UUID | None = None
    """The same with a proxy saved on the dashboard: the `id` on its Proxies page. Not
    with `proxy`."""

    @field_validator("proxy", mode="before")
    @classmethod
    def _address_alone(cls, value):
        return {"url": value} if isinstance(value, str) else value

    @model_validator(mode="after")
    def _one_proxy(self):
        if self.proxy is not None and self.proxy_id is not None:
            raise ValueError("use proxy or proxy_id, not both")
        return self
