"""`worker-shell` command: install, update, status, settings, provider containers, the worker."""

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

import httpx

from worker_shell import containers, envfile, health, providers, service
from worker_shell.config import (
    DEFAULT_SERVER_WS_URL,
    ENV_EXAMPLE_FILE,
    ENV_FILE,
    PROJECT_DIR,
    STATUS_FILE,
)
from worker_shell.envfile import SettingError
from worker_shell.service import CommandError
from worker_shell.status import read_status

INSTALL_SCRIPT = PROJECT_DIR / "install.sh"


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    # `worker-shell api_key=X` is short for `worker-shell set api_key=X`.
    if argv and "=" in argv[0]:
        argv = ["set", *argv]
    args = build_parser().parse_args(argv)
    if not hasattr(args, "func"):
        build_parser().print_help()
        return 0
    try:
        return args.func(args) or 0
    except (CommandError, SettingError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="worker-shell",
        description="Self-hosted scraper worker for scraper_manager: Firecrawl and Crawl4AI.",
        epilog="Example: worker-shell install api_key=KEY server_address=https://host:20202",
    )
    sub = parser.add_subparsers(metavar="command")

    def add(name: str, func, help_text: str) -> argparse.ArgumentParser:
        cmd = sub.add_parser(name, help=help_text, description=help_text)
        cmd.set_defaults(func=func)
        return cmd

    cmd = add("install", cmd_install, "run install.sh: settings, providers, service, command")
    cmd.add_argument("settings", nargs="*", metavar="key=value")
    cmd.add_argument("--no-service", action="store_true", help="skip the systemd service")

    cmd = add("reinstall", cmd_reinstall, "remove the service and providers, then install again")
    cmd.add_argument("settings", nargs="*", metavar="key=value")
    cmd.add_argument("--no-service", action="store_true", help="skip the systemd service")

    cmd = add("update", cmd_update, "pull code and provider images, then restart")
    cmd.add_argument("--no-pull", action="store_true", help="skip git pull")

    add("uninstall", cmd_uninstall, "remove the service and stop providers; keeps .env")
    add("status", cmd_status, "show service, server connection, and provider state")
    add("config", cmd_config, "show current settings")

    cmd = add("set", cmd_set, "change settings and restart the worker")
    cmd.add_argument("settings", nargs="+", metavar="key=value")

    add("start", lambda a: service.control("start"), "start the worker service")
    add("stop", lambda a: service.control("stop"), "stop the worker service")
    add("restart", lambda a: service.control("restart"), "restart the worker service")

    cmd = add("docker", cmd_docker, "show, start, stop, or restart the provider containers")
    cmd.add_argument(
        "action", nargs="?", default="status", choices=["status", "up", "down", "restart"]
    )
    cmd.add_argument("--json", action="store_true", help="status as JSON")
    cmd.add_argument("--pull", action="store_true", help="pull images before up")
    cmd.add_argument("--no-wait", action="store_true", help="skip the wait for provider APIs")
    cmd.add_argument("--timeout", type=float, default=120, help="seconds to wait for provider APIs")

    cmd = add("logs", cmd_logs, "show worker logs")
    cmd.add_argument("-f", "--follow", action="store_true")
    cmd.add_argument(
        "--provider", choices=list(providers.PROVIDERS), help="show this provider's API logs"
    )

    add("run", cmd_run, "run the worker in the foreground")
    return parser


def cmd_run(args: argparse.Namespace) -> int:
    from worker_shell.app import main as run_worker

    run_worker()
    return 0


def cmd_install(args: argparse.Namespace) -> int:
    """Runs install.sh, which writes the systemd unit and the worker-shell command."""
    cmd = [str(INSTALL_SCRIPT), *(["--no-service"] if args.no_service else []), *args.settings]
    return service.run(cmd, check=False, quiet=True)


def cmd_reinstall(args: argparse.Namespace) -> int:
    cmd_uninstall(args)
    return cmd_install(args)


def cmd_uninstall(args: argparse.Namespace) -> int:
    service.uninstall()
    if shutil.which("docker"):
        containers.compose("down", check=False, profiles=list(providers.PROVIDERS))
    print(f"Removed. Settings kept in {ENV_FILE}")
    return 0


def cmd_update(args: argparse.Namespace) -> int:
    containers.check_docker()
    repo = service.output(["git", "-C", str(PROJECT_DIR), "rev-parse", "--show-toplevel"])
    if args.no_pull:
        pass
    elif repo:
        service.run(["git", "-C", repo, "pull", "--ff-only"])
    else:
        print("not a git checkout; skipping code pull")
    service.run([uv_path(), "sync"], cwd=PROJECT_DIR)
    containers.compose("pull")
    if service.is_installed():
        service.control("restart")
    else:
        containers.compose("up", "-d")
    print("Updated.")
    return 0


def cmd_set(args: argparse.Namespace) -> int:
    updates = apply_settings(args.settings)
    for key, value in updates.items():
        print(f"{key}={envfile.mask(key, value)}")
    for key in envfile.env_overrides(updates):
        print(f"warning: env var {key} overrides the .env value; change it where the env is set")
    active, _ = service.state()
    if active in {"active", "activating"}:
        service.control("restart")
    elif service.is_installed():
        print("worker service is stopped; start it with: worker-shell start")
    return 0


