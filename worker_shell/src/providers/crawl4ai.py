"""Client for the local Crawl4AI container, image `unclecode/crawl4ai`.

Scrape uses its HTTP API; map, and a scrape with its own proxy, run a script in the container."""

import asyncio
import json
import math
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx

from worker_shell.providers.base import ScrapeOutcome, transport_error
from worker_shell.proxies import JobProxy, ProxyError, dial_url

ERROR_MAX_LENGTH = 2000
MAP_SCRIPT = Path(__file__).with_name("crawl4ai_map_script.py")
SCRAPE_SCRIPT = Path(__file__).with_name("crawl4ai_scrape_script.py")
# Extra seconds `docker compose exec` gets to start and to stop a scan
EXEC_MARGIN_SECONDS = 10
# Exit codes of `timeout`: time ran out, or it killed the scan
TIMEOUT_EXIT_CODES = (124, 137)
# Status a proxy sends for a missing or wrong login
PROXY_LOGIN_REFUSED = 407
# Chromium's error when the proxy opens no connection to the page
PROXY_REFUSED_ERROR = "ERR_TUNNEL_CONNECTION_FAILED"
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
        exec_cmd: Sequence[str] = (),
        exec_cwd: Path | None = None,
    ) -> None:
        headers = {"Authorization": f"Bearer {api_token}"} if api_token else {}
        self.base_url = base_url
        # `/health` needs no token.
        self.health_url = base_url.rstrip("/") + "/health"
        self._crawl_path = crawl_path
        self._timeout_seconds = timeout_seconds
        # Runs a command in the Crawl4AI container, stdin attached.
        self._exec_cmd = tuple(exec_cmd)
        self._exec_cwd = exec_cwd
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

    async def run_with_proxy(
        self, job_type: str, url: str, options: dict[str, Any], proxy: JobProxy
    ) -> ScrapeOutcome:
        """`run` through the job's proxy; the outcome's error hides the login."""
        try:
            proxy_url = await dial_url(proxy)
        except ProxyError as exc:
            return failure(str(exc))
        if job_type == "map":
            outcome = await self.map(url, options, proxy_url)
        else:
            outcome = await self._scrape_script(url, options, proxy_url)
        return replace(outcome, error=outcome.error and proxy.hide(outcome.error))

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
        return crawl_outcome(resp.status_code, payload)

    async def _scrape_script(
        self, url: str, options: dict[str, Any], proxy_url: str
    ) -> ScrapeOutcome:
        """The /crawl body run by a script with its own browser and proxy."""
        job = {**options, "url": url}
        reply = await self._exec("scrape", SCRAPE_SCRIPT, job, self._timeout_seconds, proxy_url)
        if isinstance(reply, ScrapeOutcome):
            return reply
        outcome = crawl_outcome(reply["status_code"], reply["body"])
        if outcome.success and outcome.data.get("status_code") == PROXY_LOGIN_REFUSED:
            return failure("the proxy refused the login (HTTP 407)")
        if PROXY_REFUSED_ERROR in (outcome.error or ""):
            return failure("the proxy refused the connection; check its address and login")
        return outcome

    async def map(
        self, url: str, options: dict[str, Any], proxy_url: str | None = None
    ) -> ScrapeOutcome:
        """DomainMapper scan of the URL's domain; `data` is `{"links": [...]}`."""
        seconds = min(options.get("timeout_seconds") or math.inf, self._timeout_seconds)
        job = {**options, "url": url, "timeout_seconds": seconds}
        reply = await self._exec("map", MAP_SCRIPT, job, seconds, proxy_url)
        if isinstance(reply, ScrapeOutcome):
            return reply
        if not reply.get("links"):
            return failure("map found no URLs")
        return ScrapeOutcome(True, None, {"links": reply["links"]}, None)

    async def _exec(
        self, name: str, script: Path, job: dict[str, Any], seconds: float, proxy_url: str | None
    ) -> dict[str, Any] | ScrapeOutcome:
        """The JSON reply of a script run in the container, or the failure."""
        source = proxy_env_line(proxy_url) + script.read_bytes()
        # `timeout` stops the script inside the container, even when this side is gone.
        cmd = [*self._exec_cmd, "timeout", "-k", "5", str(seconds), "python", "-"]
        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                json.dumps(job),
                cwd=self._exec_cwd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:
            return transport_error(exc)
        try:
            async with asyncio.timeout(seconds + EXEC_MARGIN_SECONDS):
                stdout, stderr = await process.communicate(source)
        except TimeoutError:
            return failure(f"{name} timed out after {seconds:g}s")
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()

        if process.returncode in TIMEOUT_EXIT_CODES:
            return failure(f"{name} timed out after {seconds:g}s")
        if process.returncode != 0:
            detail = stderr.decode(errors="replace").strip()[-ERROR_MAX_LENGTH:]
            return failure(detail or f"{name} exited with {process.returncode}")
        try:
            reply = json.loads(stdout)
        except ValueError:
            return failure(f"{name} returned no JSON")
        if reply.get("error"):
            return failure(reply["error"])
        return reply


def proxy_env_line(proxy_url: str | None) -> bytes:
    """Python that sets the proxy ahead of a script; stdin keeps the login out of argv."""
    if proxy_url is None:
        return b""
    env = {"CRAWL4AI_UPSTREAM_PROXY": proxy_url, "NO_PROXY": "", "no_proxy": ""}
    return f"import os; os.environ.update({env!r})\n".encode()


def crawl_outcome(status_code: int, payload: Any) -> ScrapeOutcome:
    """The outcome of a /crawl reply for 1 URL."""
    if not isinstance(payload, dict):
        return ScrapeOutcome(False, status_code, None, "reply is not a JSON object")
    if not 200 <= status_code < 300:
        # Crawl4AI refusals carry `detail`, a string or a list of issues.
        error = payload.get("detail") or payload.get("error") or f"HTTP {status_code}"
        return ScrapeOutcome(False, status_code, None, str(error)[:ERROR_MAX_LENGTH])
    results = payload.get("results")
    if payload.get("success") is not True or not isinstance(results, list) or not results:
        return ScrapeOutcome(False, status_code, None, "Crawl4AI returned no result")
    result = results[0]
    if not isinstance(result, dict) or result.get("success") is not True:
        error = result.get("error_message") if isinstance(result, dict) else None
        error = str(error or "crawl failed")[:ERROR_MAX_LENGTH]
        return ScrapeOutcome(False, status_code, None, error)
    return ScrapeOutcome(True, status_code, trim_result(result), None)


def failure(error: str) -> ScrapeOutcome:
    return ScrapeOutcome(False, None, None, error[:ERROR_MAX_LENGTH])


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
