"""Lists a domain's URLs with DomainMapper; runs inside the Crawl4AI container.

`Crawl4aiClient.map` sends this file on stdin; argv 1 is the job as JSON."""

import asyncio
import ipaddress
import json
import os
import signal
import sys
import tempfile
from urllib.parse import urlsplit, urlunsplit


class PublicOnlyLoop(asyncio.SelectorEventLoop):
    """Refuses connections to private addresses, on every host and redirect."""

    async def sock_connect(self, sock, address):
        if isinstance(address, tuple):
            ip = ipaddress.ip_address(address[0].split("%")[0])
            ip = getattr(ip, "ipv4_mapped", None) or ip
            if not ip.is_global:
                raise OSError(f"{ip} is not a public address")
        return await super().sock_connect(sock, address)


def on_site(host, domain, subdomains):
    """The host belongs to the mapped site; `www` counts as the bare domain."""
    host = host.removeprefix("www.")
    return host == domain or (subdomains and host.endswith("." + domain))


def build_links(rows, domain, subdomains, ignore_query, limit):
    """Mapper rows as links: on the site, no repeats, at most `limit`."""
    links = {}
    for row in rows:
        if len(links) >= limit:
            break
        parts = urlsplit(row["url"])
        if row.get("status", "valid") != "valid" or parts.scheme not in ("http", "https"):
            continue
        if not on_site((parts.hostname or "").lower(), domain, subdomains):
            continue
        url = urlunsplit(parts._replace(query="" if ignore_query else parts.query, fragment=""))
        head = row.get("head_data") or {}
        links.setdefault(
            url.rstrip("/"),
            {
                "url": url,
                "title": head.get("title"),
                "description": (head.get("meta") or {}).get("description"),
            },
        )
    return list(links.values())


async def scan(job):
    from crawl4ai import DomainMapper, DomainMapperConfig

    host = (urlsplit(job["url"]).hostname or "").lower()
    domain = host.removeprefix("www.")
    config = DomainMapperConfig(**job["mapper_config"])
    subdomains = config.include_subdomains
    async with DomainMapper() as mapper:
        rows = await mapper.scan(domain if subdomains else host, config)
    return build_links(rows, domain, subdomains, job["ignore_query_parameters"], job["limit"])


def main():
    # Crawl4AI may print; only the reply goes to the real stdout
    reply = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)
    # `timeout` sends SIGTERM; a normal exit removes the cache folder
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    try:
        with tempfile.TemporaryDirectory(prefix="map-", ignore_cleanup_errors=True) as cache:
            os.environ["CRAWL4_AI_BASE_DIRECTORY"] = cache
            with asyncio.Runner(loop_factory=PublicOnlyLoop) as runner:
                links = runner.run(scan(json.loads(sys.argv[1])))
        out = {"links": links}
    except Exception as exc:  # noqa: BLE001 - every failure becomes the reply
        out = {"error": f"{type(exc).__name__}: {exc}"}
    with reply:
        json.dump(out, reply)


if __name__ == "__main__":
    main()
