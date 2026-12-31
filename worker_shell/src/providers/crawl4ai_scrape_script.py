"""Scrapes 1 URL with its own browser; runs inside the Crawl4AI container.

`Crawl4aiClient` sends this file on stdin for a job with a proxy; argv 1 is the job."""

import asyncio
import json
import os
import signal
import sys


async def scrape(job):
    """The Crawl4AI server's own /crawl handler, behind a new pinning proxy."""
    sys.path.insert(0, "/app")
    from api import handle_crawl_request
    from crawl4ai.egress_policy import set_egress_proxy as set_library_proxy
    from crawler_pool import close_all
    from egress_broker import set_egress_proxy
    from egress_proxy import PinningProxy
    from fastapi import HTTPException
    from utils import load_config

    # Checks every address, then dials it through CRAWL4AI_UPSTREAM_PROXY
    pinning = PinningProxy()
    url = await pinning.start()
    set_egress_proxy(url)
    set_library_proxy(url)
    try:
        reply = await handle_crawl_request(
            [job["url"]],
            job.get("browser_config") or {},
            job.get("crawler_config") or {},
            load_config(),
        )
        return {"status_code": 200, "body": {"success": True, "results": reply["results"]}}
    except HTTPException as exc:
        return {"status_code": exc.status_code, "body": {"detail": exc.detail}}
    finally:
        # The proxy ends with the process; its stop() waits for idle connections
        await close_all()


def main():
    # Crawl4AI may print; only the reply goes to the real stdout
    reply = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)
    # `timeout` sends SIGTERM; a normal exit closes the browser
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    try:
        out = asyncio.run(scrape(json.loads(sys.argv[1])))
    except Exception as exc:  # noqa: BLE001 - every failure becomes the reply
        out = {"error": f"{type(exc).__name__}: {exc}"}
    with reply:
        json.dump(out, reply)


if __name__ == "__main__":
    main()
