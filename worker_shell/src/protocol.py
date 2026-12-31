"""Websocket protocol v7 messages. Spec: docs/websocket_protocol.md."""

import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from worker_shell.proxies import JobProxy

PROTOCOL_VERSION = 7

# Server to worker; both run in the job queue.
FETCH = "fetch"
MAP = "map"
JOB_TYPES = frozenset({FETCH, MAP})

# Worker to server
HELLO = "hello"
FETCH_REJECTED = "fetch_rejected"
FETCH_RESULT = "fetch_result"
MAP_REJECTED = "map_rejected"
MAP_RESULT = "map_result"
UNSUPPORTED = "unsupported"

# Control requests, server to worker; each gets a `<type>_result` reply.
WORKER_STATUS = "worker_status"
DOCKER_STATUS = "docker_status"
DOCKER_UP = "docker_up"
DOCKER_DOWN = "docker_down"
DOCKER_RESTART = "docker_restart"
DOCKER_LOGS = "docker_logs"
CONFIG_GET = "config_get"
CONFIG_SET = "config_set"
WORKER_RESTART = "worker_restart"
CONTROL_REQUESTS = frozenset(
    {
        WORKER_STATUS,
        DOCKER_STATUS,
        DOCKER_UP,
        DOCKER_DOWN,
        DOCKER_RESTART,
        DOCKER_LOGS,
        CONFIG_GET,
        CONFIG_SET,
        WORKER_RESTART,
    }
)

# Control result `reason` values
REASON_INVALID = "invalid"
REASON_BUSY = "busy"
REASON_FAILED = "failed"
REASON_TIMEOUT = "timeout"

WAIT_TIMEOUT_DEFAULT = 120.0
WAIT_TIMEOUT_MAX = 900.0
LOGS_TAIL_DEFAULT = 100
LOGS_TAIL_MAX = 2000
SCRAPE_TEST_URL = "https://example.com"


class ProtocolError(ValueError):
    """Raised on a malformed or unsupported message."""


@dataclass(frozen=True)
class Job:
    """1 queued job; `type` is `fetch` (scrape) or `map`; `provider` runs it."""

    job_id: str
    url: str
    options: dict[str, Any] = field(default_factory=dict)
    type: str = FETCH
    provider: str = "firecrawl"
    # JPEG quality for the screenshot; None keeps the provider's PNG.
    screenshot_quality: int | None = None
    # Proxy of this job alone; None uses the provider's own.
    proxy: JobProxy | None = None


@dataclass(frozen=True)
class ControlRequest:
    type: str
    request_id: str
    pull: bool = False
    wait: bool = True
    timeout_seconds: float = WAIT_TIMEOUT_DEFAULT
    service: str = "api"
    tail: int = LOGS_TAIL_DEFAULT
    settings: dict[str, str] = field(default_factory=dict)
    restart: bool = False
    scrape_test: bool = False
    scrape_url: str = SCRAPE_TEST_URL


def decode(raw: str | bytes) -> dict[str, Any]:
    try:
        msg = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ProtocolError(f"invalid json: {exc}") from exc
    if not isinstance(msg, dict) or not isinstance(msg.get("type"), str):
        raise ProtocolError("message must be an object with a string 'type'")
    return msg


def parse_job(msg: dict[str, Any]) -> Job:
    """Parses a `fetch` or `map` message."""
    if msg.get("type") not in JOB_TYPES:
        raise ProtocolError(f"not a job: {msg.get('type')!r}")
    if msg.get("version") != PROTOCOL_VERSION:
        raise ProtocolError(f"unsupported version: {msg.get('version')!r}")
    job_id = msg.get("job_id")
    url = msg.get("url")
    options = msg.get("options")
    if options is None:
        options = {}
    if not isinstance(job_id, str) or not job_id:
        raise ProtocolError("'job_id' must be a non-empty string")
    if not isinstance(url, str) or not url:
        raise ProtocolError("'url' must be a non-empty string")
    if not isinstance(options, dict):
        raise ProtocolError("'options' must be an object")
    provider = msg.get("provider")
    if not isinstance(provider, str) or not provider:
        raise ProtocolError("'provider' must be a non-empty string")
    quality = msg.get("screenshot_quality")
    # `type` check: True is an int too.
    if quality is not None and (type(quality) is not int or not 1 <= quality <= 100):
        raise ProtocolError("'screenshot_quality' must be an integer from 1 to 100")
    return Job(
        job_id=job_id,
        url=url,
        options=options,
        type=msg["type"],
        provider=provider,
        screenshot_quality=quality,
        proxy=_proxy(msg.get("proxy")),
    )


def _proxy(raw: Any) -> JobProxy | None:
    """A job's `proxy` object; error texts leave its URL out, since it holds a login."""
    if raw is None:
        return None
    if not isinstance(raw, dict) or not isinstance(raw.get("url"), str):
        raise ProtocolError("'proxy' must be an object with a string 'url'")
    allow_private = _get(raw, "allow_private", bool, False)
    try:
        parts = urlsplit(raw["url"])
        usable = parts.scheme == "http" and parts.hostname and parts.port
    except ValueError:
        usable = False
    if not usable:
        raise ProtocolError("'proxy.url' must be http://user:pass@host:port")
    return JobProxy(raw["url"], allow_private)


def request_id_of(msg: dict[str, Any]) -> str | None:
    value = msg.get("request_id")
    return value if isinstance(value, str) and value else None


