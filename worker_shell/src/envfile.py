"""Reads and edits `worker_shell/.env`, keeping comments and key order."""

import os
import re
from collections.abc import Callable, Iterable
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from worker_shell.providers import parse_providers

DEFAULT_WS_PATH = "/ws/worker"

_LINE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")
_WS_SCHEMES = {"http": "ws", "https": "wss", "ws": "ws", "wss": "wss"}


class SettingError(ValueError):
    pass


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text().splitlines():
        match = _LINE.match(line)
        if match:
            values[match.group(1)] = _unquote(match.group(2).strip())
    return values


def read_effective(path: Path, example_path: Path) -> dict[str, str]:
    """`.env` values with process env vars on top, as `Settings` loads them; keys from both files."""
    values = read_env(path)
    for key in [*values, *read_env(example_path)]:
        if key in os.environ:
            values[key] = os.environ[key]
    return values


def env_overrides(keys: Iterable[str]) -> list[str]:
    """Keys set as process env vars; a `.env` value for them has no effect."""
    return sorted(key for key in keys if key in os.environ)


def write_env(path: Path, updates: dict[str, str]) -> None:
    """Replaces each key's line in place; appends keys not in the file."""
    lines = path.read_text().splitlines() if path.exists() else []
    pending = dict(updates)
    for i, line in enumerate(lines):
        match = _LINE.match(line)
        if match and match.group(1) in pending:
            key = match.group(1)
            lines[i] = f"{key}={pending.pop(key)}"
    lines.extend(f"{key}={value}" for key, value in pending.items())
    path.write_text("\n".join(lines) + "\n")
    path.chmod(0o600)


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value


def to_ws_url(address: str) -> str:
    """`https://host:port` becomes `wss://host:port/ws/worker`; an explicit path stays."""
    address = address.strip()
    if not address:
        raise SettingError("server address is empty")
    if "://" not in address:
        address = "wss://" + address
    parts = urlsplit(address)
    scheme = _WS_SCHEMES.get(parts.scheme.lower())
    if scheme is None or not parts.netloc:
        raise SettingError(f"bad server address: {address}")
    path = parts.path if parts.path not in ("", "/") else DEFAULT_WS_PATH
    return urlunsplit((scheme, parts.netloc, path, parts.query, ""))


def _positive_int(value: str) -> str:
    if not value.isdigit() or int(value) < 1:
        raise SettingError(f"expected a positive integer, got {value!r}")
    return value


def _log_level(value: str) -> str:
    level = value.upper()
    if level not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
        raise SettingError(f"bad log level: {value}")
    return level


def _plain(value: str) -> str:
    return value.strip()


def _providers(value: str) -> str:
    try:
        return ",".join(parse_providers(value))
    except ValueError as exc:
        raise SettingError(str(exc)) from exc


# Short names for `worker-shell set`: name -> (env key, value check).
ALIASES: dict[str, tuple[str, Callable[[str], str]]] = {
    "api_key": ("WORKER_API_KEY", _plain),
    "server_address": ("SERVER_WS_URL", to_ws_url),
    "server": ("SERVER_WS_URL", to_ws_url),
    "worker_id": ("WORKER_ID", _plain),
    "name": ("WORKER_ID", _plain),
    "concurrency": ("QUEUE_CONCURRENCY", _positive_int),
    "queue_capacity": ("QUEUE_CAPACITY", _positive_int),
    "providers": ("PROVIDERS", _providers),
    "firecrawl_port": ("FIRECRAWL_PORT", _positive_int),
    "firecrawl_tag": ("FIRECRAWL_TAG", _plain),
    "crawl4ai_port": ("CRAWL4AI_PORT", _positive_int),
    "crawl4ai_tag": ("CRAWL4AI_TAG", _plain),
    "crawl4ai_token": ("CRAWL4AI_API_TOKEN", _plain),
    "log_level": ("LOG_LEVEL", _log_level),
}

SECRET_KEYS = {
    "WORKER_API_KEY",
    "FIRECRAWL_API_KEY",
    "CRAWL4AI_API_TOKEN",
    "PROXY_PASSWORD",
    "POSTGRES_PASSWORD",
}


def parse_assignments(args: list[str]) -> list[tuple[str, str]]:
    """Parses `key=value` args; joins `key= value` split by the shell."""
    pairs: list[tuple[str, str]] = []
    i = 0
    while i < len(args):
        arg = args[i].strip().strip(",")
        if "=" not in arg:
            raise SettingError(f"expected key=value, got {args[i]!r}")
        key, value = arg.split("=", 1)
        if value == "" and i + 1 < len(args) and "=" not in args[i + 1]:
            value = args[i + 1].strip().strip(",")
            i += 1
        pairs.append((key.strip(), value.strip()))
        i += 1
    return pairs


def resolve(key: str, value: str, known_keys: set[str]) -> dict[str, str]:
    """Maps 1 assignment to the env updates it implies."""
    alias = ALIASES.get(key.lower())
    if alias:
        env_key, check = alias
    elif key.upper() in known_keys:
        env_key, check = key.upper(), _plain
    else:
        names = ", ".join(sorted(ALIASES))
        raise SettingError(f"unknown setting {key!r}; use one of: {names}, or an .env key")
    value = check(value)
    updates = {env_key: value}
    if env_key == "FIRECRAWL_PORT":
        updates["FIRECRAWL_URL"] = f"http://localhost:{value}"
    if env_key == "CRAWL4AI_PORT":
        updates["CRAWL4AI_URL"] = f"http://localhost:{value}"
    return updates


def mask(key: str, value: str) -> str:
    if key not in SECRET_KEYS or not value:
        return value
    return value[:4] + "*" * max(len(value) - 4, 4)
