import asyncio
import threading
import time

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketDenialResponse
from starlette.websockets import WebSocketDisconnect

import server
from db import create_api_key, create_firecrawl_key, create_user
from server import app
from tests.fake_firecrawl import page_reply
from utils import hash_password, hash_token
from utils import worker_hub as hub_module
from utils.worker_hub import worker_hub

CLIENT_KEY = "sc_client_test_key"
WORKER_KEY = "sf_worker_test_key"
BODY = {"url": "https://example.com", "formats": ["markdown"]}


@pytest.fixture
def client(db_session):
    create_api_key(db_session, "pda", "client", hash_token(CLIENT_KEY), "sc_client")
    create_api_key(db_session, "home", "worker", hash_token(WORKER_KEY), "sf_worker")
    create_firecrawl_key(db_session, "a", "fc-a")
    create_user(db_session, "admin", hash_password("admin-pass"))
    with TestClient(app) as test_client:
        test_client.post(
            "/auth/login", json={"username": "admin", "password": "admin-pass"}
        )
        yield test_client


def connect(client, key=WORKER_KEY, version="3"):
    return client.websocket_connect(
        "/ws/worker",
        headers={"Authorization": f"Bearer {key}", "X-Protocol-Version": version},
    )


def hello(ws, name, concurrency=1, queued=0):
    """Send hello and wait until the hub holds the worker."""
    ws.send_json(
        {
            "type": "hello",
            "version": 3,
            "worker_id": name,
            "queue_capacity": 10,
            "concurrency": concurrency,
            "queued": queued,
        }
    )
    wait_for(lambda: name in {c.name for c in worker_hub._workers.values()})


def wait_for(condition, seconds=5):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "condition never held"
        time.sleep(0.01)


def workers(client) -> dict:
    return {w["name"]: w for w in client.get("/admin/workers").json()}


def scrape_async(client, body=BODY, path="scrape") -> tuple[threading.Thread, dict]:
    """POST /firecrawl/<path> on a thread, so the test can answer as the worker."""
    out = {}

    def run():
        out["response"] = client.post(
            f"/firecrawl/{path}",
            json=body,
            headers={"Authorization": f"Bearer {CLIENT_KEY}"},
        )

    thread = threading.Thread(target=run)
    thread.start()
    return thread, out


def finish(thread, out) -> dict:
    thread.join(10)
    assert not thread.is_alive(), "scrape never returned"
    return out["response"].json()


def result(fetch, success=True, markdown="# From the worker", error=None):
    return {
        "type": "fetch_result",
        "version": 3,
        "job_id": fetch["job_id"],
        "success": success,
        "status_code": 200 if success else 500,
        "data": {"markdown": markdown} if success else None,
        "error": error,
        "duration_ms": 5,
    }


def pending(name) -> int:
    """Jobs the hub sent this worker and still waits on."""
    conns = [c for c in worker_hub._workers.values() if c.name == name]
    return len(conns[0].pending) if conns else 0


def calls(client) -> list[dict]:
    return client.get("/admin/firecrawl-calls").json()["calls"]


def stats(client) -> dict:
    return client.get("/admin/stats", params={"minutes": 60}).json()


def active(client) -> list[dict]:
    """Queued and running calls, from their database rows."""
    return client.get("/admin/firecrawl-calls", params={"active": True}).json()["calls"]


def test_handshake_needs_worker_key_and_version_3(client):
    for key, version, status in (
        (CLIENT_KEY, "3", 401),
        ("sf_wrong", "3", 401),
        (WORKER_KEY, "2", 400),
    ):
        with pytest.raises(WebSocketDenialResponse) as denied:
            with connect(client, key, version):
                pass
        assert denied.value.status_code == status

    with connect(client) as ws:
        ws.send_json({"type": "hello", "version": 1, "worker_id": "old"})
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
        assert closed.value.code == 1008


