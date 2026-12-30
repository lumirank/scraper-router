"""Runs control requests from the server and puts each `<type>_result` on the outbox."""

import asyncio
import logging
import os
import shutil
import time
from collections.abc import Callable
from importlib import metadata
from pathlib import Path
from typing import Any

import httpx

from worker_shell import containers, envfile, health, protocol
from worker_shell.config import ENV_EXAMPLE_FILE, ENV_FILE
from worker_shell.envfile import SettingError
from worker_shell.protocol import ControlRequest, ProtocolError
from worker_shell.providers import ProviderClient
from worker_shell.queue_service import QueueService
from worker_shell.service import CommandError
from worker_shell.status import StatusFile

log = logging.getLogger(__name__)

API_CHECK_TIMEOUT_SECONDS = 3.0
API_POLL_SECONDS = 2.0
NO_RESTART = "worker not run by systemd or the worker container; restart it by hand"


class ControlFailed(Exception):
    def __init__(self, reason: str, error: str, **data: Any) -> None:
        super().__init__(error)
        self.reason = reason
        self.error = error
        self.data = data


class ControlHandler:
    """1 task per request; docker_up, docker_down, and docker_restart run 1 at a time."""

    def __init__(
        self,
        outbox,
        queue: QueueService,
        worker_id: str,
        clients: dict[str, ProviderClient],
        status: StatusFile | None = None,
        restarter: Callable[[], None] | None = None,
        env_file: Path = ENV_FILE,
        env_example_file: Path = ENV_EXAMPLE_FILE,
    ) -> None:
        self._outbox = outbox
        self._queue = queue
        self._worker_id = worker_id
        self._clients = clients
        self._status = status
        # Set only when systemd or the container restart policy starts the worker again after exit.
        self._restarter = restarter
        self._env_file = env_file
        self._env_example_file = env_example_file
        # Settings as the worker loaded them; a later `.env` edit needs a restart.
        self._loaded_env = self._effective_env()
        self._started_at = time.time()
        self._docker_lock = asyncio.Lock()
        self._busy_with: str | None = None
        self._tasks: set[asyncio.Task[None]] = set()

    def dispatch(self, msg: dict[str, Any]) -> None:
        started = time.monotonic()
        try:
            request = protocol.parse_control(msg)
        except ProtocolError as exc:
            failed = ControlFailed(protocol.REASON_INVALID, str(exc))
            self._reply(msg["type"], protocol.request_id_of(msg), started, failed)
            return
        log.info("control %s (%s)", request.type, request.request_id)
        task = asyncio.create_task(self._run(request, started), name=f"control-{request.type}")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _run(self, request: ControlRequest, started: float) -> None:
        handlers = {
            protocol.WORKER_STATUS: self._worker_status,
            protocol.DOCKER_STATUS: self._docker_status,
            protocol.DOCKER_UP: self._docker_up,
            protocol.DOCKER_DOWN: self._docker_down,
            protocol.DOCKER_RESTART: self._docker_restart,
            protocol.DOCKER_LOGS: self._docker_logs,
            protocol.CONFIG_GET: self._config_get,
            protocol.CONFIG_SET: self._config_set,
            protocol.WORKER_RESTART: self._worker_restart,
        }
        try:
            result: dict[str, Any] | ControlFailed = await handlers[request.type](request)
        except asyncio.CancelledError:
            raise
        except ControlFailed as exc:
            result = exc
        except CommandError as exc:
            result = ControlFailed(protocol.REASON_FAILED, str(exc), **await self._docker_data())
        except Exception as exc:
            log.exception("control %s failed", request.type)
            result = ControlFailed(protocol.REASON_FAILED, f"unexpected error: {exc}")
        self._reply(request.type, request.request_id, started, result)
        if isinstance(result, dict) and result.get("restarting") and self._restarter:
            log.info("restarting after %s (%s)", request.type, request.request_id)
            self._restarter()

    def _reply(
        self,
        request: str,
        request_id: str | None,
        started: float,
        result: dict[str, Any] | ControlFailed,
    ) -> None:
        duration_ms = int((time.monotonic() - started) * 1000)
        if isinstance(result, ControlFailed):
            log.warning("control %s (%s) failed: %s", request, request_id, result.error)
            message = protocol.control_result(
                request,
                request_id,
                success=False,
                duration_ms=duration_ms,
                reason=result.reason,
                error=result.error,
                **result.data,
            )
        else:
            message = protocol.control_result(
                request, request_id, success=True, duration_ms=duration_ms, **result
            )
        self._outbox.put(message)

    def _effective_env(self) -> dict[str, str]:
        return envfile.read_effective(self._env_file, self._env_example_file)

    def _proxy_env(self) -> dict[str, str]:
        """Proxy settings; only the containers read them, so `docker_up` applies them."""
        current = self._effective_env()
        return {key: current[key] for key in envfile.PROXY_KEYS if key in current}

    async def _worker_status(self, request: ControlRequest) -> dict[str, Any]:
        get = self._stat
        current = self._effective_env()
        config = health.config_info(current, self._loaded_env)
        system, engine, service_state, stack = await asyncio.gather(
            asyncio.to_thread(health.system_info),
            asyncio.to_thread(health.docker_info),
            asyncio.to_thread(health.service_info),
            asyncio.to_thread(containers.stack_state),
        )
        providers = await self._providers_data()
        for name, state in providers.items():
            state["tag"] = config["tags"].get(name, "")
            state["scrape_test"] = None

        extra = [
            health.Check(
                "queue",
                self._queue.queued < self._queue.capacity,
                f"{self._queue.queued} queued of {self._queue.capacity}, "
                f"{self._queue.running} running",
            )
        ]
        if request.scrape_test:
            details, passed = [], True
            for name, client in self._clients.items():
                test = await self._scrape_test(client, request.scrape_url)
                providers[name]["scrape_test"] = test
                passed = passed and test["success"]
                details.append(f"{name}: " + ("ok" if test["success"] else str(test["error"])))
            detail = f"{request.scrape_url}: " + "; ".join(details)
            extra.append(health.Check("scrape_test", passed, detail))
        checks = health.build_checks(
            config=config,
            system=system,
            docker=engine,
            stack=stack,
            api_up={name: state["api_up"] for name, state in providers.items()},
            extra=extra,
        )
        return {
            "healthy": all(c.ok for c in checks),
            "checks": health.checks_to_list(checks),
            "worker": {
                "worker_id": self._worker_id,
                "worker_version": package_version(),
                "protocol_version": protocol.PROTOCOL_VERSION,
                "pid": os.getpid(),
                "started_at": self._started_at,
                "uptime_seconds": int(time.time() - self._started_at),
            },
            "connection": {
                "server": current.get("SERVER_WS_URL", ""),
                "state": get("state"),
                "since": get("since"),
                "last_error": get("last_error"),
            },
            "service": service_state,
            "queue": {
                "capacity": self._queue.capacity,
                "concurrency": self._queue.concurrency,
                "queued": self._queue.queued,
                "running": self._queue.running,
                "outbox": len(self._outbox),
            },
            "jobs": {
                "ok": get("jobs_ok", 0),
                "failed": get("jobs_failed", 0),
                "last_job_at": get("last_job_at"),
                "last_job_error": get("last_job_error"),
            },
            "config": config,
            "system": system,
            "docker_engine": engine,
            "docker": stack.to_dict(),
            "docker_busy": self._busy_with,
            "providers": providers,
        }

    def _stat(self, field: str, default: Any = None) -> Any:
        return self._status.get(field, default) if self._status else default

    async def _docker_status(self, request: ControlRequest) -> dict[str, Any]:
        return await self._docker_data()

    async def _docker_up(self, request: ControlRequest) -> dict[str, Any]:
        async with self._exclusive(request.type):
            proxy = self._proxy_env()
            await asyncio.to_thread(containers.up, pull=request.pull, capture=True)
            self._loaded_env.update(proxy)
            await self._wait_for_api(request)
        return await self._docker_data()

    async def _docker_down(self, request: ControlRequest) -> dict[str, Any]:
        async with self._exclusive(request.type):
            await asyncio.to_thread(containers.down, capture=True)
        return await self._docker_data()

    async def _docker_restart(self, request: ControlRequest) -> dict[str, Any]:
        async with self._exclusive(request.type):
            proxy = self._proxy_env()
            await asyncio.to_thread(containers.restart, capture=True)
            self._loaded_env.update(proxy)
            await self._wait_for_api(request)
        return await self._docker_data()

    async def _docker_logs(self, request: ControlRequest) -> dict[str, Any]:
        names = await asyncio.to_thread(containers.services)
        if request.service not in names:
            raise ControlFailed(
                protocol.REASON_INVALID,
                f"unknown service {request.service!r}; one of: {', '.join(names)}",
            )
        text = await asyncio.to_thread(containers.logs, request.service, request.tail)
        return {"service": request.service, "tail": request.tail, "logs": text}

    async def _config_get(self, request: ControlRequest) -> dict[str, Any]:
        current = self._effective_env()
        return {
            "settings": health.masked(current),
            "pending_restart": health.config_info(current, self._loaded_env)["pending_restart"],
            "aliases": {name: key for name, (key, _) in envfile.ALIASES.items()},
        }

    async def _config_set(self, request: ControlRequest) -> dict[str, Any]:
        known = set(envfile.read_env(self._env_example_file)) | set(
            envfile.read_env(self._env_file)
        )
        updates: dict[str, str] = {}
        try:
            for key, value in request.settings.items():
                updates.update(envfile.resolve(key, value, known))
        except SettingError as exc:
            raise ControlFailed(protocol.REASON_INVALID, str(exc)) from exc
        if not self._env_file.exists():
            shutil.copyfile(self._env_example_file, self._env_file)
        envfile.write_env(self._env_file, updates)
        log.info("config_set wrote %s", ", ".join(sorted(updates)))
        overridden = envfile.env_overrides(updates)
        if overridden:
            log.warning("config_set: env vars override %s", ", ".join(overridden))

        current = self._effective_env()
        result: dict[str, Any] = {
            "updated": health.masked(updates),
            "pending_restart": health.config_info(current, self._loaded_env)["pending_restart"],
            "restarting": False,
            "restart_error": None,
        }
        if request.restart:
            if self._restarter:
                result["restarting"] = True
            else:
                result["restart_error"] = NO_RESTART
        return result

    async def _worker_restart(self, request: ControlRequest) -> dict[str, Any]:
        if not self._restarter:
            raise ControlFailed(protocol.REASON_FAILED, NO_RESTART)
        return {"restarting": True}

    async def _scrape_test(self, client: ProviderClient, url: str) -> dict[str, Any]:
        started = time.monotonic()
        options = {"formats": ["markdown"]} if client.name == "firecrawl" else {}
        outcome = await client.scrape(url, options)
        return {
            "url": url,
            "success": outcome.success,
            "status_code": outcome.status_code,
            "error": outcome.error,
            "duration_ms": int((time.monotonic() - started) * 1000),
        }

    def _exclusive(self, action: str) -> "_DockerSlot":
        if self._docker_lock.locked():
            raise ControlFailed(protocol.REASON_BUSY, f"{self._busy_with} is running")
        return _DockerSlot(self, action)

    async def _wait_for_api(self, request: ControlRequest) -> None:
        if not request.wait:
            return
        deadline = time.monotonic() + request.timeout_seconds
        while True:
            down = [n for n, c in self._clients.items() if not await api_up(c.health_url)]
            if not down:
                return
            if time.monotonic() >= deadline:
                raise ControlFailed(
                    protocol.REASON_TIMEOUT,
                    f"{', '.join(down)} API did not answer in {request.timeout_seconds:g}s",
                    **await self._docker_data(),
                )
            await asyncio.sleep(API_POLL_SECONDS)

    async def _docker_data(self) -> dict[str, Any]:
        stack = await asyncio.to_thread(containers.stack_state)
        return {"docker": stack.to_dict(), "providers": await self._providers_data()}

    async def _providers_data(self) -> dict[str, dict[str, Any]]:
        """API state of each enabled provider, keyed by provider name."""
        data: dict[str, dict[str, Any]] = {}
        for name, client in self._clients.items():
            started = time.monotonic()
            up = await api_up(client.health_url)
            latency = int((time.monotonic() - started) * 1000) if up else None
            data[name] = {"url": client.base_url, "api_up": up, "latency_ms": latency}
        return data


class _DockerSlot:
    """Holds the docker lock and records which action holds it."""

    def __init__(self, handler: ControlHandler, action: str) -> None:
        self._handler = handler
        self._action = action

    async def __aenter__(self) -> None:
        await self._handler._docker_lock.acquire()
        self._handler._busy_with = self._action

    async def __aexit__(self, *exc: object) -> None:
        self._handler._busy_with = None
        self._handler._docker_lock.release()


async def api_up(url: str) -> bool:
    """True when `url` gives any HTTP answer within API_CHECK_TIMEOUT_SECONDS."""
    try:
        async with httpx.AsyncClient(timeout=API_CHECK_TIMEOUT_SECONDS) as client:
            await client.get(url)
    except httpx.HTTPError:
        return False
    return True


def package_version() -> str:
    try:
        return metadata.version("worker-shell")
    except metadata.PackageNotFoundError:
        return "unknown"
