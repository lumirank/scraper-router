"""The FastAPI app: lifespan, static files, and every router."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Response
from fastapi.staticfiles import StaticFiles

from api_docs import DOCS_DIR, build_openapi
from routes import ROUTERS
from services import background
from services.worker_hub import worker_hub

# Dashboard page, scripts, and styles
DASHBOARD_DIR = Path(__file__).parent / "dashboard"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Start the hub, sync the database, start the background loops."""
    worker_hub.start()
    background.startup_sync()
    stop = background.start_loops()
    yield
    stop.set()
    worker_hub.stop()


class _RevalidatedFiles(StaticFiles):
    """Static files a browser checks with the server on each load.

    An unchanged file still answers 304 by its ETag; a deploy shows at once."""

    async def get_response(self, path: str, scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


def _cache_openapi() -> dict:
    app.openapi_schema = build_openapi(app)
    return app.openapi_schema


app = FastAPI(title="scraper_manager", lifespan=lifespan)
# /docs and /openapi.json serve the same schema as the generated docs/ files
app.openapi = lambda: app.openapi_schema or _cache_openapi()
app.mount(
    "/dashboard", _RevalidatedFiles(directory=DASHBOARD_DIR, html=True), "dashboard"
)
# API guide, reference, and Postman collection, linked from the dashboard Docs tab
app.mount("/api-docs", _RevalidatedFiles(directory=DOCS_DIR), "api-docs")
for router in ROUTERS:
    app.include_router(router)
