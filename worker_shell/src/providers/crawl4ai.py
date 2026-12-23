"""HTTP client for the local Crawl4AI server, image `unclecode/crawl4ai`."""

from typing import Any

import httpx

from worker_shell.providers.base import ScrapeOutcome, transport_error

ERROR_MAX_LENGTH = 2000
# Result fields the server reads, sent unchanged
RESULT_FIELDS = (
    "url",
    "redirected_url",
    "success",
    "status_code",
    "html",
    "cleaned_html",
    "screenshot",
    "metadata",
    "response_headers",
)


class Crawl4aiClient:
    name = "crawl4ai"

    def __init__(
        self,
        base_url: str,
        timeout_seconds: float,
        api_token: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
        crawl_path: str = "/crawl",
    ) -> None:
        headers = {"Authorization": f"Bearer {api_token}"} if api_token else {}
        self.base_url = base_url
        # `/health` needs no token.
        self.health_url = base_url.rstrip("/") + "/health"
        self._crawl_path = crawl_path
        self._http = httpx.AsyncClient(
            base_url=base_url, headers=headers, timeout=timeout_seconds, transport=transport
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def run(self, job_type: str, url: str, options: dict[str, Any]) -> ScrapeOutcome:
        """Crawl4AI runs `fetch` only."""
        return await self.scrape(url, options)

    async def scrape(self, url: str, options: dict[str, Any]) -> ScrapeOutcome:
        """POST /crawl for 1 URL; `data` is the first entry of `results`, trimmed."""
        # `options` passes through as the /crawl body; `urls` always holds `url` alone.
        body = {**options, "urls": [url]}
        try:
            resp = await self._http.post(self._crawl_path, json=body)
        except httpx.HTTPError as exc:
            return transport_error(exc)

        try:
            payload = resp.json()
        except ValueError:
            return ScrapeOutcome(False, resp.status_code, None, resp.text[:ERROR_MAX_LENGTH])
        if not isinstance(payload, dict):
            return ScrapeOutcome(False, resp.status_code, None, "reply is not a JSON object")
        if not resp.is_success:
            # Crawl4AI refusals carry `detail`, a string or a list of issues.
            error = payload.get("detail") or payload.get("error") or f"HTTP {resp.status_code}"
            return ScrapeOutcome(False, resp.status_code, None, str(error)[:ERROR_MAX_LENGTH])

        results = payload.get("results")
        if payload.get("success") is not True or not isinstance(results, list) or not results:
            return ScrapeOutcome(False, resp.status_code, None, "Crawl4AI returned no result")
        result = results[0]
        if not isinstance(result, dict) or result.get("success") is not True:
            error = result.get("error_message") if isinstance(result, dict) else None
            return ScrapeOutcome(
                False, resp.status_code, None, str(error or "crawl failed")[:ERROR_MAX_LENGTH]
            )
        return ScrapeOutcome(True, resp.status_code, trim_result(result), None)


def trim_result(result: dict[str, Any]) -> dict[str, Any]:
    """The fields the server reads; `media` alone can take 30 MB on a long page."""
    trimmed = {name: result[name] for name in RESULT_FIELDS if name in result}
    markdown = result.get("markdown")
    if isinstance(markdown, dict):
        markdown = {"raw_markdown": markdown.get("raw_markdown")}
    trimmed["markdown"] = markdown
    links = result.get("links")
    if isinstance(links, dict):
        links = {
            group: [{"href": link.get("href")} for link in found if isinstance(link, dict)]
            for group, found in links.items()
            if isinstance(found, list)
        }
    trimmed["links"] = links
    return trimmed
