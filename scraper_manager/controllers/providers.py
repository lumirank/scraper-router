"""What each provider can run."""

from providers import PROVIDER_SPECS, provider_support
from schemas import ProviderSupportOut


def list_support() -> list[ProviderSupportOut]:
    return [
        ProviderSupportOut.model_validate(provider_support(name), from_attributes=True)
        for name in PROVIDER_SPECS
    ]
