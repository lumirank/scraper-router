"""HTTP routers, 1 module per area; the app includes ROUTERS in this order."""

from routes import (
    access_keys,
    auth,
    calls,
    client,
    firecrawl_keys,
    health,
    scraper,
    worker_socket,
    workers,
)

ROUTERS = [
    health.router,
    auth.router,
    access_keys.router,
    firecrawl_keys.router,
    calls.router,
    workers.router,
    client.router,
    scraper.router,
    worker_socket.router,
]

__all__ = ["ROUTERS"]
