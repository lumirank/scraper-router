import json

import pytest

from worker_shell import containers, manage
from worker_shell.service import CommandError

SERVICES = "api\nplaywright-service\nredis\n"
# `down` passes every provider profile, so disabled providers stop too.
ALL = ["firecrawl", "crawl4ai"]


def fake_capture(ps: str, services: str = SERVICES):
    def capture(cmd: list[str], timeout: float | None = None) -> str:
        return ps if "ps" in cmd else services

    return capture


def test_parse_ps_reads_lines_and_array():
    line = '{"Service": "api", "State": "running"}\n{"Service": "redis", "State": "exited"}\n'
    array = '[{"Service": "api", "State": "running"}]'
    assert [r["Service"] for r in containers.parse_ps(line)] == ["api", "redis"]
    assert containers.parse_ps(array)[0]["State"] == "running"
    assert containers.parse_ps("") == []


def test_stack_state_running(monkeypatch):
    rows = [
        {"Service": "api", "State": "running", "Health": ""},
        {"Service": "playwright-service", "State": "running"},
        {"Service": "redis", "State": "running", "Health": "healthy"},
    ]
    ps = "\n".join(json.dumps(r) for r in rows)
    monkeypatch.setattr(containers.shutil, "which", lambda name: "/usr/bin/docker")
    monkeypatch.setattr(containers, "_capture", fake_capture(ps))
    stack = containers.stack_state()
    assert stack.overall == "running"
    assert stack.summary() == "running (3/3 running)"


def test_stack_state_partial_marks_missing_and_unhealthy(monkeypatch):
    rows = [
        {"Service": "api", "State": "running", "Health": "unhealthy"},
        {"Service": "redis", "State": "running"},
    ]
    ps = "\n".join(json.dumps(r) for r in rows)
    monkeypatch.setattr(containers.shutil, "which", lambda name: "/usr/bin/docker")
    monkeypatch.setattr(containers, "_capture", fake_capture(ps))
    stack = containers.stack_state()
    assert stack.overall == "partial"
    by_service = {c.service: c for c in stack.containers}
    assert by_service["playwright-service"].state == "missing"
    assert not by_service["api"].ok


def test_stack_state_stopped_and_unknown(monkeypatch):
    monkeypatch.setattr(containers.shutil, "which", lambda name: "/usr/bin/docker")
    monkeypatch.setattr(containers, "_capture", fake_capture(""))
    assert containers.stack_state().overall == "stopped"

    def fail(cmd):
        raise CommandError("daemon down")

    monkeypatch.setattr(containers, "_capture", fail)
    stack = containers.stack_state()
    assert stack.overall == "unknown"
    assert stack.error == "daemon down"


def test_docker_status_json_and_exit_code(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(manage, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(containers.shutil, "which", lambda name: "/usr/bin/docker")
    monkeypatch.setattr(containers, "_capture", fake_capture(""))
    monkeypatch.setattr(manage, "api_up", lambda url: False)

    code = manage.main(["docker", "--json"])

    data = json.loads(capsys.readouterr().out)
    assert code == 3
    assert data["overall"] == "stopped"
    assert data["providers"] == {"firecrawl": False}
    assert [c["service"] for c in data["containers"]] == ["api", "playwright-service", "redis"]


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        ("up", [(["up", "-d"], None)]),
        ("down", [(["down"], ALL)]),
        ("restart", [(["down"], ALL), (["up", "-d"], None)]),
    ],
)
def test_docker_actions_run_compose(monkeypatch, tmp_path, action, expected):
    calls: list[list[str]] = []
    monkeypatch.setattr(manage, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(containers, "check_docker", lambda: None)
    monkeypatch.setattr(
        containers, "compose", lambda *a, **k: calls.append((list(a), k.get("profiles"))) or 0
    )
    monkeypatch.setattr(containers.shutil, "which", lambda name: None)
    monkeypatch.setattr(manage.service, "state", lambda: ("inactive", "not installed"))

    assert manage.main(["docker", action, "--no-wait"]) == 0
    assert calls == expected


def test_compose_cmd_adds_1_profile_per_enabled_provider(monkeypatch):
    monkeypatch.setattr(
        containers.envfile, "read_effective", lambda *a: {"PROVIDERS": "crawl4ai,firecrawl"}
    )
    cmd = containers.compose_cmd("up", "-d")
    assert cmd[cmd.index("--project-directory") + 2 :] == [
        "--profile",
        "firecrawl",
        "--profile",
        "crawl4ai",
        "up",
        "-d",
    ]
    assert "--profile" not in containers.compose_cmd("ps", profiles=[])
