import json

import pytest

from worker_shell import protocol


def test_parse_map_job():
    job = protocol.parse_job(
        {
            "type": "map",
            "version": 4,
            "provider": "firecrawl",
            "job_id": "m",
            "url": "https://x.io",
            "options": {"limit": 5},
        }
    )
    assert (job.type, job.job_id, job.options) == ("map", "m", {"limit": 5})
    msg = json.loads(protocol.job_result("map", "m", True, 200, {"links": []}, None, 7))
    assert msg["type"] == "map_result" and msg["data"] == {"links": []}
    assert json.loads(protocol.job_rejected("map", "m", "queue_full"))["type"] == "map_rejected"


def test_parse_job_valid():
    msg = protocol.decode(
        json.dumps(
            {"type": "fetch", "version": 4, "provider": "crawl4ai", "job_id": "a", "url": "x"}
        )
    )
    job = protocol.parse_job(msg)
    assert job.job_id == "a" and job.url == "x" and job.options == {}
    assert job.provider == "crawl4ai"


@pytest.mark.parametrize(
    "msg",
    [
        {"type": "fetch", "version": 3, "provider": "firecrawl", "job_id": "a", "url": "u"},
        {"type": "fetch", "version": 4, "job_id": "a", "url": "u"},
        {"type": "fetch", "version": 4, "provider": "", "job_id": "a", "url": "u"},
        {"type": "fetch", "version": 4, "provider": "firecrawl", "url": "u"},
        {"type": "fetch", "version": 4, "provider": "firecrawl", "job_id": "a"},
        {
            "type": "fetch",
            "version": 4,
            "provider": "firecrawl",
            "job_id": "a",
            "url": "u",
            "options": [],
        },
        {"type": "map", "version": 4, "provider": "firecrawl", "url": "u"},
        {"type": "worker_status", "version": 4, "job_id": "a", "url": "u"},
    ],
)
def test_parse_job_invalid(msg):
    with pytest.raises(protocol.ProtocolError):
        protocol.parse_job(msg)


@pytest.mark.parametrize("raw", ["not json", "[]", '{"type": 1}'])
def test_decode_invalid(raw):
    with pytest.raises(protocol.ProtocolError):
        protocol.decode(raw)


def test_parse_control_defaults_and_fields():
    req = protocol.parse_control({"type": "docker_up", "version": 4, "request_id": "r1"})
    assert (req.request_id, req.pull, req.wait, req.timeout_seconds) == ("r1", False, True, 120)
    req = protocol.parse_control(
        {"type": "docker_logs", "version": 4, "request_id": "r2", "service": "redis", "tail": 5}
    )
    assert (req.service, req.tail) == ("redis", 5)


@pytest.mark.parametrize(
    "msg",
    [
        {"type": "docker_up", "version": 3, "request_id": "r"},
        {"type": "docker_up", "version": 4},
        {"type": "docker_up", "version": 4, "request_id": ""},
        {"type": "docker_up", "version": 4, "request_id": "r", "pull": "yes"},
        {"type": "docker_up", "version": 4, "request_id": "r", "timeout_seconds": 0},
        {"type": "docker_up", "version": 4, "request_id": "r", "timeout_seconds": True},
        {"type": "docker_logs", "version": 4, "request_id": "r", "tail": 0},
        {"type": "fetch", "version": 4, "request_id": "r"},
        {"type": "config_set", "version": 4, "request_id": "r"},
        {"type": "config_set", "version": 4, "request_id": "r", "settings": {}},
        {"type": "config_set", "version": 4, "request_id": "r", "settings": {"a": [1]}},
        {"type": "config_set", "version": 4, "request_id": "r", "settings": {"a": "x\ny"}},
        {"type": "worker_status", "version": 4, "request_id": "r", "scrape_url": "ftp://x"},
    ],
)
def test_parse_control_invalid(msg):
    with pytest.raises(protocol.ProtocolError):
        protocol.parse_control(msg)


def test_control_result_envelope():
    msg = json.loads(protocol.control_result("docker_down", "r1", success=True, duration_ms=5, x=1))
    assert msg == {
        "type": "docker_down_result",
        "version": 4,
        "request_id": "r1",
        "success": True,
        "reason": None,
        "error": None,
        "duration_ms": 5,
        "x": 1,
    }


def test_parse_config_set_converts_values():
    req = protocol.parse_control(
        {
            "type": "config_set",
            "version": 4,
            "request_id": "r",
            "settings": {"concurrency": 8, "flag": True, "name": "pc"},
            "restart": True,
        }
    )
    assert req.settings == {"concurrency": "8", "flag": "true", "name": "pc"}
    assert req.restart is True