def test_worker_shows_online_until_it_disconnects(client):
    with connect(client) as ws:
        hello(ws, "home-pc", concurrency=4)
        worker = workers(client)["home-pc"]
        assert (worker["online"], worker["concurrency"], worker["key"]) == (
            True,
            4,
            "home",
        )
    wait_for(lambda: not workers(client)["home-pc"]["online"])


def test_worker_serves_scrape_before_the_pool(client, fake_firecrawl):
    with connect(client) as ws:
        hello(ws, "home-pc")
        thread, out = scrape_async(client)
        fetch = ws.receive_json()
        assert (fetch["type"], fetch["version"], fetch["url"], fetch["options"]) == (
            "fetch",
            3,
            "https://example.com",
            {"formats": ["markdown"], "onlyMainContent": True},
        )
        ws.send_json(result(fetch))
        reply = finish(thread, out)

        # A format self-hosted cannot run skips the worker
        fake_firecrawl.replies["fc-a"] = page_reply("# From the API")
        skipped = finish(*scrape_async(client, {**BODY, "formats": ["screenshot"]}))

    assert (reply["served_by"], reply["data"]["markdown"]) == (
        "worker",
        "# From the worker",
    )
    assert skipped["served_by"] == "firecrawl_api"
    assert len(fake_firecrawl.requests) == 1
    call = calls(client)[1]
    assert (call["served_by"], call["worker"], call["firecrawl_keys"]) == (
        "worker",
        "home-pc",
        [],
    )
    assert workers(client)["home-pc"]["jobs_completed"] == 1


def test_worker_serves_map(client, fake_firecrawl):
    with connect(client) as ws:
        hello(ws, "home-pc")
        thread, out = scrape_async(client, {"url": "https://example.com"}, "map")
        job = ws.receive_json()
        assert (job["type"], job["url"]) == ("map", "https://example.com")
        links = [{"url": "https://example.com/a", "title": "A"}]
        ws.send_json({**result(job), "type": "map_result", "data": {"links": links}})
        reply = finish(thread, out)

    assert reply["served_by"] == "worker"
    assert reply["data"]["links"][0]["url"] == "https://example.com/a"
    assert not fake_firecrawl.requests


def test_worker_failure_falls_back_to_pool(client, fake_firecrawl):
    fake_firecrawl.replies["fc-a"] = page_reply("# From the API")
    with connect(client) as ws:
        hello(ws, "home-pc")
        thread, out = scrape_async(client)
        ws.send_json(result(ws.receive_json(), success=False, error="Crashed"))
        reply = finish(thread, out)

    assert (reply["served_by"], reply["data"]["markdown"]) == (
        "firecrawl_api",
        "# From the API",
    )
    call = calls(client)[0]
    assert (call["worker"], call["worker_error"]) == (
        "home-pc",
        "home-pc: failed HTTP 500: Crashed",
    )
    # 1 worker try, then 1 pool key: 1 retry
    assert (call["retries"], call["failed_workers"]) == (1, ["home-pc"])
    worker = workers(client)["home-pc"]
    assert (worker["jobs_failed"], worker["last_error"]) == (1, "HTTP 500: Crashed")
    summary = stats(client)
    assert (summary["processed"], summary["passed"], summary["retries"]) == (1, 1, 1)
    assert summary["served_by"]["firecrawl_api"] == {"passed": 1, "failed": 0}
    tried = summary["workers"][0]
    assert (tried["name"], tried["passed"], tried["failed"]) == ("home-pc", 0, 1)
    # Queue time and process time split the call's duration
    bucket = next(b for b in summary["series"] if b["passed"])
    assert (bucket["queued_ms_avg"], bucket["process_ms_avg"]) == (
        call["queued_ms"],
        call["duration_ms"] - call["queued_ms"],
    )
    short = client.get("/admin/stats", params={"minutes": 10}).json()
    assert (short["bucket_minutes"], short["processed"]) == (1, 1)
    # Status counts: under its client, its last server, and its pool key
    for counts in (summary["counts"], client.get("/admin/call-counts").json()):
        done = {"queued": 0, "running": 0, "completed": 1, "failed": 0, "total": 1}
        [by_client] = counts["clients"]
        assert (by_client["name"], {k: by_client[k] for k in done}) == ("pda", done)
        assert [(r["kind"], r["name"], r["completed"]) for r in counts["servers"]] == [
            ("firecrawl_api", None, 1)
        ]
        assert [(k["name"], k["completed"]) for k in counts["firecrawl_keys"]] == [
            ("a", 1)
        ]


