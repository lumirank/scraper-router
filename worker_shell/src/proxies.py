"""The proxy of 1 job: checks its address and hides its login in errors."""

import asyncio
import ipaddress
import socket
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit

# IPv6 ranges that carry an IPv4 address
_CARRIES_IPV4 = tuple(ipaddress.ip_network(n) for n in ("::/96", "64:ff9b::/96", "2002::/16"))


class ProxyError(ValueError):
    """The worker does not use this proxy."""


@dataclass(frozen=True)
class JobProxy:
    # http://user:pass@host:port, login percent-encoded
    url: str = field(repr=False)
    # True: an admin saved it, so it may sit in a private network
    allow_private: bool = False

    def hide(self, text: str) -> str:
        """`text` with the proxy's login replaced by stars."""
        login, at, _ = urlsplit(self.url).netloc.rpartition("@")
        password = login.partition(":")[2]
        for secret in (login if at else "", password, unquote(password)):
            if secret:
                text = text.replace(secret, "***")
        return text


async def dial_url(proxy: JobProxy) -> str:
    """The URL to connect to; a public-only proxy comes back with its checked IP."""
    if proxy.allow_private:
        return proxy.url
    parts = urlsplit(proxy.url)
    try:
        found = await asyncio.get_running_loop().getaddrinfo(
            parts.hostname, parts.port, type=socket.SOCK_STREAM
        )
    except (OSError, UnicodeError) as exc:
        raise ProxyError("proxy host name not found") from exc
    addresses = [address[0] for *_, address in found]
    if not addresses or not all(is_public(address) for address in addresses):
        raise ProxyError("proxy must have a public address")
    host = f"[{addresses[0]}]" if ":" in addresses[0] else addresses[0]
    login, at, _ = parts.netloc.rpartition("@")
    return f"http://{login}{at}{host}:{parts.port}"


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    if ip.version == 6 and any(ip in network for network in _CARRIES_IPV4):
        return False
    return ip.is_global and not ip.is_multicast
