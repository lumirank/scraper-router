"""Host, Docker, and settings checks for `worker_status` and `worker-shell status`."""

import os
import platform
import shutil
import socket
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from worker_shell import containers, envfile, providers, service
from worker_shell.config import PROJECT_DIR

REQUIRED_KEYS = ("WORKER_API_KEY",)
# A check fails below these free amounts.
MIN_DISK_FREE_GB = 5.0
MIN_MEMORY_FREE_PERCENT = 10.0


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


def system_info(path: Path = PROJECT_DIR) -> dict[str, Any]:
    disk = shutil.disk_usage(path)
    memory = memory_info()
    try:
        load = [round(x, 2) for x in os.getloadavg()]
    except OSError:
        load = []
    return {
        "hostname": socket.gethostname(),
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
        "load_avg": load,
        "memory_total_mb": memory.get("total_mb"),
        "memory_available_mb": memory.get("available_mb"),
        "disk_total_gb": round(disk.total / 1e9, 1),
        "disk_free_gb": round(disk.free / 1e9, 1),
    }


def memory_info(meminfo: Path = Path("/proc/meminfo")) -> dict[str, int]:
    """Reads MemTotal and MemAvailable; empty off Linux."""
    values: dict[str, int] = {}
    try:
        for line in meminfo.read_text().splitlines():
            key, _, rest = line.partition(":")
            if key in {"MemTotal", "MemAvailable"}:
                values[key] = int(rest.split()[0]) // 1024
    except (OSError, ValueError, IndexError):
        return {}
    return {"total_mb": values.get("MemTotal"), "available_mb": values.get("MemAvailable")}


def docker_info() -> dict[str, Any]:
    if not shutil.which("docker"):
        return {
            "available": False,
            "server_version": "",
            "compose_version": "",
            "error": "docker not found",
        }
    server = service.output(["docker", "info", "--format", "{{.ServerVersion}}"])
    compose = service.output(["docker", "compose", "version", "--short"])
    error = "" if server else f"cannot reach Docker as {service.service_user()}"
    if server and not compose:
        error = "docker compose v2 not found"
    return {
        "available": bool(server and compose),
        "server_version": server,
        "compose_version": compose,
        "error": error,
    }


def service_info() -> dict[str, Any]:
    active, enabled = service.state()
    return {
        "active": active,
        "enabled": enabled,
        # systemd sets INVOCATION_ID for each unit run.
        "under_systemd": bool(os.environ.get("INVOCATION_ID")),
        "in_container": service.in_container(),
        "restart_on_exit": service.restarts_on_exit(),
    }


def config_info(current: dict[str, str], loaded: dict[str, str] | None = None) -> dict[str, Any]:
    """`pending_restart`: keys changed in `.env` since the worker loaded it; None without `loaded`."""
    pending = None
    if loaded is not None:
        keys = set(current) | set(loaded)
        pending = sorted(k for k in keys if current.get(k) != loaded.get(k))
    names = providers.enabled(current)
    required = [*REQUIRED_KEYS]
    for name in names:
        required += providers.PROVIDERS[name].required_keys
    return {
        "missing": [k for k in required if not current.get(k)],
        "pending_restart": pending,
        "providers": names,
        "tags": {n: current.get(providers.PROVIDERS[n].tag_key, "") for n in names},
    }


def masked(values: dict[str, str]) -> dict[str, str]:
    return {key: envfile.mask(key, value) for key, value in values.items()}


def build_checks(
    *,
    config: dict[str, Any],
    system: dict[str, Any],
    docker: dict[str, Any],
    stack: containers.StackState,
    api_up: dict[str, bool],
    extra: list[Check] | None = None,
) -> list[Check]:
    checks = [
        Check(
            "config",
            not config["missing"],
            f"missing: {', '.join(config['missing'])}"
            if config["missing"]
            else "required keys set",
        ),
        Check(
            "docker",
            docker["available"],
            docker["error"]
            or f"engine {docker['server_version']}, compose {docker['compose_version']}",
        ),
        Check("containers", stack.overall == "running", stack.summary()),
        *(
            Check(f"{name}_api", up, "answers" if up else "no answer")
            for name, up in api_up.items()
        ),
        _disk_check(system),
        _memory_check(system),
    ]
    pending = config["pending_restart"]
    if pending is not None:
        detail = (
            f"restart to apply: {', '.join(pending)}" if pending else "running settings match .env"
        )
        checks.insert(1, Check("config_applied", not pending, detail))
    return checks + (extra or [])


def checks_to_list(checks: list[Check]) -> list[dict[str, Any]]:
    return [asdict(c) for c in checks]


def _disk_check(system: dict[str, Any]) -> Check:
    free = system["disk_free_gb"]
    return Check(
        "disk", free >= MIN_DISK_FREE_GB, f"{free} GB free of {system['disk_total_gb']} GB"
    )


def _memory_check(system: dict[str, Any]) -> Check:
    total, available = system["memory_total_mb"], system["memory_available_mb"]
    if not total or available is None:
        return Check("memory", True, "unknown")
    percent = available * 100 / total
    return Check(
        "memory",
        percent >= MIN_MEMORY_FREE_PERCENT,
        f"{available} MB available of {total} MB ({percent:.0f}%)",
    )