def parse_control(msg: dict[str, Any]) -> ControlRequest:
    """Checks a control request; fields that do not apply to its type are ignored."""
    msg_type = msg.get("type")
    if msg_type not in CONTROL_REQUESTS:
        raise ProtocolError(f"not a control request: {msg_type!r}")
    if msg.get("version") != PROTOCOL_VERSION:
        raise ProtocolError(f"unsupported version: {msg.get('version')!r}")
    request_id = request_id_of(msg)
    if request_id is None:
        raise ProtocolError("'request_id' must be a non-empty string")

    pull = _get(msg, "pull", bool, False)
    wait = _get(msg, "wait", bool, True)
    timeout = _get(msg, "timeout_seconds", (int, float), WAIT_TIMEOUT_DEFAULT)
    if not 0 < timeout <= WAIT_TIMEOUT_MAX:
        raise ProtocolError(f"'timeout_seconds' must be in (0, {WAIT_TIMEOUT_MAX:g}]")
    service = _get(msg, "service", str, "api")
    if not service:
        raise ProtocolError("'service' must be a non-empty string")
    tail = _get(msg, "tail", int, LOGS_TAIL_DEFAULT)
    if not 1 <= tail <= LOGS_TAIL_MAX:
        raise ProtocolError(f"'tail' must be in [1, {LOGS_TAIL_MAX}]")
    settings = _settings(msg) if msg_type == CONFIG_SET else {}
    restart = _get(msg, "restart", bool, False)
    scrape_test = _get(msg, "scrape_test", bool, False)
    scrape_url = _get(msg, "scrape_url", str, SCRAPE_TEST_URL)
    if not scrape_url.startswith(("http://", "https://")):
        raise ProtocolError("'scrape_url' must start with http:// or https://")
    return ControlRequest(
        type=msg_type,
        request_id=request_id,
        pull=pull,
        wait=wait,
        timeout_seconds=float(timeout),
        service=service,
        tail=tail,
        settings=settings,
        restart=restart,
        scrape_test=scrape_test,
        scrape_url=scrape_url,
    )


def _settings(msg: dict[str, Any]) -> dict[str, str]:
    """`settings`: non-empty object of name to string, number, or bool."""
    raw = msg.get("settings")
    if not isinstance(raw, dict) or not raw:
        raise ProtocolError("'settings' must be a non-empty object")
    settings: dict[str, str] = {}
    for key, value in raw.items():
        if isinstance(value, bool):
            value = "true" if value else "false"
        elif isinstance(value, int | float):
            value = str(value)
        if not isinstance(value, str) or "\n" in value:
            raise ProtocolError(f"setting {key!r} must be a 1-line string, number, or bool")
        settings[key] = value
    return settings


def _get(msg: dict[str, Any], key: str, kind: type | tuple[type, ...], default: Any) -> Any:
    value = msg.get(key)
    if value is None:
        return default
    # bool is a subclass of int; only `pull` and `wait` take a bool.
    if not isinstance(value, kind) or (isinstance(value, bool) and kind is not bool):
        raise ProtocolError(f"bad type for {key!r}")
    return value


def _envelope(msg_type: str, **fields: Any) -> str:
    return json.dumps({"type": msg_type, "version": PROTOCOL_VERSION, **fields})


def hello(
    worker_id: str, queue_capacity: int, concurrency: int, queued: int, providers: list[str]
) -> str:
    return _envelope(
        HELLO,
        worker_id=worker_id,
        queue_capacity=queue_capacity,
        concurrency=concurrency,
        queued=queued,
        providers=providers,
    )


def job_rejected(job_type: str, job_id: str | None, reason: str, detail: str = "") -> str:
    """`fetch_rejected` or `map_rejected`."""
    return _envelope(f"{job_type}_rejected", job_id=job_id, reason=reason, detail=detail)


def job_result(
    job_type: str,
    job_id: str,
    success: bool,
    status_code: int | None,
    data: Any,
    error: str | None,
    duration_ms: int,
) -> str:
    """`fetch_result` or `map_result`."""
    return _envelope(
        f"{job_type}_result",
        job_id=job_id,
        success=success,
        status_code=status_code,
        data=data,
        error=error,
        duration_ms=duration_ms,
    )


def fit_job_result(message: str, max_bytes: int) -> str:
    """`message`, or a failed result in its place when a job result is over `max_bytes`."""
    # `_envelope` writes ASCII, so characters are bytes.
    if len(message) <= max_bytes:
        return message
    msg = json.loads(message)
    if msg["type"] not in {f"{job_type}_result" for job_type in JOB_TYPES}:
        return message
    size_mb, max_mb = len(message) / 1024**2, max_bytes / 1024**2
    error = f"result is {size_mb:.1f} MB; the server takes {max_mb:.1f} MB"
    return json.dumps({**msg, "success": False, "data": None, "error": error})


def control_result(
    request: str,
    request_id: str | None,
    *,
    success: bool,
    duration_ms: int,
    reason: str | None = None,
    error: str | None = None,
    **data: Any,
) -> str:
    """Reply to a control request; `data` fields depend on the request type."""
    return _envelope(
        f"{request}_result",
        request_id=request_id,
        success=success,
        reason=reason,
        error=error,
        duration_ms=duration_ms,
        **data,
    )


def unsupported(message_type: str, request_id: str | None) -> str:
    return _envelope(UNSUPPORTED, message_type=message_type, request_id=request_id)
