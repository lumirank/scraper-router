import threading

import pytest

from db import SessionLocal
from db.models import Worker
from repos import finish_proxy
from services import worker_proxies
from tests.test_workers import (
    client,  # noqa: F401
    connect,
    finish,
    hello,
    result,
    scrape_async,
    wait_for,
    workers,
)

PROXY = {
    "name": "res-us",
    "server": "gate.example.com:8000",
    "username": "cust$1",
    "password": "p@ss#word",
}
PROXY_URL = "http://cust%241:p%40ss%23word@gate.example.com:8000"
APPLIED = {
    "PROXY_SERVER": "http://gate.example.com:8000",
    "PROXY_USERNAME": "cust$1",
    "PROXY_PASSWORD": "p@ss*****",
}


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(worker_proxies, "BUSY_RETRY_SECONDS", 0.05)


def answer(ws, kind, **fields):
    """Read the next frame, check its type, and reply to it."""
    msg = ws.receive_json()
    assert msg["type"] == kind
    reply = {"version": 7, "success": True, "reason": None, "error": None, **fields}
    ws.send_json({"type": f"{kind}_result", "request_id": msg["request_id"], **reply})
    return msg


def add(client, **fields):  # noqa: F811
    reply = client.post("/admin/proxies", json={**PROXY, **fields})
    assert reply.status_code == 201, reply.text
    return reply.json()


def assign(client, proxy_id, name="home-pc"):  # noqa: F811
    worker_id = workers(client)[name]["id"]
    reply = client.patch(f"/admin/workers/{worker_id}", json={"proxy_id": proxy_id})
    assert reply.status_code == 200, reply.text
    return reply.json()["proxy"]


def state(client, name="home-pc"):  # noqa: F811
    proxy = workers(client)[name]["proxy"]
    return proxy and proxy["state"]


def apply_ok(ws, settings=APPLIED):
    sent = answer(ws, "config_set")["settings"]
    answer(ws, "docker_up")
    answer(ws, "config_get", settings=settings)
    return sent


def test_proxy_crud_hides_the_password(client):  # noqa: F811
    proxy = add(client)
    assert proxy["server"] == "http://gate.example.com:8000"
    assert proxy["has_password"] is True and proxy["workers"] == 0
    assert "p@ss" not in client.get("/admin/proxies").text
    assert client.post("/admin/proxies", json=PROXY).status_code == 409

    url = f"/admin/proxies/{proxy['id']}"
    assert client.patch(url, json={"name": "eu"}).json()["name"] == "eu"
    assert client.patch(url, json={"username": ""}).status_code == 409
    cleared = client.patch(url, json={"username": "", "password": ""}).json()
    assert cleared["has_password"] is False
    assert client.delete(url).status_code == 204
    assert client.delete(url).status_code == 404


@pytest.mark.parametrize(
    "fields",
    [
        {"server": "socks5://h:1"},
        # A login in both places
        {"server": "http://u:p@h:1"},
        {"server": "h:0"},
        {"server": "http://h:1/path"},
        {"password": "it's"},
        {"password": "a\\b"},
        {"username": "a\nb"},
    ],
)
def test_bad_proxy_gets_422(client, fields):  # noqa: F811
    assert client.post("/admin/proxies", json={**PROXY, **fields}).status_code == 422


def test_proxy_routes_need_a_session(client):  # noqa: F811
    client.cookies.clear()
    assert client.get("/admin/proxies").status_code == 401


def test_assign_and_remove_on_an_online_worker(client):  # noqa: F811
    proxy = add(client)
    with connect(client) as ws:
        hello(ws, "home-pc")
        assert workers(client)["home-pc"]["proxy"] is None
        shown = assign(client, proxy["id"])
        assert shown["name"] == "res-us" and shown["state"] in ("pending", "applying")
        assert apply_ok(ws) == {"proxy": PROXY_URL}
        wait_for(lambda: state(client) == "applied")
        assert client.get("/admin/proxies").json()[0]["workers"] == 1

        # A new name alone sends nothing; a removal sends an empty proxy
        client.patch(f"/admin/proxies/{proxy['id']}", json={"name": "eu"})
        assign(client, None)
        assert apply_ok(ws, {}) == {"proxy": ""}
        wait_for(lambda: workers(client)["home-pc"]["proxy"] is None)


