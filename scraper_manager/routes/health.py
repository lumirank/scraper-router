"""Service routes: health check and the root redirect."""

from fastapi import APIRouter
from fastapi.responses import RedirectResponse

from controllers import health as health_controller
from schemas import Health

router = APIRouter()


@router.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/dashboard/")


@router.get(
    "/health",
    response_model=Health,
    tags=["Service"],
    responses={503: {"model": Health, "description": "Postgres does not answer."}},
)
def health():
    """Check health.

    Check that the server and Postgres answer. Needs no login or key."""
    return health_controller.health()