def cmd_config(args: argparse.Namespace) -> int:
    values = effective_env()
    if not values:
        print(f"no settings yet; run: worker-shell install  ({ENV_FILE})")
        return 1
    width = max(len(key) for key in values)
    for key, value in values.items():
        print(f"{key.ljust(width)}  {envfile.mask(key, value)}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    env = effective_env()
    active, enabled = service.state()
    live = read_status(STATUS_FILE) if active in {"active", "activating"} else None

    rows = [
        ("service", f"{active} ({enabled})"),
        ("worker id", (live or {}).get("worker_id") or env.get("WORKER_ID") or "(hostname)"),
        ("server", env.get("SERVER_WS_URL") or DEFAULT_SERVER_WS_URL),
        ("api key", envfile.mask("WORKER_API_KEY", env.get("WORKER_API_KEY", "")) or "(not set)"),
    ]
    if live:
        rows.append(("connection", f"{live.get('state', '?')} since {fmt_time(live.get('since'))}"))
        if live.get("last_error"):
            rows.append(("last error", live["last_error"]))
        rows.append(("jobs", f"{live.get('jobs_ok', 0)} ok, {live.get('jobs_failed', 0)} failed"))
        rows.append(("running since", fmt_time(live.get("started_at"))))
    else:
        rows.append(("connection", "worker not running"))
    up = providers_up(env)
    for name, is_up in up.items():
        url = providers.api_url(providers.PROVIDERS[name], env)
        rows.append((name, f"{'up' if is_up else 'down'} at {url}"))
    stack = containers.stack_state()
    rows.append(("containers", stack.summary()))

    system = health.system_info()
    rows.append(("system", f"load {system['load_avg']}, {system['cpu_count']} cpus"))

    for label, value in rows:
        print(f"{label.ljust(14)} {value}")
    if stack.containers:
        print()
        print_containers(stack)

    checks = health.build_checks(
        config=health.config_info(env),
        system=system,
        docker=health.docker_info(),
        stack=stack,
        api_up=up,
    )
    print()
    width = max(len(c.name) for c in checks)
    for check in checks:
        print(f"{'ok  ' if check.ok else 'FAIL'}  {check.name.ljust(width)}  {check.detail}")
    return 0


def cmd_docker(args: argparse.Namespace) -> int:
    env = effective_env()
    if args.action == "up":
        containers.up(pull=args.pull)
        if not args.no_wait:
            names = providers.enabled(env)
            print(f"waiting for {', '.join(names)}")
            if not containers.wait_until(lambda: all(providers_up(env).values()), args.timeout):
                down = [n for n, ok in providers_up(env).items() if not ok]
                print(
                    f"{', '.join(down)} did not answer in {args.timeout:g}s; "
                    f"check: worker-shell logs --provider {down[0]}"
                )
                return 1
            print(f"{', '.join(names)} up")
    elif args.action == "down":
        containers.down()
        active, _ = service.state()
        if active in {"active", "activating"}:
            print("worker service still runs; jobs fail until: worker-shell docker up")
    elif args.action == "restart":
        containers.restart()

    stack = containers.stack_state()
    if args.json:
        print(json.dumps({**stack.to_dict(), "providers": providers_up(env)}))
    else:
        print(f"containers {stack.summary()}")
        if stack.containers:
            print_containers(stack)
    if args.action == "status":
        return 0 if stack.overall == "running" else 3
    return 0


def print_containers(stack: containers.StackState) -> None:
    rows = [("SERVICE", "STATE", "HEALTH", "STATUS")]
    rows += [(c.service, c.state, c.health or "-", c.status or "-") for c in stack.containers]
    widths = [max(len(row[i]) for row in rows) for i in range(3)]
    for row in rows:
        print("  ".join(cell.ljust(w) for cell, w in zip(row, widths)) + "  " + row[3])


def cmd_logs(args: argparse.Namespace) -> int:
    if args.provider:
        extra = ["-f"] if args.follow else ["--tail", "200"]
        spec = providers.PROVIDERS[args.provider]
        containers.compose("logs", *extra, spec.service, check=False, profiles=[spec.name])
        return 0
    cmd = ["journalctl", "-u", service.SERVICE_NAME, "--no-pager"]
    cmd += ["-f"] if args.follow else ["-n", "200"]
    service.run(cmd, check=False, quiet=True)
    return 0


def uv_path() -> str:
    found = shutil.which("uv") or str(Path.home() / ".local" / "bin" / "uv")
    if not Path(found).exists():
        raise CommandError("uv not found; install it: https://docs.astral.sh/uv/")
    return found


def ensure_env_file() -> None:
    if not ENV_FILE.exists():
        shutil.copyfile(ENV_EXAMPLE_FILE, ENV_FILE)
        ENV_FILE.chmod(0o600)
        print(f"created {ENV_FILE}")


def effective_env() -> dict[str, str]:
    """`.env` values with process env vars on top, as the worker loads them."""
    return envfile.read_effective(ENV_FILE, ENV_EXAMPLE_FILE)


def apply_settings(assignments: list[str]) -> dict[str, str]:
    """Checks every assignment, then writes them all to `.env`."""
    known = set(envfile.read_env(ENV_EXAMPLE_FILE)) | set(envfile.read_env(ENV_FILE))
    updates: dict[str, str] = {}
    for key, value in envfile.parse_assignments(assignments):
        updates.update(envfile.resolve(key, value, known))
    if updates:
        ensure_env_file()
        envfile.write_env(ENV_FILE, updates)
    return updates


def api_up(url: str) -> bool:
    try:
        httpx.get(url, timeout=3)
    except httpx.HTTPError:
        return False
    return True


def providers_up(env: dict[str, str]) -> dict[str, bool]:
    """API state of each enabled provider, keyed by provider name."""
    return {
        name: api_up(providers.health_url(providers.PROVIDERS[name], env))
        for name in providers.enabled(env)
    }


def fmt_time(value: float | None) -> str:
    if not value:
        return "-"
    return datetime.fromtimestamp(value).strftime("%Y-%m-%d %H:%M:%S")