def test_running_job_finishes_and_new_ones_wait(client):  # noqa: F811
    proxy = add(client)
    with connect(client) as ws:
        hello(ws, "home-pc", concurrency=2)
        first = scrape_async(client)
        fetch = ws.receive_json()
        assign(client, proxy["id"])
        wait_for(lambda: state(client) == "applying")
        second = scrape_async(client)
        ws.send_json(result(fetch))
        assert finish(*first)["success"] is True
        # The next frame is the proxy, not the waiting job
        apply_ok(ws)
        ws.send_json(result(ws.receive_json()))
        assert finish(*second)["success"] is True


def test_offline_worker_gets_it_before_its_first_job(client):  # noqa: F811
    proxy = add(client)
    with connect(client) as ws:
        hello(ws, "home-pc")
    wait_for(lambda: not workers(client)["home-pc"]["online"])
    assert assign(client, proxy["id"])["state"] == "pending"

    with connect(client) as ws:
        hello(ws, "home-pc")
        job = scrape_async(client)
        apply_ok(ws)
        ws.send_json(result(ws.receive_json()))
        assert finish(*job)["success"] is True
    wait_for(lambda: not workers(client)["home-pc"]["online"])

    # A reconnect only checks; lost settings go out again
    with connect(client) as ws:
        hello(ws, "home-pc")
        answer(ws, "config_get", settings={})
        apply_ok(ws)
        wait_for(lambda: state(client) == "applied")


@pytest.mark.parametrize(
    ("replies", "error"),
    [
        (
            [
                (
                    "config_set",
                    {"success": False, "error": "unknown setting 'proxy'; .."},
                )
            ],
            "update the worker",
        ),
        (
            [("config_set", {}), ("docker_up", {"success": False, "error": "boom"})],
            "docker_up failed: boom",
        ),
        (
            [("config_set", {}), ("docker_up", {}), ("config_get", {"settings": {}})],
            "env vars on the worker",
        ),
    ],
)
def test_failed_apply_shows_why_and_a_retry_works(client, replies, error):  # noqa: F811
    proxy = add(client)
    with connect(client) as ws:
        hello(ws, "home-pc")
        assign(client, proxy["id"])
        for kind, fields in replies:
            answer(ws, kind, **fields)
        wait_for(lambda: state(client) == "failed")
        assert error in workers(client)["home-pc"]["proxy"]["error"]
        wait_for(lambda: workers(client)["home-pc"]["status"] == "ready")
        assign(client, proxy["id"])
        apply_ok(ws)
        wait_for(lambda: state(client) == "applied")


def test_busy_docker_is_tried_again(client):  # noqa: F811
    proxy = add(client)
    with connect(client) as ws:
        hello(ws, "home-pc")
        assign(client, proxy["id"])
        answer(ws, "config_set")
        answer(ws, "docker_up", success=False, reason="busy", error="docker_up runs")
        answer(ws, "docker_up")
        answer(ws, "config_get", settings=APPLIED)
        wait_for(lambda: state(client) == "applied")


def test_edit_and_delete_reach_the_worker(client):  # noqa: F811
    proxy = add(client)
    url = f"/admin/proxies/{proxy['id']}"
    with connect(client) as ws:
        hello(ws, "home-pc")
        assign(client, proxy["id"])
        # An edit during the apply runs after it
        first = answer(ws, "config_set")["settings"]["proxy"]
        client.patch(url, json={"server": "new.example.com:9"})
        answer(ws, "docker_up")
        answer(ws, "config_get", settings=APPLIED)
        moved = {**APPLIED, "PROXY_SERVER": "http://new.example.com:9"}
        second = apply_ok(ws, moved)["proxy"]
        assert first == PROXY_URL and second.endswith("@new.example.com:9")
        wait_for(lambda: state(client) == "applied")

        thread = threading.Thread(target=client.delete, args=(url,))
        thread.start()
        assert apply_ok(ws, {}) == {"proxy": ""}
        thread.join(10)
        wait_for(lambda: workers(client)["home-pc"]["proxy"] is None)


def test_unknown_proxy_gets_404(client):  # noqa: F811
    with connect(client) as ws:
        hello(ws, "home-pc")
        worker_id = workers(client)["home-pc"]["id"]
        body = {"proxy_id": worker_id}
        assert client.patch(f"/admin/workers/{worker_id}", json=body).status_code == 404


def test_stale_apply_does_not_finish_a_newer_change(client):  # noqa: F811
    proxy = add(client)
    with connect(client) as ws:
        hello(ws, "home-pc")
    wait_for(lambda: not workers(client)["home-pc"]["online"])
    assign(client, proxy["id"])
    with SessionLocal() as session:
        worker = session.query(Worker).one()
        assert (
            finish_proxy(session, worker.id, worker.proxy_revision - 1, None) is False
        )
    assert state(client) == "pending"
