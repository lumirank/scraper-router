import json
import os

import pytest

from worker_shell import envfile, manage
from worker_shell.envfile import SettingError
from worker_shell.status import StatusFile, read_status


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        (
            "https://scraper.example.com:20202",
            "wss://scraper.example.com:20202/ws/worker",
        ),
        ("http://10.0.0.5:8000/", "ws://10.0.0.5:8000/ws/worker"),
        ("host.io", "wss://host.io/ws/worker"),
        ("wss://host.io/custom/path", "wss://host.io/custom/path"),
    ],
)
def test_to_ws_url(address, expected):
    assert envfile.to_ws_url(address) == expected


def test_to_ws_url_rejects_bad_scheme():
    with pytest.raises(SettingError):
        envfile.to_ws_url("ftp://host.io")


def test_parse_assignments_joins_shell_split_value():
    args = ["api_key=", "Zklasjiow,", "server_address=", "https://h:1", "concurrency=8"]
    assert envfile.parse_assignments(args) == [
        ("api_key", "Zklasjiow"),
        ("server_address", "https://h:1"),
        ("concurrency", "8"),
    ]


def test_resolve_aliases_and_env_keys():
    known = {"RECONNECT_MAX_SECONDS"}
    assert envfile.resolve("api_key", "k", known) == {"WORKER_API_KEY": "k"}
    assert envfile.resolve("firecrawl_port", "3010", known) == {
        "FIRECRAWL_PORT": "3010",
        "FIRECRAWL_URL": "http://localhost:3010",
    }
    assert envfile.resolve("reconnect_max_seconds", "30", known) == {"RECONNECT_MAX_SECONDS": "30"}
    assert envfile.resolve("providers", " Crawl4AI, firecrawl,crawl4ai", known) == {
        "PROVIDERS": "crawl4ai,firecrawl"
    }
    assert envfile.resolve("crawl4ai_port", "11300", known) == {
        "CRAWL4AI_PORT": "11300",
        "CRAWL4AI_URL": "http://localhost:11300",
    }
    with pytest.raises(SettingError):
        envfile.resolve("providers", "scrapy", known)
    with pytest.raises(SettingError):
        envfile.resolve("concurrency", "0", known)
    with pytest.raises(SettingError):
        envfile.resolve("nope", "1", known)


def test_write_env_keeps_comments_and_order(tmp_path):
    path = tmp_path / ".env"
    path.write_text("# server\nSERVER_WS_URL=old\n# key\nWORKER_API_KEY=\n")
    envfile.write_env(path, {"WORKER_API_KEY": "abc", "LOG_LEVEL": "DEBUG"})
    assert (
        path.read_text()
        == "# server\nSERVER_WS_URL=old\n# key\nWORKER_API_KEY=abc\nLOG_LEVEL=DEBUG\n"
    )
    assert envfile.read_env(path)["WORKER_API_KEY"] == "abc"


def test_mask_hides_secrets_only():
    assert envfile.mask("WORKER_API_KEY", "Zklasjiow") == "Zkla*****"
    assert envfile.mask("LOG_LEVEL", "INFO") == "INFO"


def test_status_file_round_trip(tmp_path):
    path = tmp_path / "state" / "status.json"
    status = StatusFile(path, worker_id="w1")
    status.update(state="connected")
    status.bump("jobs_ok")
    status.bump("jobs_ok")
    data = read_status(path)
    assert data["state"] == "connected"
    assert data["jobs_ok"] == 2
    assert data["pid"] == os.getpid()


def test_read_status_ignores_dead_process(tmp_path):
    path = tmp_path / "status.json"
    path.write_text(json.dumps({"pid": 2**22 + 1, "state": "connected"}))
    assert read_status(path) is None


def test_bare_assignment_runs_set(tmp_path, monkeypatch, capsys):
    env = tmp_path / ".env"
    example = tmp_path / ".env.example"
    example.write_text("SERVER_WS_URL=\nWORKER_API_KEY=\n")
    monkeypatch.setattr(manage, "ENV_FILE", env)
    monkeypatch.setattr(manage, "ENV_EXAMPLE_FILE", example)
    monkeypatch.setattr(manage.service, "state", lambda: ("inactive", "not installed"))
    monkeypatch.setattr(manage.service, "is_installed", lambda: False)

    code = manage.main(["api_key=", "Zklasjiow", "server_address=https://h.io:20202"])

    assert code == 0
    values = envfile.read_env(env)
    assert values["WORKER_API_KEY"] == "Zklasjiow"
    assert values["SERVER_WS_URL"] == "wss://h.io:20202/ws/worker"
    assert "Zklasjiow" not in capsys.readouterr().out


