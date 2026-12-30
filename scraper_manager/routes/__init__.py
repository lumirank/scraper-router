"""HTTP routers, 1 module per area; the app includes ROUTERS in this order."""

from routes import (
    access_keys,
    auth,
    cache,
    calls,
    client,
    health,
    provider_keys,
    providers,
    proxies,
    scraper,
    worker_socket,
    workers,
)

ROUTERS = [
    health.router,
    auth.router,
    access_keys.router,
    provider_keys.router,
    providers.router,
    calls.router,
    cache.router,
    workers.router,
    proxies.router,
    client.router,
    scraper.router,
    worker_socket.router,
]

__all__ = ["ROUTERS"]
