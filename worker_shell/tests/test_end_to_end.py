import asyncio
import json

import httpx
import pytest
from websockets.asyncio.server import serve

from worker_shell import protocol
from worker_shell.app import make_job_handler
from worker_shell.connection import Outbox, ServerConnection
from worker_shell.providers import Crawl4aiClient, FirecrawlClient
from worker_shell.providers.crawl4ai import trim_result
from worker_shell.queue_service import QueueService

FC = {"provider": "firecrawl"}


def fake_firecrawl(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    if request.url.path == "/v2/map":
        if "fail" in body["url"]:
            return httpx.Response(408, json={"success": False, "error": "Map timed out"})
        links = [{"url": f"{body['url']}/{i}", "title": f"t{i}"} for i in range(body["limit"])]
        return httpx.Response(200, json={"success": True, "links": links})
    if "fail" in body["url"]:
        return httpx.Response(500, json={"success": False, "error": "scrape failed"})
    return httpx.Response(200, json={"success": True, "data": {"markdown": body["url"]}})


async def test_fetch_round_trip():
    received: list[dict] = []
    headers: dict[str, str] = {}
    done = asyncio.Event()

    async def server(ws):
        headers["Authorization"] = ws.request.headers["Authorization"]
        received.append(json.loads(await ws.recv()))
        for job_id, url in [("ok", "https://a.io"), ("bad", "https://fail.io"), ("ok", "x")]:
            await ws.send(
                json.dumps({"type": "fetch", "version": 5, **FC, "job_id": job_id, "url": url})
            )
        await ws.send("garbage")
        await ws.send(json.dumps({"type": "fetch", "version": 5, **FC, "job_id": "z"}))
        while len(received) < 5:
            received.append(json.loads(await ws.recv()))
        done.set()
        await asyncio.sleep(1)

    async with serve(server, "127.0.0.1", 0) as srv:
        port = srv.sockets[0].getsockname()[1]
        firecrawl = FirecrawlClient(
            "http://fc", "/v2/scrape", 5, transport=httpx.MockTransport(fake_firecrawl)
        )
        outbox = Outbox()
        handler = make_job_handler({"firecrawl": firecrawl}, outbox)
        queue = QueueService(handler, capacity=10, concurrency=2)
        conn = ServerConnection(f"ws://127.0.0.1:{port}", "key1", "w1", queue, outbox, 0.1, 1)
        queue.start()
        task = asyncio.create_task(conn.run_forever())
        await asyncio.wait_for(done.wait(), 5)
        task.cancel()
        await queue.stop()
        await firecrawl.aclose()

    assert headers["Authorization"] == "Bearer key1"
    assert received[0]["type"] == "hello" and received[0]["worker_id"] == "w1"
    assert received[0]["providers"] == ["firecrawl"]
    by_kind = {(m["type"], m.get("job_id")): m for m in received[1:]}
    assert by_kind[("fetch_result", "ok")]["success"] is True
    assert by_kind[("fetch_result", "ok")]["data"] == {"markdown": "https://a.io"}
    assert by_kind[("fetch_result", "bad")]["error"] == "scrape failed"
    assert by_kind[("fetch_result", "bad")]["status_code"] == 500
    assert ("fetch_rejected", "z") in by_kind
    # Duplicate "ok" is rejected only while the first one is queued or running.
    assert len(received) == 5


async def test_worker_restart_sends_reply_then_exits(monkeypatch, tmp_path):
    from worker_shell import app
    from worker_shell.config import Settings

    received: list[dict] = []

    async def server(ws):
        received.append(json.loads(await ws.recv()))
        await ws.send(json.dumps({"type": "worker_restart", "version": 5, "request_id": "r1"}))
        received.append(json.loads(await ws.recv()))
        await ws.wait_closed()

    monkeypatch.setenv("INVOCATION_ID", "test")
    monkeypatch.setattr(app, "STATUS_FILE", tmp_path / "status.json")
    async with serve(server, "127.0.0.1", 0) as srv:
        port = srv.sockets[0].getsockname()[1]
        settings = Settings(
            _env_file=None,
            server_ws_url=f"ws://127.0.0.1:{port}",
            worker_api_key="k",
            worker_id="w1",
            firecrawl_url="http://127.0.0.1:9",
        )
        await asyncio.wait_for(app.run(settings), 5)

    assert received[1]["type"] == "worker_restart_result"
    assert received[1]["restarting"] is True


async def test_map_jobs_share_the_fetch_queue():
    received: list[dict] = []
    done = asyncio.Event()
    # Jobs wait until both rejections arrive, so f1 is still queued when its duplicate comes.
    gate = asyncio.Event()
    calls: list[str] = []

    def firecrawl_app(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return fake_firecrawl(request)

    async def server(ws):
        received.append(json.loads(await ws.recv()))
        jobs = [
            {"type": "map", "job_id": "m1", "url": "https://a.io", "options": {"limit": 2}},
            {"type": "fetch", "job_id": "f1", "url": "https://b.io"},
            {"type": "map", "job_id": "m2", "url": "https://fail.io", "options": {"limit": 1}},
            {"type": "map", "job_id": "f1", "url": "https://c.io", "options": {"limit": 1}},
            {"type": "map", "job_id": "bad"},
        ]
        for job in jobs:
            await ws.send(json.dumps({"version": 5, **FC, **job}))
        while len(received) < 6:
            received.append(json.loads(await ws.recv()))
            if sum(m["type"] == "map_rejected" for m in received) == 2:
                gate.set()
        done.set()
        await asyncio.sleep(1)

    async with serve(server, "127.0.0.1", 0) as srv:
        port = srv.sockets[0].getsockname()[1]
        firecrawl = FirecrawlClient(
            "http://fc", "/v2/scrape", 5, transport=httpx.MockTransport(firecrawl_app)
        )
        outbox = Outbox()
        handle = make_job_handler({"firecrawl": firecrawl}, outbox)

        async def gated(job):
            await gate.wait()
            await handle(job)

        # 1 consumer: jobs run in arrival order through the same queue.
        queue = QueueService(gated, capacity=10, concurrency=1)
        conn = ServerConnection(f"ws://127.0.0.1:{port}", "k", "w1", queue, outbox, 0.1, 1)
        queue.start()
        task = asyncio.create_task(conn.run_forever())
        await asyncio.wait_for(done.wait(), 5)
        task.cancel()
        await queue.stop()
        await firecrawl.aclose()

    by_key = {(m["type"], m.get("job_id")): m for m in received[1:]}
    assert by_key[("map_result", "m1")]["data"] == {
        "links": [
            {"url": "https://a.io/0", "title": "t0"},
            {"url": "https://a.io/1", "title": "t1"},
        ]
    }
    assert by_key[("fetch_result", "f1")]["success"] is True
    assert by_key[("map_result", "m2")]["error"] == "Map timed out"
    assert by_key[("map_result", "m2")]["status_code"] == 408
    # job_id dedupe spans fetch and map jobs.
    assert by_key[("map_rejected", "f1")]["reason"] == "duplicate"
    assert by_key[("map_rejected", "bad")]["reason"] == "invalid"
    assert calls == ["/v2/map", "/v2/scrape", "/v2/map"]


def fake_crawl4ai(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    url = body["urls"][0]
    if "refused" in url:
        return httpx.Response(400, json={"detail": "URL blocked"})
    if "fail" in url:
        result = {"url": url, "success": False, "error_message": "Page.goto: Timeout"}
    else:
        result = {"url": url, "success": True, "markdown": {"raw_markdown": url}}
    return httpx.Response(200, json={"success": True, "results": [result]})


async def test_crawl4ai_jobs_and_provider_checks():
    received: list[dict] = []
    done = asyncio.Event()
    bodies: list[dict] = []

    def crawl4ai_app(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        assert request.headers["Authorization"] == "Bearer tok"
        return fake_crawl4ai(request)

    async def server(ws):
        received.append(json.loads(await ws.recv()))
        c4 = {"type": "fetch", "provider": "crawl4ai"}
        jobs = [
            {**c4, "job_id": "c1", "url": "https://a.io", "options": {"crawler_config": {}}},
            {**c4, "job_id": "c2", "url": "https://fail.io"},
            {**c4, "job_id": "c3", "url": "https://refused.io"},
            {"type": "map", "provider": "crawl4ai", "job_id": "m1", "url": "https://a.io"},
            {"type": "fetch", "provider": "firecrawl", "job_id": "f1", "url": "https://a.io"},
            {"type": "fetch", "job_id": "f2", "url": "https://a.io"},
        ]
        for job in jobs:
            await ws.send(json.dumps({"version": 5, **job}))
        while len(received) < 7:
            received.append(json.loads(await ws.recv()))
        done.set()
        await asyncio.sleep(1)

    async with serve(server, "127.0.0.1", 0) as srv:
        port = srv.sockets[0].getsockname()[1]
        crawl4ai = Crawl4aiClient(
            "http://c4", 5, api_token="tok", transport=httpx.MockTransport(crawl4ai_app)
        )
        outbox = Outbox()
        queue = QueueService(
            make_job_handler({"crawl4ai": crawl4ai}, outbox), capacity=10, concurrency=1
        )
        conn = ServerConnection(
            f"ws://127.0.0.1:{port}", "k", "w1", queue, outbox, 0.1, 1, providers=["crawl4ai"]
        )
        queue.start()
        task = asyncio.create_task(conn.run_forever())
        await asyncio.wait_for(done.wait(), 5)
        task.cancel()
        await queue.stop()
        await crawl4ai.aclose()

    assert received[0]["providers"] == ["crawl4ai"]
    by_key = {(m["type"], m.get("job_id")): m for m in received[1:]}
    assert by_key[("fetch_result", "c1")]["data"]["markdown"] == {"raw_markdown": "https://a.io"}
    assert by_key[("fetch_result", "c2")]["error"] == "Page.goto: Timeout"
    assert by_key[("fetch_result", "c3")]["error"] == "URL blocked"
    assert by_key[("fetch_result", "c3")]["status_code"] == 400
    assert "does not run 'map'" in by_key[("map_rejected", "m1")]["detail"]
    assert "not enabled" in by_key[("fetch_rejected", "f1")]["detail"]
    assert "'provider'" in by_key[("fetch_rejected", "f2")]["detail"]
    # `options` pass through as the /crawl body; `urls` holds the job URL alone.
    assert bodies[0] == {"crawler_config": {}, "urls": ["https://a.io"]}


def test_crawl4ai_result_keeps_only_what_the_server_reads():
    trimmed = trim_result(
        {
            "url": "https://a.io",
            "success": True,
            "screenshot": "iVBORw0KGgo",
            "media": {"images": [{"src": "x"}]},
            "markdown": {"raw_markdown": "# A", "references_markdown": "refs"},
            "links": {"internal": [{"href": "https://a.io/b", "text": "B"}], "external": []},
        }
    )
    assert trimmed == {
        "url": "https://a.io",
        "success": True,
        "screenshot": "iVBORw0KGgo",
        "markdown": {"raw_markdown": "# A"},
        "links": {"internal": [{"href": "https://a.io/b"}], "external": []},
    }


@pytest.mark.parametrize(("limit", "fits"), [("1000", False), ("100000", True), (None, True)])
async def test_result_over_the_server_limit_becomes_an_error(limit, fits):
    received: list[dict] = []
    done = asyncio.Event()

    async def server(ws):
        await ws.recv()
        for _ in range(2):
            received.append(json.loads(await ws.recv()))
        done.set()

    def add_limit(connection, request, response):
        if limit:
            response.headers["X-Max-Message-Bytes"] = limit

    outbox = Outbox()
    for job_id, size in (("big", 5000), ("small", 5)):
        outbox.put(protocol.job_result("fetch", job_id, True, 200, {"html": "x" * size}, None, 1))
    queue = QueueService(make_job_handler({}, outbox), capacity=1, concurrency=1)
    async with serve(server, "127.0.0.1", 0, process_response=add_limit) as srv:
        port = srv.sockets[0].getsockname()[1]
        conn = ServerConnection(f"ws://127.0.0.1:{port}", "k", "w1", queue, outbox, 0.1, 1)
        task = asyncio.create_task(conn.run_forever())
        await asyncio.wait_for(done.wait(), 5)
        task.cancel()

    big, small = received
    assert (big["job_id"], big["success"], big["data"] is not None) == ("big", fits, fits)
    assert fits or "the server takes" in big["error"]
    assert small["success"] is True
