import asyncio
import json

import pytest

from worker_shell import containers, control, envfile, health
from worker_shell.connection import Outbox, ServerConnection
from worker_shell.control import ControlHandler
from worker_shell.providers import ScrapeOutcome
from worker_shell.queue_service import QueueService
from worker_shell.service import CommandError

STACK = containers.StackState(
    "running", [containers.Container("api", "fc-api-1", "running", "", "Up 1m", "img")]
)


async def noop_job(job):
    return None


SYSTEM = {
    "hostname": "h",
    "disk_free_gb": 50.0,
    "disk_total_gb": 100.0,
    "memory_total_mb": 1000,
    "memory_available_mb": 500,
}
ENGINE = {"available": True, "server_version": "27", "compose_version": "2.40", "error": ""}


class FakeClient:
    def __init__(self, name: str, error: str | None = None) -> None:
        self.name = name
        self.base_url = f"http://{name}"
        self.health_url = self.base_url
        self._error = error

    async def scrape(self, url, options):
        return ScrapeOutcome(self._error is None, 500 if self._error else 200, None, self._error)


def make_handler(tmp_path, restarter=None, extra_env="", clients=None):
    example = tmp_path / ".env.example"
    example.write_text("SERVER_WS_URL=\nWORKER_API_KEY=\nQUEUE_CONCURRENCY=4\nFIRECRAWL_TAG=1.0\n")
    env = tmp_path / ".env"
    env.write_text(
        "SERVER_WS_URL=wss://h/ws/worker\nWORKER_API_KEY=secret123\nFIRECRAWL_TAG=1.0\n" + extra_env
    )
    outbox = Outbox()
    queue = QueueService(noop_job, capacity=10, concurrency=2)
    ctl = ControlHandler(
        outbox,
        queue,
        "w1",
        clients or {"firecrawl": FakeClient("firecrawl")},
        restarter=restarter,
        env_file=env,
        env_example_file=example,
    )
    return ctl, outbox


@pytest.fixture
def handler(monkeypatch, tmp_path):
    calls: list[str] = []
    monkeypatch.setattr(containers, "stack_state", lambda: STACK)
    monkeypatch.setattr(containers, "up", lambda **k: calls.append(f"up pull={k['pull']}"))
    monkeypatch.setattr(containers, "down", lambda **k: calls.append("down"))
    monkeypatch.setattr(containers, "restart", lambda **k: calls.append("restart"))
    monkeypatch.setattr(containers, "services", lambda: ["api", "redis"])
    monkeypatch.setattr(containers, "logs", lambda name, tail: f"{name} {tail} lines")

    async def api_up(url):
        return True

    monkeypatch.setattr(control, "api_up", api_up)
    monkeypatch.setattr(health, "system_info", lambda: SYSTEM)
    monkeypatch.setattr(health, "docker_info", lambda: ENGINE)
    monkeypatch.setattr(
        health,
        "service_info",
        lambda: {"active": "active", "enabled": "enabled", "under_systemd": True},
    )
    ctl, outbox = make_handler(tmp_path)
    ctl.calls = calls
    return ctl, outbox


async def replies(ctl: ControlHandler, outbox: Outbox, *msgs: dict) -> list[dict]:
    for msg in msgs:
        ctl.dispatch({"version": 7, **msg})
    await asyncio.gather(*ctl._tasks)
    out = []
    while len(outbox):
        out.append(json.loads(await outbox.peek()))
        outbox.pop()
    return sorted(out, key=lambda m: m["request_id"])


async def test_worker_status(handler):
    ctl, outbox = handler
    [msg] = await replies(ctl, outbox, {"type": "worker_status", "request_id": "r1"})
    assert msg["type"] == "worker_status_result" and msg["request_id"] == "r1"
    assert msg["success"] is True and msg["worker"]["worker_id"] == "w1"
    assert msg["queue"] == {
        "capacity": 10,
        "concurrency": 2,
        "queued": 0,
        "running": 0,
        "outbox": 0,
    }
    assert msg["providers"]["firecrawl"]["api_up"] is True
    assert msg["providers"]["firecrawl"]["tag"] == "1.0"
    assert msg["config"]["providers"] == ["firecrawl"]
    assert msg["healthy"] is True
    names = [c["name"] for c in msg["checks"]]
    assert names == [
        "config",
        "config_applied",
        "docker",
        "containers",
        "firecrawl_api",
        "disk",
        "memory",
        "queue",
    ]


async def test_worker_status_reports_failed_checks(handler, monkeypatch):
    ctl, outbox = handler
    monkeypatch.setattr(health, "system_info", lambda: {**SYSTEM, "disk_free_gb": 1.0})
    monkeypatch.setattr(containers, "stack_state", lambda: containers.StackState("stopped", []))

    ctl._clients = {"firecrawl": FakeClient("firecrawl", error="boom")}
    [msg] = await replies(
        ctl, outbox, {"type": "worker_status", "request_id": "r", "scrape_test": True}
    )
    failed = {c["name"] for c in msg["checks"] if not c["ok"]}
    assert failed == {"containers", "disk", "scrape_test"}
    assert msg["healthy"] is False
    assert msg["providers"]["firecrawl"]["scrape_test"]["error"] == "boom"


