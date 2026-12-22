"""Client key check."""

from fastapi import APIRouter

from core.deps import ClientKey
from routes.responses import errors
from schemas import ClientOut

router = APIRouter()


@router.get(
    "/client/me",
    response_model=ClientOut,
    tags=["Client"],
    responses=errors(401, texts={401: "Missing, wrong, or disabled client key."}),
)
def client_me(api_key: ClientKey):
    """Check a client key.

    The name and kind of the client key sent as Bearer or `X-API-Key`."""
    return {"name": api_key.name, "kind": api_key.kind}