def test_memory_info_and_checks(tmp_path):
    from worker_shell import containers, health

    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal:  2048000 kB\nMemFree: 1 kB\nMemAvailable:  102400 kB\n")
    assert health.memory_info(meminfo) == {"total_mb": 2000, "available_mb": 100}

    config = health.config_info({"SERVER_WS_URL": "x"}, {"SERVER_WS_URL": "y"})
    assert config["missing"] == ["WORKER_API_KEY"]
    assert config["pending_restart"] == ["SERVER_WS_URL"]
    system = {
        "disk_free_gb": 10.0,
        "disk_total_gb": 20.0,
        "memory_total_mb": 2000,
        "memory_available_mb": 100,
    }
    engine = {"available": True, "server_version": "27", "compose_version": "2", "error": ""}
    checks = health.build_checks(
        config=config,
        system=system,
        docker=engine,
        stack=containers.StackState("running", []),
        api_up={"firecrawl": True},
    )
    assert {c.name for c in checks if not c.ok} == {"config", "config_applied", "memory"}


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, False),
        ({"INVOCATION_ID": "abc"}, True),
        ({"WORKER_RESTART_ON_EXIT": "true"}, True),
        ({"WORKER_RESTART_ON_EXIT": "false"}, False),
    ],
)
def test_restarts_on_exit(monkeypatch, env, expected):
    from worker_shell import service

    monkeypatch.delenv("INVOCATION_ID", raising=False)
    monkeypatch.delenv("WORKER_RESTART_ON_EXIT", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    assert service.restarts_on_exit() is expected


def test_read_effective_puts_env_vars_over_env_file(tmp_path, monkeypatch):
    from worker_shell import health

    env = tmp_path / ".env"
    env.write_text("WORKER_API_KEY=\nLOG_LEVEL=INFO\n")
    example = tmp_path / ".env.example"
    example.write_text("WORKER_API_KEY=\nQUEUE_CONCURRENCY=4\n")
    monkeypatch.setenv("WORKER_API_KEY", "envkey")
    monkeypatch.setenv("QUEUE_CONCURRENCY", "8")
    monkeypatch.setenv("UNRELATED_VAR", "x")

    values = envfile.read_effective(env, example)

    assert values == {"WORKER_API_KEY": "envkey", "LOG_LEVEL": "INFO", "QUEUE_CONCURRENCY": "8"}
    assert health.config_info(values)["missing"] == []
    assert envfile.env_overrides(["WORKER_API_KEY", "LOG_LEVEL"]) == ["WORKER_API_KEY"]


def test_set_warns_when_env_var_overrides(tmp_path, monkeypatch, capsys):
    env = tmp_path / ".env"
    example = tmp_path / ".env.example"
    example.write_text("SERVER_WS_URL=\nWORKER_API_KEY=\n")
    monkeypatch.setattr(manage, "ENV_FILE", env)
    monkeypatch.setattr(manage, "ENV_EXAMPLE_FILE", example)
    monkeypatch.setattr(manage.service, "state", lambda: ("inactive", "not installed"))
    monkeypatch.setattr(manage.service, "is_installed", lambda: False)
    monkeypatch.setenv("WORKER_API_KEY", "envkey")

    assert manage.main(["set", "api_key=filekey"]) == 0

    assert "warning: env var WORKER_API_KEY overrides" in capsys.readouterr().out
    assert envfile.read_env(env)["WORKER_API_KEY"] == "filekey"


def test_proxy_setting_writes_every_key(tmp_path):
    updates = envfile.resolve("proxy", "http://us%24er:p%40s%23$x@gw.example.com:8000", set())
    assert updates == {
        "PROXY_URL": "http://us%24er:p%40s%23%24x@gw.example.com:8000",
        "PROXY_SERVER": "http://gw.example.com:8000",
        "PROXY_USERNAME": "us$er",
        "PROXY_PASSWORD": "p@s#$x",
    }
    env = tmp_path / ".env"
    envfile.write_env(env, updates)
    assert "PROXY_PASSWORD='p@s#$x'" in env.read_text()
    assert envfile.read_env(env) == updates


def test_proxy_setting_clears_every_key():
    assert envfile.resolve("PROXY_URL", "", {"PROXY_URL"}) == dict.fromkeys(envfile.PROXY_KEYS, "")


@pytest.mark.parametrize(
    "value",
    [
        "socks5://u:hunter2@h:1",
        "http://u:hunter2@h",
        "http://u:hunter2@h:99999",
        "http://u:hunter2@h:80/path",
        "http://u:hunter2%27@h:80",
        "http://:hunter2@h:80",
    ],
)
def test_proxy_setting_rejects_bad_address_without_the_password(value):
    with pytest.raises(envfile.SettingError) as error:
        envfile.resolve("proxy", value, set())
    assert "hunter2" not in str(error.value)