async def test_worker_status_with_both_providers(handler, tmp_path):
    clients = {"firecrawl": FakeClient("firecrawl"), "crawl4ai": FakeClient("crawl4ai")}
    ctl, outbox = make_handler(
        tmp_path, extra_env="PROVIDERS=firecrawl,crawl4ai\nCRAWL4AI_TAG=0.9.6\n", clients=clients
    )
    [msg] = await replies(
        ctl, outbox, {"type": "worker_status", "request_id": "r", "scrape_test": True}
    )
    assert set(msg["providers"]) == {"firecrawl", "crawl4ai"}
    assert msg["providers"]["crawl4ai"]["tag"] == "0.9.6"
    assert msg["providers"]["crawl4ai"]["scrape_test"]["success"] is True
    checks = {c["name"]: c for c in msg["checks"]}
    assert checks["firecrawl_api"]["ok"] and checks["crawl4ai_api"]["ok"]
    # crawl4ai needs CRAWL4AI_API_TOKEN.
    assert checks["config"]["ok"] is False
    assert msg["config"]["missing"] == ["CRAWL4AI_API_TOKEN"]


async def test_config_get_masks_secrets(handler):
    ctl, outbox = handler
    [msg] = await replies(ctl, outbox, {"type": "config_get", "request_id": "r"})
    assert msg["settings"]["WORKER_API_KEY"] == "secr*****"
    assert msg["pending_restart"] == []
    assert msg["aliases"]["api_key"] == "WORKER_API_KEY"


async def test_config_set_writes_env(handler):
    ctl, outbox = handler
    [msg] = await replies(
        ctl,
        outbox,
        {
            "type": "config_set",
            "request_id": "r",
            "settings": {"concurrency": 8, "api_key": "newkey99"},
        },
    )
    assert msg["success"] is True
    assert msg["updated"] == {"QUEUE_CONCURRENCY": "8", "WORKER_API_KEY": "newk****"}
    assert msg["pending_restart"] == ["QUEUE_CONCURRENCY", "WORKER_API_KEY"]
    assert msg["restarting"] is False
    values = envfile.read_env(ctl._env_file)
    assert values["QUEUE_CONCURRENCY"] == "8" and values["WORKER_API_KEY"] == "newkey99"


async def test_env_vars_override_env_file(handler, monkeypatch, tmp_path):
    monkeypatch.setenv("WORKER_API_KEY", "envkey123")
    ctl, outbox = make_handler(tmp_path)
    ctl._env_file.write_text(
        "SERVER_WS_URL=wss://h/ws/worker\nWORKER_API_KEY=\nFIRECRAWL_TAG=1.0\n"
    )

    [status, get, put] = await replies(
        ctl,
        outbox,
        {"type": "worker_status", "request_id": "r1"},
        {"type": "config_get", "request_id": "r2"},
        {"type": "config_set", "request_id": "r3", "settings": {"api_key": "filekey9"}},
    )
    config = next(c for c in status["checks"] if c["name"] == "config")
    assert config["ok"] is True
    assert get["settings"]["WORKER_API_KEY"] == envfile.mask("WORKER_API_KEY", "envkey123")
    assert put["success"] is True and put["pending_restart"] == []
    assert envfile.read_env(ctl._env_file)["WORKER_API_KEY"] == "filekey9"


async def test_config_set_rejects_bad_setting_and_writes_nothing(handler):
    ctl, outbox = handler
    before = ctl._env_file.read_text()
    [msg] = await replies(
        ctl,
        outbox,
        {"type": "config_set", "request_id": "r", "settings": {"concurrency": 8, "nope": "1"}},
    )
    assert msg["success"] is False and msg["reason"] == "invalid"
    assert ctl._env_file.read_text() == before


async def test_restart_needs_systemd(handler):
    ctl, outbox = handler
    restart, set_msg = await replies(
        ctl,
        outbox,
        {"type": "worker_restart", "request_id": "a"},
        {
            "type": "config_set",
            "request_id": "b",
            "settings": {"log_level": "debug"},
            "restart": True,
        },
    )
    assert restart["success"] is False and restart["error"] == control.NO_RESTART
    assert set_msg["success"] is True and set_msg["restart_error"] == control.NO_RESTART


async def test_restart_runs_after_reply(tmp_path):
    events: list[str] = []
    ctl, outbox = make_handler(tmp_path, restarter=lambda: events.append(f"restart {len(outbox)}"))
    [msg] = await replies(
        ctl,
        outbox,
        {
            "type": "config_set",
            "request_id": "r",
            "settings": {"log_level": "debug"},
            "restart": True,
        },
    )
    assert msg["restarting"] is True
    # The reply sat in the outbox when the restart fired.
    assert events == ["restart 1"]


