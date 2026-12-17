import asyncio
import json

import httpx
from websockets.asyncio.server import serve

from worker_shell.app import make_job_handler
from worker_shell.connection import Outbox, ServerConnection
from worker_shell.firecrawl import FirecrawlClient
from worker_shell.queue_service import QueueService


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
            await ws.send(json.dumps({"type": "fetch", "version": 3, "job_id": job_id, "url": url}))
        await ws.send("garbage")
        await ws.send(json.dumps({"type": "fetch", "version": 3, "job_id": "z"}))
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
        queue = QueueService(make_job_handler(firecrawl, outbox), capacity=10, concurrency=2)
        conn = ServerConnection(f"ws://127.0.0.1:{port}", "key1", "w1", queue, outbox, 0.1, 1)
        queue.start()
        task = asyncio.create_task(conn.run_forever())
        await asyncio.wait_for(done.wait(), 5)
        task.cancel()
        await queue.stop()
        await firecrawl.aclose()

    assert headers["Authorization"] == "Bearer key1"
    assert received[0]["type"] == "hello" and received[0]["worker_id"] == "w1"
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
        await ws.send(json.dumps({"type": "worker_restart", "version": 3, "request_id": "r1"}))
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
            await ws.send(json.dumps({"version": 3, **job}))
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
        handle = make_job_handler(firecrawl, outbox)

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
