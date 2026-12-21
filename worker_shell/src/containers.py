"""Provider containers from `docker-compose.yml`: state, up, down, restart.

Each provider is a compose profile; `PROVIDERS` in `.env` picks the active ones.
"""

import json
import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass

from worker_shell import envfile, providers, service
from worker_shell.config import ENV_EXAMPLE_FILE, ENV_FILE, PROJECT_DIR
from worker_shell.service import CommandError

STEP_TIMEOUT_SECONDS = 600
PULL_TIMEOUT_SECONDS = 1800


@dataclass(frozen=True)
class Container:
    service: str
    name: str
    state: str
    health: str
    status: str
    image: str

    @property
    def ok(self) -> bool:
        return self.state == "running" and self.health in {"", "healthy"}


@dataclass(frozen=True)
class StackState:
    # running, partial, stopped, or unknown
    overall: str
    containers: list[Container]
    error: str = ""

    def summary(self) -> str:
        if self.error:
            return f"{self.overall}: {self.error}"
        ok = sum(c.ok for c in self.containers)
        return f"{self.overall} ({ok}/{len(self.containers)} running)"

    def to_dict(self) -> dict:
        return {
            "overall": self.overall,
            "error": self.error,
            "containers": [{**asdict(c), "ok": c.ok} for c in self.containers],
        }


def enabled_providers() -> list[str]:
    return providers.enabled(envfile.read_effective(ENV_FILE, ENV_EXAMPLE_FILE))


def compose_cmd(*args: str, profiles: list[str] | None = None) -> list[str]:
    """`docker compose` with 1 `--profile` per provider; default: the enabled ones."""
    names = enabled_providers() if profiles is None else profiles
    flags = [arg for name in names for arg in ("--profile", name)]
    return ["docker", "compose", "--project-directory", str(PROJECT_DIR), *flags, *args]


def compose(
    *args: str, check: bool = True, quiet: bool = False, profiles: list[str] | None = None
) -> int:
    cmd = compose_cmd(*args, profiles=profiles)
    return service.run(cmd, cwd=PROJECT_DIR, check=check, quiet=quiet)


def check_docker() -> None:
    if not shutil.which("docker"):
        raise CommandError("docker not found; install it: https://docs.docker.com/engine/install/")
    if not service.output(["docker", "compose", "version"]):
        raise CommandError("docker compose v2 not found; install the docker-compose-plugin")
    if not service.output(["docker", "info", "--format", "{{.ServerVersion}}"]):
        user = service.service_user()
        raise CommandError(
            f"cannot reach Docker as {user}; run: sudo usermod -aG docker {user}, then log in again"
        )


def parse_ps(text: str) -> list[dict]:
    """Parses `docker compose ps --format json`: a JSON array or 1 object per line."""
    text = text.strip()
    if not text:
        return []
    if text.startswith("["):
        return json.loads(text)
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def stack_state() -> StackState:
    """Lists every compose service; a service without a container shows as `missing`."""
    if not shutil.which("docker"):
        return StackState("unknown", [], "docker not found")
    try:
        ps = _capture(compose_cmd("ps", "--all", "--format", "json"))
        names = services()
        rows = parse_ps(ps)
    except (CommandError, ValueError) as exc:
        return StackState("unknown", [], str(exc))

    found = {
        row.get("Service", ""): Container(
            service=row.get("Service", ""),
            name=row.get("Name", ""),
            state=row.get("State", ""),
            health=row.get("Health", ""),
            status=row.get("Status", ""),
            image=row.get("Image", ""),
        )
        for row in rows
    }
    containers = [found.get(name) or Container(name, "", "missing", "", "", "") for name in names]
    containers += [c for name, c in found.items() if name not in names]
    ok = sum(c.ok for c in containers)
    if containers and ok == len(containers):
        overall = "running"
    elif ok:
        overall = "partial"
    else:
        overall = "stopped"
    return StackState(overall, containers)


def up(*, pull: bool = False, capture: bool = False) -> None:
    check_docker()
    if pull:
        _step(["pull"], capture, PULL_TIMEOUT_SECONDS)
    _step(["up", "-d"], capture)


def down(*, capture: bool = False) -> None:
    """Stops every provider, enabled or not."""
    check_docker()
    _step(["down"], capture, profiles=list(providers.PROVIDERS))


def restart(*, capture: bool = False) -> None:
    check_docker()
    _step(["down"], capture, profiles=list(providers.PROVIDERS))
    _step(["up", "-d"], capture)


def services() -> list[str]:
    return sorted(_capture(compose_cmd("config", "--services")).split())


def logs(name: str, tail: int) -> str:
    """Returns the last `tail` log lines of 1 compose service."""
    check_docker()
    return _capture(
        compose_cmd("logs", "--no-color", "--tail", str(tail), name), STEP_TIMEOUT_SECONDS
    )


def wait_until(check: Callable[[], bool], timeout: float, interval: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while True:
        if check():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)


def _step(
    args: list[str],
    capture: bool,
    timeout: float | None = None,
    profiles: list[str] | None = None,
) -> None:
    """Runs 1 compose step; `capture` keeps its output off the terminal."""
    if capture:
        _capture(compose_cmd(*args, profiles=profiles), timeout or STEP_TIMEOUT_SECONDS)
    else:
        compose(*args, profiles=profiles)


def _capture(cmd: list[str], timeout: float | None = None) -> str:
    try:
        result = subprocess.run(
            cmd, cwd=PROJECT_DIR, capture_output=True, text=True, check=False, timeout=timeout
        )
    except subprocess.TimeoutExpired as exc:
        raise CommandError(f"timed out after {timeout:g}s: {' '.join(cmd)}") from exc
    except OSError as exc:
        raise CommandError(str(exc)) from exc
    if result.returncode != 0:
        raise CommandError(result.stderr.strip() or f"exit {result.returncode}")
    return result.stdout
