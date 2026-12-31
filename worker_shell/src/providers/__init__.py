"""Scraper providers the worker runs: Firecrawl and Crawl4AI."""

from dataclasses import dataclass

from worker_shell.providers.base import ScrapeOutcome
from worker_shell.providers.crawl4ai import Crawl4aiClient
from worker_shell.providers.firecrawl import FirecrawlClient

ProviderClient = FirecrawlClient | Crawl4aiClient

DEFAULT_PROVIDERS = "firecrawl"


@dataclass(frozen=True)
class ProviderSpec:
    name: str
    # Compose profile and the service that serves the provider API.
    service: str
    url_key: str
    default_url: str
    tag_key: str
    # Job types from docs/websocket_protocol.md the provider runs.
    job_types: frozenset[str]
    # `.env` keys the provider needs a value for.
    required_keys: tuple[str, ...] = ()
    # True: a job can bring its own proxy.
    job_proxy: bool = False


FIRECRAWL = ProviderSpec(
    name="firecrawl",
    service="api",
    url_key="FIRECRAWL_URL",
    default_url="http://localhost:3002",
    tag_key="FIRECRAWL_TAG",
    job_types=frozenset({"fetch", "map"}),
)
CRAWL4AI = ProviderSpec(
    name="crawl4ai",
    service="crawl4ai",
    url_key="CRAWL4AI_URL",
    default_url="http://localhost:11235",
    tag_key="CRAWL4AI_TAG",
    job_types=frozenset({"fetch", "map"}),
    required_keys=("CRAWL4AI_API_TOKEN",),
    job_proxy=True,
)
PROVIDERS: dict[str, ProviderSpec] = {p.name: p for p in (FIRECRAWL, CRAWL4AI)}


def parse_providers(value: str) -> list[str]:
    """Comma list to provider names, in order, repeats dropped; raises ValueError."""
    names: list[str] = []
    for raw in value.split(","):
        name = raw.strip().lower()
        if not name or name in names:
            continue
        if name not in PROVIDERS:
            raise ValueError(f"unknown provider {name!r}; use: {', '.join(PROVIDERS)}")
        names.append(name)
    if not names:
        raise ValueError(f"no provider set; use: {', '.join(PROVIDERS)}")
    return names


def enabled(env: dict[str, str]) -> list[str]:
    """Providers in `PROVIDERS` of `env`; unknown names are skipped."""
    raw = env.get("PROVIDERS") or DEFAULT_PROVIDERS
    names = [n.strip().lower() for n in raw.split(",")]
    return [n for n in PROVIDERS if n in names] or [DEFAULT_PROVIDERS]


def api_url(spec: ProviderSpec, env: dict[str, str]) -> str:
    return env.get(spec.url_key) or spec.default_url


def health_url(spec: ProviderSpec, env: dict[str, str]) -> str:
    """URL that answers while the provider API is up."""
    base = api_url(spec, env)
    return base.rstrip("/") + "/health" if spec is CRAWL4AI else base


__all__ = [
    "CRAWL4AI",
    "DEFAULT_PROVIDERS",
    "FIRECRAWL",
    "PROVIDERS",
    "Crawl4aiClient",
    "FirecrawlClient",
    "ProviderClient",
    "ProviderSpec",
    "ScrapeOutcome",
    "api_url",
    "enabled",
    "health_url",
    "parse_providers",
]