def test_busy_worker_queues_scrape_until_a_slot_frees(client, fake_firecrawl):
    with connect(client) as ws:
        hello(ws, "home-pc", concurrency=1)
        first = scrape_async(client)
        first_fetch = ws.receive_json()
        second = scrape_async(client)
        wait_for(lambda: len(worker_hub._queue) == 1)
        assert pending("home-pc") == 1
        # Both rows are in the database before either call ends
        wait_for(lambda: [c["status"] for c in active(client)] == ["running", "queued"])
        rows = active(client)
        assert [(c["stage"], c["worker"]) for c in rows] == [
            ("worker", "home-pc"),
            ("worker", None),
        ]
        # The worker's job id is the call's row id
        assert first_fetch["job_id"] == str(rows[0]["id"])
        time.sleep(0.05)

        ws.send_json(result(first_fetch, markdown="# First"))
        ws.send_json(result(ws.receive_json(), markdown="# Second"))
        replies = [finish(*first), finish(*second)]

    assert [r["data"]["markdown"] for r in replies] == ["# First", "# Second"]
    assert fake_firecrawl.requests == []
    assert active(client) == []
    ended = {c["id"]: c for c in calls(client)}
    assert [ended[c["id"]]["status"] for c in rows] == ["completed", "completed"]
    assert ended[rows[1]["id"]]["queued_ms"] >= 50


def test_failed_job_moves_to_the_next_worker_then_cooldown(
    client, fake_firecrawl, monkeypatch
):
    monkeypatch.setattr(hub_module, "WORKER_MAX_FAILURES", 1)
    with connect(client) as a, connect(client) as b:
        hello(a, "a", concurrency=2)
        hello(b, "b", concurrency=2)

        # Round robin: 2 scrapes at once land on different workers
        jobs = [scrape_async(client), scrape_async(client)]
        wait_for(lambda: pending("a") == 1 and pending("b") == 1)
        a.send_json(result(a.receive_json(), success=False, error="Down"))

        # While it runs on b, its row holds a's failed try
        def moved_row():
            rows = active(client)
            return [c for c in rows if c["worker_attempts"] and c["worker"] == "b"]

        wait_for(moved_row)
        row = moved_row()[0]
        assert (row["status"], row["retries"]) == ("running", 1)
        tries = row["worker_attempts"]
        assert [(t["name"], t["outcome"]) for t in tries] == [("a", "failed")]
        # a's job moves to b; b serves both
        for _ in jobs:
            b.send_json(result(b.receive_json()))
        assert [finish(*job)["served_by"] for job in jobs] == ["worker", "worker"]
        assert fake_firecrawl.requests == []
        moved = [c for c in calls(client) if c["worker_error"]]
        assert [(c["worker"], c["worker_error"]) for c in moved] == [
            ("b", "a: failed HTTP 500: Down")
        ]
        attempts = moved[0]["worker_attempts"]
        assert [(a["name"], a["outcome"]) for a in attempts] == [
            ("a", "failed"),
            ("b", "ok"),
        ]

        # a sits in cooldown, so both next scrapes go to b
        jobs = [scrape_async(client), scrape_async(client)]
        wait_for(lambda: pending("b") == 2)
        assert pending("a") == 0
        for _ in jobs:
            b.send_json(result(b.receive_json()))
        assert [finish(*job)["served_by"] for job in jobs] == ["worker", "worker"]

    def page(**params) -> dict:
        return client.get("/admin/firecrawl-calls", params=params).json()

    # Filters combine; worker matches a worker that only failed the call
    found = page(worker="a", status=["completed", "failed"], q="EXAMPLE.com")
    assert (found["total"], found["calls"][0]["worker"]) == (1, "b")
    last = page(limit=3, offset=3)
    assert (last["total"], len(last["calls"])) == (4, 1)
    # q is plain text, not a LIKE pattern
    assert page(q="%")["total"] == 0


