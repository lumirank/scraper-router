"""HTTP client for the local self-hosted Firecrawl API."""

from collections.abc import Callable
from typing import Any

import httpx

from worker_shell.providers.base import ScrapeOutcome, transport_error

Extract = Callable[[dict[str, Any]], Any]


class FirecrawlClient:
    name = "firecrawl"

    def __init__(
        self,
        base_url: str,
        scrape_path: str,
        timeout_seconds: float,
        api_key: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
        map_path: str = "/v2/map",
    ) -> None:
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self.base_url = base_url
        # Any HTTP answer from the API root counts as up.
        self.health_url = base_url
        self._scrape_path = scrape_path
        self._map_path = map_path
        self._http = httpx.AsyncClient(
            base_url=base_url, headers=headers, timeout=timeout_seconds, transport=transport
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def run(self, job_type: str, url: str, options: dict[str, Any]) -> ScrapeOutcome:
        """`fetch` runs scrape, `map` runs map."""
        if job_type == "map":
            return await self.map(url, options)
        return await self.scrape(url, options)

    async def scrape(self, url: str, options: dict[str, Any]) -> ScrapeOutcome:
        """Firecrawl scrape; `data` is the response `data` field."""
        return await self._post(self._scrape_path, url, options, lambda p: p.get("data"))

    async def map(self, url: str, options: dict[str, Any]) -> ScrapeOutcome:
        """Firecrawl map; `data` is `{"links": [...]}` from the response."""
        return await self._post(
            self._map_path, url, options, lambda p: {"links": p.get("links", [])}
        )

    async def _post(
        self, path: str, url: str, options: dict[str, Any], extract: Extract
    ) -> ScrapeOutcome:
        # `options` passes through as the Firecrawl request body; `url` always wins.
        body = {**options, "url": url}
        try:
            resp = await self._http.post(path, json=body)
        except httpx.HTTPError as exc:
            return transport_error(exc)

        try:
            payload = resp.json()
        except ValueError:
            return ScrapeOutcome(False, resp.status_code, None, resp.text[:2000])

        ok = resp.is_success and isinstance(payload, dict) and payload.get("success") is True
        if ok:
            return ScrapeOutcome(True, resp.status_code, extract(payload), None)
        error = payload.get("error") if isinstance(payload, dict) else None
        return ScrapeOutcome(
            False, resp.status_code, None, str(error or f"HTTP {resp.status_code}")
        )
