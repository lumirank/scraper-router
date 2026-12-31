import asyncio
import threading
import time

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketDenialResponse
from starlette.websockets import WebSocketDisconnect

from app import app
from repos import create_api_key, create_provider_key, create_user
from services import routing, worker_runner
from services import worker_hub as hub_module
from services.worker_hub import worker_hub
from tests.fake_firecrawl import page_reply
from utils import hash_password, hash_token

CLIENT_KEY = "sc_client_test_key"
WORKER_KEY = "sf_worker_test_key"
BODY = {"url": "https://example.com", "formats": ["markdown"]}


@pytest.fixture
def client(db_session):
    create_api_key(db_session, "pda", "client", hash_token(CLIENT_KEY), "sc_client")
    create_api_key(db_session, "home", "worker", hash_token(WORKER_KEY), "sf_worker")
    create_provider_key(db_session, "firecrawl_cloud", "a", "fc-a")
    create_user(db_session, "admin", hash_password("admin-pass"))
    with TestClient(app) as test_client:
        test_client.post(
            "/auth/login", json={"username": "admin", "password": "admin-pass"}
        )
        yield test_client


def connect(client, key=WORKER_KEY, version="7"):
    return client.websocket_connect(
        "/ws/worker",
        headers={"Authorization": f"Bearer {key}", "X-Protocol-Version": version},
    )


