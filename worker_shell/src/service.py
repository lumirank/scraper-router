"""systemd service control and shell helpers for the CLI; install.sh writes the unit."""

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

SERVICE_NAME = "worker-shell"
UNIT_PATH = Path(f"/etc/systemd/system/{SERVICE_NAME}.service")
# Wrapper command written by install.sh.
COMMAND_PATH = Path("/usr/local/bin/worker-shell")


class CommandError(RuntimeError):
    pass


def run(cmd: list[str], *, check: bool = True, quiet: bool = False, **kwargs) -> int:
    if not quiet:
        print(f"$ {shlex.join(cmd)}")
    sys.stdout.flush()
    code = subprocess.run(cmd, check=False, **kwargs).returncode
    if check and code != 0:
        raise CommandError(f"command failed ({code}): {shlex.join(cmd)}")
    return code


def output(cmd: list[str]) -> str:
    """Returns stdout, or an empty string on failure."""
    try:
        result = subprocess.run(cmd, check=False, capture_output=True, text=True)
    except OSError:
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def sudo(cmd: list[str]) -> list[str]:
    return cmd if os.geteuid() == 0 else ["sudo", *cmd]


def service_user() -> str:
    """The login user, also under sudo."""
    return os.environ.get("SUDO_USER") or os.environ.get("USER") or output(["id", "-un"])


def has_systemd() -> bool:
    return shutil.which("systemctl") is not None and Path("/run/systemd/system").exists()


def restarts_on_exit() -> bool:
    """True under systemd (INVOCATION_ID) or in the worker container (WORKER_RESTART_ON_EXIT)."""
    flag = os.environ.get("WORKER_RESTART_ON_EXIT", "").lower() in {"1", "true", "yes"}
    return flag or bool(os.environ.get("INVOCATION_ID"))


def in_container() -> bool:
    return Path("/.dockerenv").exists()


def is_installed() -> bool:
    return UNIT_PATH.exists()


def state() -> tuple[str, str]:
    """Returns (active state, enabled state) of the unit."""
    if not has_systemd():
        return "no systemd", "no systemd"
    active = output(["systemctl", "is-active", SERVICE_NAME]) or "inactive"
    enabled = output(["systemctl", "is-enabled", SERVICE_NAME]) or "not installed"
    return active, enabled


def uninstall() -> None:
    if is_installed():
        run(sudo(["systemctl", "disable", "--now", SERVICE_NAME]), check=False)
        run(sudo(["rm", "-f", str(UNIT_PATH)]))
        run(sudo(["systemctl", "daemon-reload"]))
    if COMMAND_PATH.exists() or COMMAND_PATH.is_symlink():
        run(sudo(["rm", "-f", str(COMMAND_PATH)]))


def control(action: str) -> None:
    """Runs `systemctl <action>` on the unit."""
    if not is_installed():
        raise CommandError("service not installed; run: worker-shell install")
    run(sudo(["systemctl", action, SERVICE_NAME]))
