"""What a cloud provider's credit check returns or raises."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class CreditUsage:
    """What 1 key's account has left, in its provider's credit unit."""

    remaining: float
    plan: float | None
    period_end: datetime | None


class CreditCheckError(Exception):
    """The provider gave no usable credit usage for the key."""