def hello(ws, name, concurrency=1, queued=0, providers=("firecrawl",)):
    """Send hello and wait until the hub holds the worker."""
    ws.send_json(
        {
            "type": "hello",
            "version": 7,
            "worker_id": name,
            "queue_capacity": 10,
            "concurrency": concurrency,
            "queued": queued,
            "providers": list(providers),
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
    """POST /<path> on a thread, so the test can answer as the worker."""
    out = {}

    def run():
        out["response"] = client.post(
            f"/{path}",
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
        "version": 7,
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
    return client.get("/admin/calls").json()["calls"]


def stats(client) -> dict:
    return client.get("/admin/stats", params={"minutes": 60}).json()


def active(client) -> list[dict]:
    """Queued and running calls, from their database rows."""
    return client.get("/admin/calls", params={"active": True}).json()["calls"]


def test_handshake_needs_worker_key_and_version_7(client):
    for key, version, status in (
        (CLIENT_KEY, "7", 401),
        ("sf_wrong", "7", 401),
        (WORKER_KEY, "6", 400),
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
        assert (
            fetch["type"],
            fetch["version"],
            fetch["provider"],
            fetch["url"],
            fetch["options"],
        ) == (
            "fetch",
            7,
            "firecrawl",
            "https://example.com",
            {"formats": ["markdown"], "onlyMainContent": True, "maxAge": 0},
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
    assert skipped["served_by"] == "cloud_api"
    assert len(fake_firecrawl.requests) == 1
    call = calls(client)[1]
    assert (call["served_by"], call["worker"], call["provider_keys"]) == (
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
        "cloud_api",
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
    assert summary["served_by"]["cloud_api"] == {"passed": 1, "failed": 0}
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
            ("cloud_api", None, 1)
        ]
        assert [(k["name"], k["completed"]) for k in counts["provider_keys"]] == [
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
        return client.get("/admin/calls", params=params).json()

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
    assert [r["served_by"] for r in replies] == ["cloud_api", "cloud_api"]
    errors = [c["worker_error"] for c in calls(client)]
    assert any(e and "disconnected" in e for e in errors)


def test_timeout_falls_back_and_the_late_result_frees_the_slot(
    client, fake_firecrawl, monkeypatch
):
    monkeypatch.setattr(worker_runner, "http_timeout_seconds", lambda body: 0.3)
    fake_firecrawl.replies["fc-a"] = page_reply("# From the API")
    with connect(client) as ws:
        hello(ws, "home-pc", concurrency=1)
        thread, out = scrape_async(client)
        late = ws.receive_json()
        assert finish(thread, out)["served_by"] == "cloud_api"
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
        assert replies[1]["served_by"] == "cloud_api"
        assert len(worker_hub._queue) == 0
        ws.send_json(result(running_fetch))
        assert finish(*running)["served_by"] == "worker"
        assert workers(client)["home-pc"]["status"] == "ready"
    assert workers(client)["home-pc"]["status"] == "offline"


def status_reply(msg, api_up=True, crawl4ai_up=None):
    providers = {"firecrawl": {"url": "http://localhost:3002", "api_up": api_up}}
    if crawl4ai_up is not None:
        providers["crawl4ai"] = {"url": "http://localhost:11235", "api_up": crawl4ai_up}
    return {
        "type": "worker_status_result",
        "version": 7,
        "request_id": msg["request_id"],
        "success": True,
        "reason": None,
        "error": None,
        "duration_ms": 3,
        "healthy": api_up,
        "providers": providers,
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
        assert workers(client)["home-pc"]["health_error"] == "firecrawl API is down"
        # Its only worker is down, so the scrape goes to the pool
        assert finish(*scrape_async(client))["served_by"] == "cloud_api"

        heartbeat(ws)
        worker = workers(client)["home-pc"]
        report = worker["status_report"]
        assert (worker["status"], report["providers"]["firecrawl"]["api_up"]) == (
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
        assert finish(*scrape_async(client))["served_by"] == "cloud_api"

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


C4_BODY = {"url": "https://example.com", "providers": "crawl4ai"}


def crawl4ai_result(job, success=True):
    """A fetch_result as a Crawl4AI worker sends it: data is 1 /crawl result."""
    data = {
        "url": job["url"],
        "success": True,
        "markdown": {"raw_markdown": "# From Crawl4AI", "fit_markdown": ""},
        "html": "<html>raw</html>",
        "cleaned_html": "<html>clean</html>",
        "links": {"internal": [{"href": "https://example.com/a"}], "external": []},
        "metadata": {"title": "Example"},
        "status_code": 200,
        "redirected_url": "https://example.com/",
        "response_headers": {"content-type": "text/html"},
    }
    return {
        **result(job, success=success, error=None if success else "Page.goto: Timeout"),
        "data": data if success else None,
    }


def test_crawl4ai_scrape_runs_only_on_a_crawl4ai_worker(client, fake_firecrawl):
    # A Firecrawl-only worker does not count for crawl4ai
    with connect(client) as ws:
        hello(ws, "fc-only")
        none = finish(*scrape_async(client, C4_BODY))
    assert none["error"]["code"] == "no_provider_available"

    with connect(client) as ws:
        hello(ws, "c4-pc", providers=("crawl4ai",))
        body = {**C4_BODY, "formats": ["markdown", "links"], "include_tags": ["main"]}
        thread, out = scrape_async(client, body)
        job = ws.receive_json()
        assert (job["type"], job["provider"], job["url"]) == (
            "fetch",
            "crawl4ai",
            "https://example.com",
        )
        assert job["options"]["browser_config"] == {
            "type": "BrowserConfig",
            "params": {"viewport_width": 1920, "viewport_height": 1080},
        }
        params = job["options"]["crawler_config"]["params"]
        assert "delay_before_return_html" not in params
        assert params["css_selector"] == "main"
        assert params["excluded_tags"] == ["header", "nav", "footer", "aside"]
        assert "urls" not in job["options"]
        ws.send_json(crawl4ai_result(job))
        reply = finish(thread, out)

        # Only crawl4ai is listed: a failed job has nowhere else to go
        thread, out = scrape_async(client, C4_BODY)
        ws.send_json(crawl4ai_result(ws.receive_json(), success=False))
        failed = finish(thread, out)

        # A Firecrawl job never goes to a Crawl4AI-only worker
        fake_firecrawl.replies["fc-a"] = page_reply("# From the API")
        cloud = finish(*scrape_async(client, {**BODY, "providers": "firecrawl_cloud"}))

    assert (reply["provider"], reply["served_by"]) == ("crawl4ai", "worker")
    assert reply["served_by_instance_id"] == "c4-pc"
    data = reply["data"]
    assert (data["markdown"], data["links"], data["html"]) == (
        "# From Crawl4AI",
        ["https://example.com/a"],
        None,
    )
    assert data["metadata"]["title"] == "Example"
    assert data["metadata"]["url"] == "https://example.com/"
    assert failed["error"]["code"] == "provider_failed"
    assert "Page.goto: Timeout" in failed["error"]["message"]
    assert (cloud["provider"], cloud["served_by"]) == (
        "firecrawl_cloud",
        "cloud_api",
    )
    assert len(fake_firecrawl.requests) == 1
    c4_calls = client.get("/admin/calls", params={"provider": "crawl4ai"}).json()
    # The 503 without a worker logs no call
    assert c4_calls["total"] == 2
    assert c4_calls["calls"][0]["served_by_instance_id"] in ("c4-pc", None)
    assert workers(client)["c4-pc"]["providers"] == ["crawl4ai"]


def test_provider_that_cannot_run_the_fields_is_skipped(client):
    for path, body in (
        ("scrape", {**C4_BODY, "headers": {"Cookie": "a=b"}}),
        ("scrape", {**C4_BODY, "formats": ["json"], "json_prompt": "price"}),
        ("map", {**C4_BODY, "url": "https://example.com:8443"}),
        ("search", {"query": "pricing", "providers": "crawl4ai"}),
        # SELF_HOSTED_UNSUPPORTED lists search and json
        ("search", {"query": "pricing", "providers": "firecrawl"}),
        (
            "scrape",
            {**BODY, "formats": ["json"], "json_prompt": "a", "providers": "firecrawl"},
        ),
    ):
        reply = finish(*scrape_async(client, body, path))
        assert reply["error"]["code"] == "provider_unsupported", (path, body)
    assert calls(client) == []


def test_providers_list_picks_and_fails_over(client, fake_firecrawl, monkeypatch):
    map_reply = (200, {}, {"success": True, "links": [{"url": "https://a.com"}]})
    fake_firecrawl.replies["fc-a"] = lambda method, path: (
        map_reply if path.endswith("/map") else page_reply("# From the API")
    )
    pool_key_id = client.get("/admin/provider-keys").json()[0]["id"]
    with connect(client) as ws:
        hello(ws, "c4-pc", providers=("crawl4ai",))
        # No providers: DEFAULT_PROVIDERS; firecrawl has no worker or self-hosted URL
        thread, out = scrape_async(client)
        default_job = ws.receive_json()
        ws.send_json(crawl4ai_result(default_job))
        default = finish(thread, out)
        # The list order wins: firecrawl_cloud first
        cloud_first = finish(
            *scrape_async(client, {**BODY, "providers": "firecrawl_cloud,crawl4ai"})
        )
        # crawl4ai takes no headers and no port in a map: the next listed provider runs it
        listed = "crawl4ai,firecrawl_cloud"
        headers = finish(
            *scrape_async(client, {**BODY, "headers": {"A": "b"}, "providers": listed})
        )
        mapped = finish(
            *scrape_async(
                client, {"url": "https://example.com:8443", "providers": listed}, "map"
            )
        )
        # A failure moves the request to the next listed provider
        thread, out = scrape_async(client, {**BODY, "providers": listed})
        ws.send_json(crawl4ai_result(ws.receive_json(), success=False))
        failed_over = finish(thread, out)
        # The request itself is bad: no other provider runs it
        fake_firecrawl.replies["fc-a"] = (400, {}, {"success": False, "error": "bad"})
        rejected = finish(
            *scrape_async(client, {**BODY, "providers": "firecrawl_cloud,crawl4ai"})
        )
        assert pending("c4-pc") == 0
        # DEFAULT_PROVIDERS sets the list of a request without providers
        fake_firecrawl.replies["fc-a"] = page_reply("# From the API")
        monkeypatch.setattr(routing, "DEFAULT_PROVIDERS", ("firecrawl_cloud",))
        configured = finish(*scrape_async(client))

    assert (default["provider"], default["served_by"]) == ("crawl4ai", "worker")
    assert default["served_by_instance_id"] == "c4-pc"
    assert (cloud_first["provider"], cloud_first["served_by"]) == (
        "firecrawl_cloud",
        "cloud_api",
    )
    assert cloud_first["served_by_instance_id"] == pool_key_id
    assert headers["provider"] == "firecrawl_cloud"
    assert mapped["provider"] == "firecrawl_cloud"
    assert failed_over["provider"] == "firecrawl_cloud"
    assert rejected["error"]["code"] == "provider_rejected"
    assert configured["provider"] == "firecrawl_cloud"
    logged = client.get(f"/admin/calls/{failed_over['call_id']}").json()
    assert (logged["provider"], logged["served_by"], logged["retries"]) == (
        "firecrawl_cloud",
        "cloud_api",
        1,
    )
    assert [a["outcome"] for a in logged["worker_attempts"]] == ["failed"]

    # Listed providers that run it, but none can take it now: no worker, no key
    client.patch(f"/admin/provider-keys/{pool_key_id}", json={"enabled": False})
    none = finish(
        *scrape_async(client, {**BODY, "providers": "firecrawl,firecrawl_cloud"})
    )
    assert none["error"]["code"] == "no_provider_available"
    assert "firecrawl: no usable worker" in none["error"]["message"]
    assert "firecrawl_cloud: no enabled pool key" in none["error"]["message"]
    for bad in ("Firecrawl", "firecrawl,firecrawl", "firecrawl,", "auto"):
        reply = finish(*scrape_async(client, {**BODY, "providers": bad}))
        assert reply["detail"][0]["type"] == "value_error", bad
    old_field = finish(*scrape_async(client, {**BODY, "provider": "firecrawl"}))
    assert old_field["detail"][0]["type"] == "extra_forbidden"


def test_heartbeat_tracks_each_provider_api(client, fake_firecrawl, monkeypatch):
    monkeypatch.setattr(hub_module, "WORKER_HEARTBEAT_SECONDS", 100)
    with connect(client) as ws:
        hello(ws, "both", providers=("firecrawl", "crawl4ai"))
        msg = ws.receive_json()
        ws.send_json(status_reply(msg, api_up=True, crawl4ai_up=False))
        wait_for(lambda: workers(client)["both"]["providers_down"] == ["crawl4ai"])
        worker = workers(client)["both"]
        assert (worker["status"], worker["health_error"]) == (
            "ready",
            "crawl4ai API is down",
        )
        # Crawl4AI is down here and nowhere else runs it
        down = finish(*scrape_async(client, C4_BODY))
        # Firecrawl still runs on it
        thread, out = scrape_async(client)
        ws.send_json(result(ws.receive_json()))
        up = finish(thread, out)

    assert down["error"]["code"] == "no_provider_available"
    assert (up["provider"], up["served_by"], up["served_by_instance_id"]) == (
        "firecrawl",
        "worker",
        "both",
    )


def test_crawl4ai_screenshot(client, fake_firecrawl):
    png = "iVBORw0KGgoAAAANSUhEUg=="
    body = {**C4_BODY, "formats": ["screenshot"]}
    with connect(client) as ws:
        hello(ws, "c4-pc", providers=("crawl4ai",))

        def scrape(body, screenshot):
            thread, out = scrape_async(client, body)
            job = ws.receive_json()
            message = crawl4ai_result(job)
            message["data"]["screenshot"] = screenshot
            ws.send_json(message)
            return job["options"]["crawler_config"]["params"], finish(thread, out)

        params, visible = scrape(body, png)
        full_params, _ = scrape(
            {**body, "screenshot_options": {"full_page": True}, "wait_for_ms": 500},
            png,
        )
        # Crawl4AI draws a capture error on a JPEG
        _, failed = scrape(body, "/9j/4AAQSkZJRg==")

    assert params["screenshot"] is True
    assert "scan_full_page" not in params
    # A screenshot without wait_for_ms waits 5s; the client's value wins
    assert params["delay_before_return_html"] == 5
    assert params["remove_consent_popups"] is True
    assert full_params["delay_before_return_html"] == 0.5
    assert full_params["scan_full_page"] is True
    assert visible["data"]["screenshot"] == f"data:image/png;base64,{png}"
    assert failed["success"] is False


def test_crawl4ai_screenshot_quality(client, fake_firecrawl):
    body = {**C4_BODY, "formats": ["screenshot"], "screenshot_options": {"quality": 60}}
    with connect(client) as ws:
        hello(ws, "c4-pc", providers=("crawl4ai",))
        thread, out = scrape_async(client, body)
        job = ws.receive_json()
        message = crawl4ai_result(job)
        message["data"]["screenshot"] = "/9j/4AAQSkZJRg=="
        ws.send_json(message)
        reply = finish(thread, out)

    assert job["screenshot_quality"] == 60
    assert "screenshot_quality" not in job["options"]
    assert reply["data"]["screenshot"] == "data:image/jpeg;base64,/9j/4AAQSkZJRg=="


def test_crawl4ai_map_runs_on_a_crawl4ai_worker(client, fake_firecrawl):
    c4_map = {"url": "https://example.com/blog", "providers": "crawl4ai"}
    links = [{"url": "https://example.com/a", "title": "A", "description": None}]

    def run(body, **reply):
        thread, out = scrape_async(client, body, "map")
        job = ws.receive_json()
        base = {"type": "map_result", "version": 7, "job_id": job["job_id"]}
        ws.send_json({**base, "status_code": None, "duration_ms": 5, **reply})
        return job, finish(thread, out)

    ok = {"success": True, "data": {"links": links}, "error": None}
    with connect(client) as ws:
        hello(ws, "c4-pc", providers=("crawl4ai",))
        job, reply = run(c4_map, **ok)
        narrow, _ = run(
            {
                **c4_map,
                "search": "pricing",
                "limit": 7,
                "include_subdomains": False,
                "ignore_query_parameters": False,
                "sitemap": "only",
                "timeout_ms": 30_000,
            },
            **ok,
        )
        _, failed = run(c4_map, success=False, data=None, error="map found no URLs")

    assert (job["type"], job["provider"], job["url"]) == (
        "map",
        "crawl4ai",
        "https://example.com/blog",
    )
    assert job["options"] == {
        "mapper_config": {
            "source": "sitemap+homepage+probe+crt",
            "include_subdomains": True,
            "source_timeout": 30,
            "force": True,
            "extract_head": False,
        },
        "limit": 10,
        "ignore_query_parameters": True,
    }
    assert narrow["options"] == {
        "mapper_config": {
            "source": "sitemap",
            "include_subdomains": False,
            "source_timeout": 10,
            "force": True,
            "extract_head": True,
            "query": "pricing",
        },
        "limit": 7,
        "ignore_query_parameters": False,
        "timeout_seconds": 30,
    }
    assert (reply["provider"], reply["served_by"]) == ("crawl4ai", "worker")
    assert reply["data"]["links"] == links
    assert failed["error"]["code"] == "provider_failed"
    assert failed["error"]["message"].endswith("failed map found no URLs")
    assert fake_firecrawl.requests == []


def test_handshake_tells_the_message_limit(client):
    with connect(client) as ws:
        headers = dict(ws.extra_headers)
    limit = str(hub_module.WORKER_MAX_MESSAGE_BYTES).encode()
    assert headers[b"x-max-message-bytes"] == limit


def test_provider_fallback_tries_every_other_provider(
    client, fake_firecrawl, monkeypatch
):
    fake_firecrawl.replies["fc-a"] = page_reply("# From the API")
    only_c4 = {**BODY, "providers": "crawl4ai"}
    fallback = {**only_c4, "provider_fallback": True}
    with connect(client) as ws:
        hello(ws, "c4-pc", providers=("crawl4ai",))

        def scrape(body, success):
            thread, out = scrape_async(client, body)
            job = ws.receive_json()
            assert "provider_fallback" not in job["options"]
            ws.send_json(crawl4ai_result(job, success=success))
            return finish(thread, out)

        off = scrape(only_c4, success=False)
        served = scrape(fallback, success=True)
        moved = scrape(fallback, success=False)
        # crawl4ai has no map for a URL with a port
        no_map = {"url": "https://example.com:8443", "providers": "crawl4ai"}
        unsupported = finish(*scrape_async(client, no_map, "map"))
        fake_firecrawl.replies["fc-a"] = (200, {}, {"success": True, "links": []})
        mapped = finish(
            *scrape_async(client, {**no_map, "provider_fallback": True}, "map")
        )

        # A bad request ends here; crawl4ai gets no job
        fake_firecrawl.replies["fc-a"] = (400, {}, {"success": False, "error": "bad"})
        rejected = finish(
            *scrape_async(client, {**fallback, "providers": "firecrawl_cloud"})
        )
        assert pending("c4-pc") == 0

    assert off["error"]["code"] == "provider_failed"
    assert served["provider"] == "crawl4ai"
    assert moved["provider"] == "firecrawl_cloud"
    assert unsupported["error"]["code"] == "provider_unsupported"
    assert mapped["provider"] == "firecrawl_cloud"
    assert rejected["error"]["code"] == "provider_rejected"

    # crawl4ai has no worker now
    fake_firecrawl.replies["fc-a"] = page_reply("# From the API")
    offline = finish(*scrape_async(client, fallback))
    assert offline["provider"] == "firecrawl_cloud"


def test_provider_fallback_order(monkeypatch):
    monkeypatch.setattr(routing, "DEFAULT_PROVIDERS", ("firecrawl_cloud", "crawl4ai"))
    assert routing.candidates(["crawl4ai"]) == ("crawl4ai",)
    assert routing.candidates(["crawl4ai"], True) == (
        "crawl4ai",
        "firecrawl_cloud",
        "firecrawl",
        "tavily_cloud",
        "exa_cloud",
        "tinyfish_cloud",
    )
    assert routing.candidates(None, True) == (
        "firecrawl_cloud",
        "crawl4ai",
        "firecrawl",
        "tavily_cloud",
        "exa_cloud",
        "tinyfish_cloud",
    )
