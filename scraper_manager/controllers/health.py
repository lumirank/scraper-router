"""Service health."""

from fastapi.responses import JSONResponse

from db import database_ready


def health() -> dict | JSONResponse:
    if not database_ready():
        return JSONResponse(
            status_code=503, content={"status": "error", "database": "unreachable"}
        )
    return {"status": "ok", "database": "ok"}
