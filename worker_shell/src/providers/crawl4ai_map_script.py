"""Lists a domain's URLs with DomainMapper; runs inside the Crawl4AI container.

`Crawl4aiClient.map` sends this file on stdin; argv 1 is the job as JSON."""

import asyncio
import ipaddress
import json
import os
import signal
import socket
import sys
import tempfile
import time
from urllib.parse import urlsplit, urlunsplit

# Links whose titles go in 1 step; a step cut by the deadline is lost
HEAD_BATCH = 50
# Pages read at once; more gets a 429 from many sites
HEAD_CONCURRENCY = 10
# Longest time for all titles, in seconds
HEADS_MAX_SECONDS = 60
# Longest wait for 1 page's <head>, in seconds
HEAD_TIMEOUT_SECONDS = 5


class PublicOnlyLoop(asyncio.SelectorEventLoop):
    """Refuses connections to private addresses, on every host and redirect."""

    # Addresses of the configured proxy; it may sit in a private network
    proxy_addresses = frozenset()

    async def sock_connect(self, sock, address):
        if isinstance(address, tuple):
            ip = ipaddress.ip_address(address[0].split("%")[0])
            ip = getattr(ip, "ipv4_mapped", None) or ip
            if not ip.is_global and address[:2] not in self.proxy_addresses:
                raise OSError(f"{ip} is not a public address")
        return await super().sock_connect(sock, address)


def on_site(host, domain, subdomains):
    """The host belongs to the mapped site; `www` counts as the bare domain."""
    host = host.removeprefix("www.")
    return host == domain or (subdomains and host.endswith("." + domain))


def main_site_first(rows, domain):
    """Rows of the site itself, then each subdomain by name; the mapper mixes hosts."""

    def order(row):
        host = (urlsplit(row["url"]).hostname or "").lower().removeprefix("www.")
        return (host != domain, host)

    return sorted(rows, key=order)


def page_info(head):
    """Title and meta description of a parsed <head>; None when the page has none."""
    meta = head.get("meta") or {}
    return {
        "title": head.get("title") or meta.get("og:title") or None,
        "description": meta.get("description") or meta.get("og:description") or None,
    }


async def add_page_info(links, read_heads, deadline):
    """Fills title and description of each link; links left at `deadline` keep None."""
    for start in range(0, len(links), HEAD_BATCH):
        batch = {link["url"]: link for link in links[start : start + HEAD_BATCH]}
        try:
            async with asyncio.timeout(deadline - time.monotonic()):
                rows = await read_heads(list(batch))
        except TimeoutError:
            return
        for row in rows:
            link = batch.get(row.get("original_url"))
            if link:
                link.update(page_info(row.get("head_data") or {}))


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
                **page_info(head),
            },
        )
    return list(links.values())


async def scan(job, cache, deadline):
    from crawl4ai import AsyncUrlSeeder, DomainMapper, DomainMapperConfig, SeedingConfig

    host = (urlsplit(job["url"]).hostname or "").lower()
    domain = host.removeprefix("www.")
    config = DomainMapperConfig(**job["mapper_config"])
    subdomains = config.include_subdomains
    async with DomainMapper() as mapper:
        rows = await mapper.scan(domain if subdomains else host, config)
    if not config.query:
        rows = main_site_first(rows, domain)
    links = build_links(rows, domain, subdomains, job["ignore_query_parameters"], job["limit"])
    if config.extract_head:
        # The scan read every title already, to rank by `query`
        return links

    async with AsyncUrlSeeder(cache_root=cache) as seeder:

        async def read_heads(urls):
            return await seeder.extract_head_for_urls(
                urls,
                SeedingConfig(extract_head=True, filter_nonsense_urls=False, verbose=False),
                concurrency=HEAD_CONCURRENCY,
                timeout=HEAD_TIMEOUT_SECONDS,
            )

        await add_page_info(links, read_heads, min(deadline, time.monotonic() + HEADS_MAX_SECONDS))
    return links


def use_proxy(env):
    """Sends the scan through the container's proxy; returns the proxy's addresses."""
    proxy = env.get("CRAWL4AI_UPSTREAM_PROXY")
    if not proxy:
        return frozenset()
    # httpx reads these env vars
    env["http_proxy"] = env["https_proxy"] = proxy
    parts = urlsplit(proxy)
    found = socket.getaddrinfo(parts.hostname, parts.port or 80, type=socket.SOCK_STREAM)
    return frozenset(address[:2] for *_, address in found)


def main():
    started = time.monotonic()
    # Crawl4AI may print; only the reply goes to the real stdout
    reply = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)
    # `timeout` sends SIGTERM; a normal exit removes the cache folder
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    try:
        with tempfile.TemporaryDirectory(prefix="map-", ignore_cleanup_errors=True) as cache:
            os.environ["CRAWL4_AI_BASE_DIRECTORY"] = cache
            job = json.loads(sys.argv[1])
            PublicOnlyLoop.proxy_addresses = use_proxy(os.environ)
            # Stop reading titles in time to send the links
            deadline = started + job["timeout_seconds"] * 0.8
            with asyncio.Runner(loop_factory=PublicOnlyLoop) as runner:
                links = runner.run(scan(job, cache, deadline))
        out = {"links": links}
    except Exception as exc:  # noqa: BLE001 - every failure becomes the reply
        out = {"error": f"{type(exc).__name__}: {exc}"}
    with reply:
        json.dump(out, reply)


if __name__ == "__main__":
    main()
