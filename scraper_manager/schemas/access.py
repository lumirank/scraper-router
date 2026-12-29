"""Dashboard login, access keys, and the provider key pool."""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from pydantic import ConfigDict, Field, StringConstraints, field_validator

from core.enums import (
    ApiKeyKind,
    CreditUnit,
    LimitPeriod,
    Operation,
    PageFormat,
    Provider,
)
from db import PROVIDER_KEY_MAX_LENGTH
from providers import key_pools
from repos import month_start
from schemas.common import NO_NUL_PATTERN, DocModel, KeyName, NoNulStr

# A key's spending limit; the most a Numeric(16, 6) column holds is below 10 billion
CreditLimit = Annotated[float, Field(gt=0, lt=1_000_000_000)]


class LoginRequest(DocModel):
    """A dashboard user's credentials."""

    username: NoNulStr = Field(examples=["admin"])
    """The username from `python main.py --create-user`."""
    password: NoNulStr = Field(examples=["<password>"])
    """The user's password."""


class UserOut(DocModel):
    """The signed in dashboard user."""

    username: str
    """The user's name."""


class ClientOut(DocModel):
    """The access key behind the request."""

    name: str
    """The key's name."""
    kind: ApiKeyKind
    """Always `client`."""


class ApiKeyCreate(DocModel):
    """A new access key; the server picks the key itself."""

    name: KeyName = Field(examples=["scraping worker access key"])
    """Any name, 1 to 100 characters, to tell keys apart."""
    kind: ApiKeyKind = Field(examples=["client"])
    """Who uses the key; every value is in `ApiKeyKind`."""


class ApiKeyUpdate(DocModel):
    """A change to an access key."""

    enabled: bool = Field(examples=[False])
    """False refuses the key with 401 until it is enabled again."""


class ApiKeyOut(DocModel):
    """An access key without the full key."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    """The key's id."""
    name: str
    """The key's name."""
    kind: ApiKeyKind
    """Who uses the key; every value is in `ApiKeyKind`."""
    key_prefix: str
    """The first 10 characters of the key."""
    has_key: bool
    """False for keys made before full keys were stored; only the prefix shows."""
    enabled: bool
    """False when the key is refused."""
    created_at: datetime
    """When the key was made."""
    last_used_at: datetime | None
    """When a request last sent the key; null before the first."""


class ApiKeyCreated(ApiKeyOut):
    """A new access key with the full key."""

    key: str
    """The full key: `sc_` (client) or `sf_` (worker) plus 43 random url-safe characters."""


class FullKey(DocModel):
    """A full key."""

    key: str
    """The whole key, as clients send it."""


class ProviderKeyCreate(DocModel):
    """A cloud provider's API key for its pool."""

    provider: Provider = Field(examples=["firecrawl_cloud"])
    """The cloud provider the key belongs to; `GET /admin/key-providers` lists them."""
    name: KeyName = Field(examples=["backup"])
    """Any name, 1 to 100 characters, to tell keys apart."""
    api_key: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=PROVIDER_KEY_MAX_LENGTH,
            pattern=NO_NUL_PATTERN,
        ),
    ] = Field(examples=["fc-..."])
    """The provider's API key."""
    credit_limit: CreditLimit | None = Field(default=None, examples=[1000])
    """Most the key may spend per `limit_period`, in its provider's `credit_unit`; the
    pool skips the key once it is reached. Null: no limit."""
    limit_period: LimitPeriod = LimitPeriod.MONTHLY
    """When the spending starts again from 0; every value is in `LimitPeriod`."""

    @field_validator("provider")
    @classmethod
    def _takes_keys(cls, value: Provider) -> Provider:
        if value not in key_pools():
            raise ValueError(f"{value} takes no keys; use {', '.join(key_pools())}")
        return value


class KeyProviderOut(DocModel):
    """A cloud provider that takes keys."""

    provider: str
    """The provider's name in requests."""
    label: str
    """The provider's name on the dashboard."""
    key_example: str
    """What its keys look like."""
    checks_credits: bool
    """True when the server can read a key's credits."""
    credit_unit: CreditUnit
    """What its credits and limits count; every value is in `CreditUnit`."""


class ProviderSupportOut(DocModel):
    """What a provider can run, whether or not it is available now."""

    provider: Provider
    """The provider."""
    operations: list[Operation]
    """The operations it runs."""
    formats: list[PageFormat]
    """The page formats it returns."""
    map_ports: bool
    """True when it maps a URL with a port, such as `https://example.com:8443`."""


class ProviderKeyUpdate(DocModel):
    """A change to a pool key; fields left out stay as they are."""

    enabled: bool = Field(default=True, examples=[False])
    """False takes the key out of the pool."""
    credit_limit: CreditLimit | None = Field(default=None, examples=[1000])
    """Most the key may spend per `limit_period`; null removes the limit."""
    limit_period: LimitPeriod = LimitPeriod.MONTHLY
    """When the spending starts again from 0; every value is in `LimitPeriod`."""


class ProviderKeyOut(DocModel):
    """A pool key with its stats, without the full key."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    """The key's id."""
    name: str
    """The key's name."""
    provider: str
    """The cloud provider the key belongs to."""
    key_hint: str
    """The last 4 characters of the key."""
    enabled: bool
    """False when the pool skips the key."""
    sleep_until: datetime | None
    """Rate limited until this time; null when awake."""
    spent_until: datetime | None
    """Out of credits until this time; the key gets 1 more try after it."""
    calls: int
    """Scrapes the key was taken for."""
    failures: int
    """Replies that counted against the key: 402, 429, 5xx, 401, 403, or no reply."""
    last_error: str | None
    """The latest failure's text."""
    last_used_at: datetime | None
    """When the pool last took the key."""
    credit_unit: CreditUnit
    """What every credit field of the key counts; every value is in `CreditUnit`."""
    credit_limit: float | None
    """Most the key may spend per `limit_period`; null without a limit."""
    limit_period: LimitPeriod
    """When `credits_used` starts again from 0; every value is in `LimitPeriod`."""
    credits_used: float
    """Spent in the current period. From each reply's cost on Tavily and Exa; from the
    balance drop between credit checks on Firecrawl and TinyFish."""
    limit_reached: bool
    """True while the pool skips the key for its limit."""
    credits_remaining: float | None
    """Credits left at the last good check, counted per account, not per key.
    Null before the first good check, or when the provider has no check."""
    plan_credits: float | None
    """Credits of the plan, without coupon or pay-as-you-go credits."""
    billing_period_end: datetime | None
    """When the billing period ends and the plan credits reset."""
    credits_checked_at: datetime | None
    """When the last credit check ran, good or failed."""
    credits_error: str | None
    """Why the last credit check failed; null when it worked."""
    created_at: datetime
    """When the key was added."""

    @classmethod
    def from_row(cls, row) -> "ProviderKeyOut":
        used = row.credits_used
        if (
            row.limit_period == LimitPeriod.MONTHLY
            and row.credits_used_since < month_start(datetime.now(UTC))
        ):
            used = 0
        pool = key_pools().get(row.provider)
        computed = {
            "key_hint": row.api_key[-4:],
            "credit_unit": pool.credit_unit if pool else CreditUnit.CREDITS,
            "credits_used": used,
            "limit_reached": row.credit_limit is not None and used >= row.credit_limit,
        }
        stored = {f: getattr(row, f) for f in cls.model_fields if f not in computed}
        return cls.model_validate({**stored, **computed})
