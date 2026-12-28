"""Provider support route; admin session required."""

from fastapi import APIRouter

from controllers import providers
from core.deps import CurrentUser
from routes.responses import errors
from schemas import ProviderSupportOut

router = APIRouter()


@router.get(
    "/admin/providers",
    response_model=list[ProviderSupportOut],
    tags=["Providers"],
    responses=errors(401),
)
def admin_list_providers(user: CurrentUser):
    """List what each provider can run.

    The operations and page formats of each provider, with
    `SELF_HOSTED_UNSUPPORTED` applied. A listed provider can still be unavailable."""
    return providers.list_support()
