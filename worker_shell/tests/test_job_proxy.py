import asyncio
import json
import socket
import sys

import pytest

from worker_shell import protocol
from worker_shell.app import make_job_handler
from worker_shell.connection import Outbox, ServerConnection
from worker_shell.providers import Crawl4aiClient
from worker_shell.proxies import JobProxy, ProxyError, dial_url, is_public
from worker_shell.queue_service import QueueService

URL = "http://cust:p%40ss@gate.example.com:8000"
MSG = {"type": "fetch", "version": 7, "provider": "crawl4ai", "job_id": "a", "url": "https://a.io"}
RESULT = {"success": True, "status_code": 200, "html": "<p>"}


def resolve_to(monkeypatch, *ips):
    async def getaddrinfo(self, host, port, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in ips]

    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", getaddrinfo)


def test_job_carries_its_proxy():
    assert protocol.parse_job(MSG).proxy is None
    job = protocol.parse_job({**MSG, "proxy": {"url": URL, "allow_private": True}})
    assert job.proxy == JobProxy(URL, True)
    assert protocol.parse_job({**MSG, "proxy": {"url": URL}}).proxy.allow_private is False
    assert "p%40ss" not in repr(job)


@pytest.mark.parametrize(
    "proxy",
    [
        URL,
        {},
        {"url": "https://u:secret@h:1"},
        {"url": "http://u:secret@h"},
        {"url": "http://u:secret@h:x"},
        {"url": URL, "allow_private": "yes"},
    ],
)
def test_bad_proxy_is_refused_without_its_login(proxy):
    with pytest.raises(protocol.ProtocolError) as exc:
        protocol.parse_job({**MSG, "proxy": proxy})
    assert "secret" not in str(exc.value)


@pytest.mark.parametrize(
    ("ip", "public"),
    [
        ("8.8.8.8", True),
        ("2606:4700::1", True),
        ("10.0.0.5", False),
        ("127.0.0.1", False),
        ("169.254.169.254", False),
        ("100.64.0.1", False),
        ("224.0.0.1", False),
        ("::1", False),
        ("::ffff:10.0.0.5", False),
        ("64:ff9b::a00:5", False),
        ("2002:a00:5::", False),
    ],
)
def test_public_addresses(ip, public):
    assert is_public(ip) is public


async def test_public_proxy_is_dialed_by_its_checked_ip(monkeypatch):
    resolve_to(monkeypatch, "8.8.8.8")
    assert await dial_url(JobProxy(URL)) == "http://cust:p%40ss@8.8.8.8:8000"
    # 1 private address is enough to refuse it
    resolve_to(monkeypatch, "8.8.8.8", "10.0.0.5")
    with pytest.raises(ProxyError, match="public address"):
        await dial_url(JobProxy(URL))
    assert await dial_url(JobProxy(URL, allow_private=True)) == URL


async def run_with_proxy(tmp_path, body, job_type="fetch", options=None):
    """`body` stands in for `docker compose exec`."""
    script = tmp_path / "exec.py"
    script.write_text(f"import json, sys\n{body}\n")
    client = Crawl4aiClient("http://c4", 30, exec_cmd=[sys.executable, str(script)])
    try:
        return await client.run_with_proxy(
            job_type, "https://a.io", options or {}, JobProxy(URL, True)
        )
    finally:
        await client.aclose()


@pytest.mark.parametrize("job_type", ["fetch", "map"])
async def test_scripts_get_the_proxy_on_stdin_not_in_argv(tmp_path, job_type):
    seen = tmp_path / "seen.json"
    await run_with_proxy(
        tmp_path,
        "import os\n"
        "first = sys.stdin.readline()\n"
        "exec(first)\n"
        "seen = {'argv': sys.argv, 'proxy': os.environ['CRAWL4AI_UPSTREAM_PROXY']}\n"
        f"open({str(seen)!r}, 'w').write(json.dumps(seen))",
        job_type,
    )
    got = json.loads(seen.read_text())
    assert got["proxy"] == URL
    assert "p%40ss" not in str(got["argv"])


async def test_scrape_result_is_read_like_the_http_reply(tmp_path):
    def reply(result, status=200):
        body = {"success": True, "results": [result]}
        return f"print({json.dumps(json.dumps({'status_code': status, 'body': body}))})"

    outcome = await run_with_proxy(tmp_path, reply({**RESULT, "media": {"images": []}}))
    assert outcome.success and outcome.data["html"] == "<p>" and "media" not in outcome.data

    outcome = await run_with_proxy(tmp_path, reply({**RESULT, "status_code": 407}))
    assert not outcome.success and "refused the login" in outcome.error

    failed = {"success": False, "error_message": "net::ERR_TUNNEL_CONNECTION_FAILED"}
    outcome = await run_with_proxy(tmp_path, reply(failed))
    assert "refused the connection" in outcome.error


async def test_errors_hide_the_login(tmp_path):
    text = "cannot dial http://cust:p%40ss@gate with p@ss"
    outcome = await run_with_proxy(tmp_path, f"sys.exit({text!r})")
    assert outcome.error == "cannot dial http://***@gate with ***"


async def test_handler_and_connection_route_the_proxy():
    outbox = Outbox()
    job = protocol.parse_job({**MSG, "proxy": {"url": "http://u:p@127.0.0.1:1"}})
    client = Crawl4aiClient("http://c4", 1)
    await make_job_handler({"crawl4ai": client}, outbox)(job)
    await client.aclose()
    assert "public address" in json.loads(await outbox.peek())["error"]
    outbox.pop()

    # Firecrawl reads its proxy from the container env only
    queue = QueueService(handler=None, capacity=1, concurrency=1)
    conn = ServerConnection("ws://x", "k", "w", queue, outbox, 1, 1, providers=["firecrawl"])
    conn._handle(json.dumps({**MSG, "provider": "firecrawl", "proxy": {"url": URL}}))
    refused = json.loads(await outbox.peek())
    assert refused["type"] == "fetch_rejected" and refused["reason"] == "invalid"
    assert "takes no proxy" in refused["detail"]
