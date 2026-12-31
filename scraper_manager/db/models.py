import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from core.enums import (
    ApiKeyKind,
    CacheStatus,
    CallStatus,
    LimitPeriod,
    Operation,
    Provider,
    ProxyState,
    ServedBy,
    values,
)

# Longest username the dashboard accepts
USERNAME_MAX_LENGTH = 64
# Longest name of an API key or a provider key
KEY_NAME_MAX_LENGTH = 100
# Longest provider key the pool stores
PROVIDER_KEY_MAX_LENGTH = 200
# Clients call the scraper API, workers run the providers
API_KEY_KINDS = values(ApiKeyKind)
# Scraper providers a call can run on
PROVIDERS = values(Provider)
# Longest URL a call log keeps
CALL_URL_MAX_LENGTH = 2000
# Who gave the client its reply
CALL_SERVERS = values(ServedBy)
# Where a call is: waiting for a worker, running, or ended
CALL_STATUSES = values(CallStatus)
# Calls not ended yet
CALL_ACTIVE_STATUSES = (CallStatus.QUEUED.value, CallStatus.RUNNING.value)
# Who runs a crawl job; workers run scrapes and maps only
JOB_SERVERS = (ServedBy.SELF_HOSTED.value, ServedBy.CLOUD_API.value)
# When the spending under a key's credit limit starts again
LIMIT_PERIODS = values(LimitPeriod)
# Longest address of a proxy, and longest username or password
PROXY_SERVER_MAX_LENGTH = 300
PROXY_LOGIN_MAX_LENGTH = 300
# Proxy states a worker row keeps; `applying` lives in the hub only
PROXY_STATES = tuple(s for s in values(ProxyState) if s != ProxyState.APPLYING.value)
# Longest worker_id a worker may send in hello
WORKER_NAME_MAX_LENGTH = 100
# Operations a call runs
CALL_OPERATIONS = values(Operation)
# What the response cache did for a call
CACHE_STATUSES = values(CacheStatus)
# Longest name of a setting
SETTING_NAME_MAX_LENGTH = 64
# Longest job id a Firecrawl reply carries
FIRECRAWL_JOB_ID_MAX_LENGTH = 100


# Credits or dollars, to a millionth
CREDIT_AMOUNT = Numeric(16, 6, asdecimal=False)


def _in_check(column: str, values: tuple[str, ...], name: str) -> CheckConstraint:
    return CheckConstraint(f"{column} IN ('" + "', '".join(values) + "')", name=name)


class Base(DeclarativeBase):
    """Parent of every table; Alembic reads its metadata."""