def test_queued_scrapes_go_to_the_pool_when_the_last_worker_leaves(
    client, fake_firecrawl
):
    fake_firecrawl.replies["fc-a"] = page_reply("# From the API")
    with connect(client) as ws:
        hello(ws, "home-pc", concurrency=1)
        running = scrape_async(client)
        ws.receive_json()
        queued = scrape_async(client)
        wait_for(lambda: len(worker_hub._queue) == 1)

    replies = [finish(*running), finish(*queued)]
    assert [r["served_by"] for r in replies] == ["firecrawl_api", "firecrawl_api"]
    errors = [c["worker_error"] for c in calls(client)]
    assert any(e and "disconnected" in e for e in errors)


def test_timeout_falls_back_and_the_late_result_frees_the_slot(
    client, fake_firecrawl, monkeypatch
):
    monkeypatch.setattr(server, "http_timeout_seconds", lambda body: 0.3)
    fake_firecrawl.replies["fc-a"] = page_reply("# From the API")
    with connect(client) as ws:
        hello(ws, "home-pc", concurrency=1)
        thread, out = scrape_async(client)
        late = ws.receive_json()
        assert finish(thread, out)["served_by"] == "firecrawl_api"
        conn = next(iter(worker_hub._workers.values()))
        assert conn.free_slots() == 0

        ws.send_json(result(late))
        wait_for(lambda: conn.free_slots() == 1)
        thread, out = scrape_async(client)
        ws.send_json(result(ws.receive_json()))
        assert finish(thread, out)["served_by"] == "worker"


def test_admin_sees_live_state_and_acts_on_queued_jobs(client, fake_firecrawl):
    fake_firecrawl.replies["fc-a"] = page_reply("# From the API")
    with connect(client) as ws:
        hello(ws, "home-pc", concurrency=1)
        running = scrape_async(client)
        running_fetch = ws.receive_json()
        to_cancel = scrape_async(client)
        to_cloud = scrape_async(client)
        wait_for(lambda: len(worker_hub._queue) == 2)

        assert workers(client)["home-pc"]["status"] == "busy"
        jobs = client.get("/admin/worker-jobs").json()
        assert [(j["status"], j["worker"]) for j in jobs] == [
            ("running", "home-pc"),
            ("queued", None),
            ("queued", None),
        ]
        # Only a queued job takes an action
        assert (
            client.post(f"/admin/worker-jobs/{jobs[0]['id']}/cancel").status_code == 404
        )

        # Queue order follows the threads' arrival, so match jobs by their reply
        assert (
            client.post(f"/admin/worker-jobs/{jobs[1]['id']}/cancel").status_code == 204
        )
        response = client.post(f"/admin/worker-jobs/{jobs[2]['id']}/send-to-cloud")
        assert response.status_code == 204
        replies = sorted(
            (finish(*to_cancel), finish(*to_cloud)), key=lambda r: r["success"]
        )
        assert replies[0]["error"]["code"] == "job_cancelled"
        assert replies[1]["served_by"] == "firecrawl_api"
        assert len(worker_hub._queue) == 0
        ws.send_json(result(running_fetch))
        assert finish(*running)["served_by"] == "worker"
        assert workers(client)["home-pc"]["status"] == "ready"
    assert workers(client)["home-pc"]["status"] == "offline"


def status_reply(msg, api_up=True):
    return {
        "type": "worker_status_result",
        "version": 3,
        "request_id": msg["request_id"],
        "success": True,
        "reason": None,
        "error": None,
        "duration_ms": 3,
        "healthy": api_up,
        "firecrawl": {"url": "http://localhost:3002", "api_up": api_up},
    }


