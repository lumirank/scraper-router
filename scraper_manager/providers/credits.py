"""What a cloud provider's credit check returns or raises."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class CreditUsage:
    """Credits of 1 key's account."""

    remaining: int
    plan: int | None
    period_end: datetime | None


class CreditCheckError(Exception):
    """The provider gave no usable credit usage for the key."""