class User(Base):
    """A dashboard login."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    username: Mapped[str] = mapped_column(String(USERNAME_MAX_LENGTH), unique=True)
    # bcrypt hash, 60 characters
    password_hash: Mapped[str] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class AuthSession(Base):
    """A signed in browser; the cookie holds the token, this row its hash."""

    __tablename__ = "auth_sessions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # SHA-256 hex of the cookie token
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ApiKey(Base):
    """A key a client or a worker sends as Bearer or X-API-Key."""

    __tablename__ = "api_keys"
    __table_args__ = (_in_check("kind", API_KEY_KINDS, "ck_api_keys_kind"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(KEY_NAME_MAX_LENGTH))
    kind: Mapped[str] = mapped_column(String(16))
    # SHA-256 hex of the key
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    # Start of the key, so the dashboard can tell keys apart
    key_prefix: Mapped[str] = mapped_column(String(16))
    # Full key the dashboard shows; None for keys made before it was stored
    key: Mapped[str | None] = mapped_column(String(64), unique=True)
    enabled: Mapped[bool] = mapped_column(default=True, server_default=true())
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set: deleted; the row stays, without its secret, so calls keep the client's name
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def has_key(self) -> bool:
        return self.key is not None


class ProviderKey(Base):
    """A cloud provider's API key in its pool; stored as is, since the provider needs it."""

    __tablename__ = "provider_keys"
    __table_args__ = (
        UniqueConstraint(
            "provider", "api_key", name="uq_provider_keys_provider_api_key"
        ),
        _in_check("limit_period", LIMIT_PERIODS, "ck_provider_keys_limit_period"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(KEY_NAME_MAX_LENGTH))
    # Cloud provider the key belongs to, such as firecrawl_cloud
    provider: Mapped[str] = mapped_column(String(32))
    api_key: Mapped[str] = mapped_column(String(PROVIDER_KEY_MAX_LENGTH))
    enabled: Mapped[bool] = mapped_column(default=True, server_default=true())
    # Rate limited until this time; the pool skips the key before it
    sleep_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Out of credits until this time; the key gets 1 more try after it
    spent_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    calls: Mapped[int] = mapped_column(default=0, server_default="0")
    failures: Mapped[int] = mapped_column(default=0, server_default="0")
    last_error: Mapped[str | None] = mapped_column(Text)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # From the provider's credit check, in its credit unit; counted per account, not per key
    credits_remaining: Mapped[float | None] = mapped_column(CREDIT_AMOUNT)
    # Credits of the plan, without coupon or pay-as-you-go credits
    plan_credits: Mapped[float | None] = mapped_column(CREDIT_AMOUNT)
    # When the billing period ends and the plan credits reset
    billing_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Last credit check, and its error; the numbers stay from the last good one
    credits_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    credits_error: Mapped[str | None] = mapped_column(Text)
    # Most the key may spend per limit_period, in its credit unit; None: no limit
    credit_limit: Mapped[float | None] = mapped_column(CREDIT_AMOUNT)
    limit_period: Mapped[str] = mapped_column(
        String(16), default=LimitPeriod.MONTHLY, server_default="monthly"
    )
    # Spent since credits_used_since, as the server counted it
    credits_used: Mapped[float] = mapped_column(
        CREDIT_AMOUNT, default=0, server_default="0"
    )
    credits_used_since: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # Set: deleted; the row stays, without its secret, for the calls that used it
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Proxy(Base):
    """An outbound proxy workers scrape through; stored as is, since they log in with it."""

    __tablename__ = "proxies"
    __table_args__ = (UniqueConstraint("name", name="uq_proxies_name"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(KEY_NAME_MAX_LENGTH))
    # http://host:port, without the login
    server: Mapped[str] = mapped_column(String(PROXY_SERVER_MAX_LENGTH))
    username: Mapped[str] = mapped_column(
        String(PROXY_LOGIN_MAX_LENGTH), default="", server_default=""
    )
    password: Mapped[str] = mapped_column(
        String(PROXY_LOGIN_MAX_LENGTH), default="", server_default=""
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    @property
    def has_password(self) -> bool:
        return bool(self.password)


class Worker(Base):
    """A self-hosted worker: 1 row per worker key and worker_id from hello."""

    __tablename__ = "workers"
    __table_args__ = (
        UniqueConstraint("api_key_id", "name", name="uq_workers_api_key_id_name"),
        _in_check("proxy_state", PROXY_STATES, "ck_workers_proxy_state"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    api_key_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("api_keys.id"), index=True)
    # worker_id the worker sends in hello
    name: Mapped[str] = mapped_column(String(WORKER_NAME_MAX_LENGTH))
    # True while its websocket is open
    online: Mapped[bool] = mapped_column(default=False, server_default=false())
    # False: the server sends it no jobs
    enabled: Mapped[bool] = mapped_column(default=True, server_default=true())
    # Parallel jobs from the latest hello
    concurrency: Mapped[int] = mapped_column(default=0, server_default="0")
    # Providers from the latest hello, such as ["firecrawl", "crawl4ai"]
    providers: Mapped[list] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    # Proxy an admin assigned; None: no proxy
    proxy_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("proxies.id", ondelete="SET NULL"), index=True
    )
    # None: the server never set a proxy, or removed it; the worker keeps its own
    proxy_state: Mapped[str | None] = mapped_column(String(16))
    proxy_error: Mapped[str | None] = mapped_column(Text)
    # Goes up on every change, so a slow apply can't mark a newer change done
    proxy_revision: Mapped[int] = mapped_column(default=0, server_default="0")
    proxy: Mapped[Proxy | None] = relationship(lazy="joined")
    jobs_completed: Mapped[int] = mapped_column(default=0, server_default="0")
    # Jobs that failed, timed out, or lost the connection
    jobs_failed: Mapped[int] = mapped_column(default=0, server_default="0")
    # Jobs the worker answered with fetch_rejected or map_rejected
    jobs_rejected: Mapped[int] = mapped_column(default=0, server_default="0")
    last_error: Mapped[str | None] = mapped_column(Text)
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Call(Base):
    """1 request a client sent: who sent it, who served it, how it ended."""

    __tablename__ = "calls"
    __table_args__ = (
        _in_check("served_by", CALL_SERVERS, "ck_calls_served_by"),
        _in_check("operation", CALL_OPERATIONS, "ck_calls_operation"),
        _in_check("status", CALL_STATUSES, "ck_calls_status"),
        _in_check("stage", CALL_SERVERS, "ck_calls_stage"),
        _in_check("provider", PROVIDERS, "ck_calls_provider"),
        _in_check("cache_status", CACHE_STATUSES, "ck_calls_cache_status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    api_key_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("api_keys.id"), index=True)
    # scrape, search, map, or crawl
    operation: Mapped[str] = mapped_column(String(16), server_default="scrape")
    # The provider that served it, or the last one tried: firecrawl, crawl4ai,
    # or firecrawl_cloud
    provider: Mapped[str] = mapped_column(
        String(16), server_default="firecrawl", index=True
    )
    # url from the request body, or the query of a search
    url: Mapped[str | None] = mapped_column(String(CALL_URL_MAX_LENGTH))
    # Last pool key the call ran with
    provider_key_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("provider_keys.id", ondelete="SET NULL")
    )
    # Pool keys tried, including ones rate limited or out of credits
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    # Each pool key tried, in order: {"key_id", "name", "key_hint", "outcome"}
    key_attempts: Mapped[list] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    # hit, miss, or ignored; None for a crawl or with the cache off
    cache_status: Mapped[str | None] = mapped_column(String(16))
    # worker, self_hosted, cloud_api, or cache; None when none gave a reply
    served_by: Mapped[str | None] = mapped_column(String(16))
    # Worker name, self-hosted host name, or pool key id of who replied
    served_by_instance_id: Mapped[str | None] = mapped_column(String(200))
    # Last worker the call went to
    worker_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workers.id", ondelete="SET NULL")
    )
    # Errors of the workers tried
    worker_error: Mapped[str | None] = mapped_column(Text)
    # Each worker tried, in order: {"worker_id", "name", "outcome", "error",
    # "queued_ms", "run_ms", "worker_ms"}
    worker_attempts: Mapped[list] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    # Total wait in the worker queue
    queued_ms: Mapped[int] = mapped_column(default=0, server_default="0")
    # Tries after the first: workers, self-hosted, and pool keys
    retries: Mapped[int] = mapped_column(default=0, server_default="0")
    # Why the self-hosted Firecrawl failed, when the call fell back to the pool
    self_hosted_error: Mapped[str | None] = mapped_column(Text)
    # queued, running, completed, or failed
    status: Mapped[str] = mapped_column(String(16), index=True)
    # Where it runs now or ran last: worker, self_hosted, cloud_api, or cache
    stage: Mapped[str | None] = mapped_column(String(16))
    # When it last joined the worker queue; None outside the queue
    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Status the client got back; None until it ends
    status_code: Mapped[int | None]
    duration_ms: Mapped[int | None]
    error: Mapped[str | None] = mapped_column(Text)
    # When the request came in and when the reply went out
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Last write; a running call gets one at least every CALL_UPDATE_SECONDS
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class Crawl(Base):
    """A Firecrawl crawl a client started; its polls go to the Firecrawl that started it."""

    __tablename__ = "crawl_jobs"
    __table_args__ = (_in_check("served_by", JOB_SERVERS, "ck_crawl_jobs_served_by"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # Client key that started it; only that key can poll or cancel it
    api_key_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("api_keys.id"), index=True)
    # The job id Firecrawl gave the crawl
    firecrawl_job_id: Mapped[str] = mapped_column(String(FIRECRAWL_JOB_ID_MAX_LENGTH))
    served_by: Mapped[str] = mapped_column(String(16))
    # Pool key that started it; the Firecrawl API answers polls only for that key
    provider_key_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("provider_keys.id", ondelete="SET NULL")
    )
    # Last status a poll saw
    status: Mapped[str] = mapped_column(String(16), server_default="scraping")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class CallPayload(Base):
    """Request body and full response of 1 call; cleanup deletes it after retention."""

    __tablename__ = "call_payloads"

    call_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("calls.id", ondelete="CASCADE"),
        primary_key=True,
    )
    request: Mapped[dict] = mapped_column(JSONB)
    # Body the client got: parsed JSON, or a JSON string when the body is not JSON
    response: Mapped[dict | list | str | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class CachedResponse(Base):
    """The data of a successful scrape, map, or search, reused until the cache TTL."""

    __tablename__ = "response_cache"
    __table_args__ = (
        UniqueConstraint(
            "cache_key", "provider", name="uq_response_cache_cache_key_provider"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # SHA-256 hex of the operation and the fields that change the result
    cache_key: Mapped[str] = mapped_column(String(64))
    # Provider that ran it
    provider: Mapped[str] = mapped_column(String(16))
    operation: Mapped[str] = mapped_column(String(16))
    # url from the request body, or the query of a search
    url: Mapped[str] = mapped_column(String(CALL_URL_MAX_LENGTH))
    data: Mapped[dict] = mapped_column(JSONB)
    # Its age against the TTL decides whether it is fresh
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class Setting(Base):
    """A value an admin set on the Settings page; it wins over its env default."""

    __tablename__ = "settings"
    __table_args__ = (UniqueConstraint("name", name="uq_settings_name"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(SETTING_NAME_MAX_LENGTH))
    value: Mapped[dict | list | str | int] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