@pytest.mark.parametrize(
    ("msg", "call"),
    [
        ({"type": "docker_up", "pull": True}, "up pull=True"),
        ({"type": "docker_down"}, "down"),
        ({"type": "docker_restart"}, "restart"),
    ],
)
async def test_docker_actions(handler, msg, call):
    ctl, outbox = handler
    [reply] = await replies(ctl, outbox, {"request_id": "r", **msg})
    assert reply["type"] == f"{msg['type']}_result" and reply["success"] is True
    assert reply["docker"]["overall"] == "running"
    assert reply["docker"]["containers"][0]["service"] == "api"
    assert ctl.calls == [call]


async def test_docker_logs_and_unknown_service(handler):
    ctl, outbox = handler
    ok, bad = await replies(
        ctl,
        outbox,
        {"type": "docker_logs", "request_id": "a", "service": "redis", "tail": 3},
        {"type": "docker_logs", "request_id": "b", "service": "nope"},
    )
    assert ok["logs"] == "redis 3 lines"
    assert bad["success"] is False and bad["reason"] == "invalid"


async def test_second_docker_action_is_busy(handler):
    ctl, outbox = handler
    first, second = await replies(
        ctl,
        outbox,
        {"type": "docker_up", "request_id": "a"},
        {"type": "docker_down", "request_id": "b"},
    )
    assert first["success"] is True
    assert second["reason"] == "busy" and second["error"] == "docker_up is running"


async def test_command_error_and_invalid_request(handler, monkeypatch):
    ctl, outbox = handler

    def fail(**kwargs):
        raise CommandError("docker not found")

    monkeypatch.setattr(containers, "down", fail)
    failed, invalid = await replies(
        ctl,
        outbox,
        {"type": "docker_down", "request_id": "a"},
        {"type": "docker_up", "request_id": "b", "tail": 1, "timeout_seconds": -1},
    )
    assert failed["reason"] == "failed" and failed["error"] == "docker not found"
    assert failed["docker"]["overall"] == "running"
    assert invalid["reason"] == "invalid" and invalid["request_id"] == "b"


async def test_wait_timeout(handler, monkeypatch):
    ctl, outbox = handler

    async def api_down(url):
        return False

    monkeypatch.setattr(control, "api_up", api_down)
    monkeypatch.setattr(control, "API_POLL_SECONDS", 0.01)
    [reply] = await replies(
        ctl, outbox, {"type": "docker_up", "request_id": "a", "timeout_seconds": 0.05}
    )
    assert reply["success"] is False and reply["reason"] == "timeout"
    assert reply["error"] == "firecrawl API did not answer in 0.05s"
    assert reply["providers"]["firecrawl"]["api_up"] is False


async def test_control_over_websocket(handler):
    from websockets.asyncio.server import serve

    ctl, outbox = handler
    received: list[dict] = []
    done = asyncio.Event()

    async def server(ws):
        received.append(json.loads(await ws.recv()))
        await ws.send(json.dumps({"type": "docker_status", "version": 7, "request_id": "s1"}))
        await ws.send(json.dumps({"type": "reboot", "version": 7, "request_id": "s2"}))
        while len(received) < 3:
            received.append(json.loads(await ws.recv()))
        done.set()
        await asyncio.sleep(1)

    async with serve(server, "127.0.0.1", 0) as srv:
        port = srv.sockets[0].getsockname()[1]
        queue = QueueService(noop_job, capacity=10, concurrency=2)
        conn = ServerConnection(
            f"ws://127.0.0.1:{port}", "k", "w1", queue, outbox, 0.1, 1, control=ctl
        )
        task = asyncio.create_task(conn.run_forever())
        await asyncio.wait_for(done.wait(), 5)
        task.cancel()

    assert received[0]["type"] == "hello" and received[0]["version"] == 7
    by_type = {m["type"]: m for m in received[1:]}
    assert by_type["docker_status_result"]["request_id"] == "s1"
    assert by_type["unsupported"] == {
        "type": "unsupported",
        "version": 7,
        "message_type": "reboot",
        "request_id": "s2",
    }


async def test_docker_up_applies_a_new_proxy(handler):
    ctl, outbox = handler
    [msg] = await replies(
        ctl,
        outbox,
        {
            "type": "config_set",
            "request_id": "r1",
            "settings": {"proxy": "http://u:hunter22@gw.example.com:8000"},
        },
    )
    assert msg["success"] is True
    assert msg["pending_restart"] == sorted(envfile.PROXY_KEYS)
    assert "hunter22" not in json.dumps(msg)

    await replies(ctl, outbox, {"type": "docker_up", "request_id": "r2"})
    [msg] = await replies(ctl, outbox, {"type": "config_get", "request_id": "r3"})
    assert msg["pending_restart"] == []
    assert msg["settings"]["PROXY_SERVER"] == "http://gw.example.com:8000"
