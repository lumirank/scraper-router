"""Shared result type for every scraper provider client."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ScrapeOutcome:
    success: bool
    # Provider API HTTP status; None when the API did not answer.
    status_code: int | None
    data: Any
    error: str | None


def transport_error(exc: Exception) -> ScrapeOutcome:
    return ScrapeOutcome(False, None, None, f"{type(exc).__name__}: {exc}")