def heartbeat(ws, api_up=True, answer=True):
    """Run 1 heartbeat on the only worker and answer it as the worker."""
    conn = next(iter(worker_hub._workers.values()))
    done = asyncio.run_coroutine_threadsafe(worker_hub._check(conn), worker_hub.loop)
    msg = ws.receive_json()
    assert msg["type"] == "worker_status"
    if answer:
        ws.send_json(status_reply(msg, api_up))
    done.result(5)


def test_heartbeat_keeps_a_down_worker_out_until_it_recovers(
    client, fake_firecrawl, monkeypatch
):
    monkeypatch.setattr(hub_module, "WORKER_HEARTBEAT_SECONDS", 100)
    monkeypatch.setattr(hub_module, "WORKER_HEARTBEAT_TIMEOUT_SECONDS", 0.2)
    fake_firecrawl.replies["fc-a"] = page_reply("# From the API")
    with connect(client) as ws:
        hello(ws, "home-pc")
        # The check on connect finds Firecrawl down
        msg = ws.receive_json()
        assert msg["type"] == "worker_status"
        ws.send_json(status_reply(msg, api_up=False))
        wait_for(lambda: workers(client)["home-pc"]["status"] == "unhealthy")
        assert workers(client)["home-pc"]["health_error"] == "Firecrawl API is down"
        # Its only worker is down, so the scrape goes to the pool
        assert finish(*scrape_async(client))["served_by"] == "firecrawl_api"

        heartbeat(ws)
        worker = workers(client)["home-pc"]
        assert (worker["status"], worker["status_report"]["firecrawl"]["api_up"]) == (
            "ready",
            True,
        )
        thread, out = scrape_async(client)
        ws.send_json(result(ws.receive_json()))
        assert finish(thread, out)["served_by"] == "worker"

        heartbeat(ws, answer=False)
        worker = workers(client)["home-pc"]
        assert worker["status"] == "unhealthy"
        assert worker["health_error"].startswith("no worker_status reply")


def test_disabled_worker_gets_no_jobs_until_enabled(client, fake_firecrawl):
    fake_firecrawl.replies["fc-a"] = page_reply("# From the API")
    with connect(client) as ws:
        hello(ws, "home-pc")
        path = f"/admin/workers/{workers(client)['home-pc']['id']}"
        assert client.patch(path, json={"enabled": False}).json()["status"] == (
            "disabled"
        )
        assert finish(*scrape_async(client))["served_by"] == "firecrawl_api"

    # The setting stays across a reconnect
    with connect(client) as ws:
        hello(ws, "home-pc")
        assert workers(client)["home-pc"]["status"] == "disabled"
        assert client.patch(path, json={"enabled": True}).json()["enabled"] is True
        thread, out = scrape_async(client)
        ws.send_json(result(ws.receive_json()))
        assert finish(thread, out)["served_by"] == "worker"


def test_job_sent_to_a_worker_waits_for_that_worker(client, fake_firecrawl):
    with connect(client) as a, connect(client) as b:
        hello(a, "a")
        hello(b, "b")
        first, second = scrape_async(client), scrape_async(client)
        wait_for(lambda: pending("a") == 1 and pending("b") == 1)
        third = scrape_async(client)
        wait_for(lambda: len(worker_hub._queue) == 1)
        job = client.get("/admin/worker-jobs").json()[-1]
        ids = {name: w["id"] for name, w in workers(client).items()}
        send = f"/admin/worker-jobs/{job['id']}/send-to-worker"
        assert client.post(send, json={"worker_id": ids["a"]}).status_code == 204

        # b frees first, but the job waits for a
        b.send_json(result(b.receive_json()))
        a_first = a.receive_json()
        wait_for(lambda: pending("b") == 0)
        assert len(worker_hub._queue) == 1
        a.send_json(result(a_first))
        a.send_json(result(a.receive_json(), markdown="# Sent to a"))
        replies = [finish(*first), finish(*second), finish(*third)]

    assert "# Sent to a" in [r["data"]["markdown"] for r in replies]
    assert fake_firecrawl.requests == []
